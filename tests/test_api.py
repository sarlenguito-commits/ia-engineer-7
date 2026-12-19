import asyncio
import time
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from redis.exceptions import ConnectionError as SinRedis

from app.config import Settings
from app.graph import construir_orquestador
from app.jobs import EstadoTrabajo, RegistroTrabajos, Trabajo
from app.main import Servicios, crear_app
from modelo_simulado import ModeloCaido, modelo_demo

PREGUNTA = "¿Qué es el F1-Score y cuánto da con precisión 0,43 y recall 1,00?"
FINALES = {"WAITING_APPROVAL", "COMPLETED", "FAILED"}


class RedisFalso:
    def __init__(self, responde: bool = True) -> None:
        self.datos: dict[str, str] = {}
        self.vencimientos: dict[str, int | None] = {}
        self.responde = responde

    async def get(self, clave):
        return self.datos.get(clave)

    async def set(self, clave, valor, ex=None, nx=False):
        if nx and clave in self.datos:
            return None
        self.datos[clave] = valor
        self.vencimientos[clave] = ex
        return True

    async def ping(self):
        if not self.responde:
            raise SinRedis("sin Redis")
        return True

    async def scan_iter(self, match):
        for clave in [c for c in self.datos if c.startswith(match.removesuffix("*"))]:
            yield clave


class GrafoLento:
    config = {}
    checkpointer = None

    def __init__(self, segundos: float) -> None:
        self.segundos = segundos

    async def astream(self, *args, **kwargs):
        await asyncio.sleep(self.segundos)
        return
        yield


class GrafoQueFalla(GrafoLento):
    async def astream(self, *args, **kwargs):
        raise RuntimeError("se cayó el modelo")
        yield


class RegistroQueFallaAlTerminar(RegistroTrabajos):
    async def actualizar(self, job_id, **cambios):
        if cambios.get("estado") == EstadoTrabajo.COMPLETED:
            raise ConnectionError("se cortó Redis")
        return await super().actualizar(job_id, **cambios)


class RegistroQueFallaAlAprobar(RegistroTrabajos):
    fallar = True

    async def actualizar(self, job_id, **cambios):
        if self.fallar and cambios.get("estado") == EstadoTrabajo.QUEUED:
            self.fallar = False
            raise SinRedis("se cortó Redis")
        return await super().actualizar(job_id, **cambios)


def cliente(grafo, redis=None, workers=5, registro=None):
    @asynccontextmanager
    async def armar():
        yield Servicios(grafo, registro or RegistroTrabajos(redis or RedisFalso()), workers)

    return TestClient(crear_app(armar))


def esperar(api, job_id, segundos=5.0):
    limite = time.perf_counter() + segundos
    while time.perf_counter() < limite:
        trabajo = api.get(f"/tasks/{job_id}").json()
        if trabajo["estado"] in FINALES:
            return trabajo
        time.sleep(0.02)
    raise AssertionError(f"El trabajo {job_id} no terminó: {trabajo['estado']}")


def grafo_demo(tmp_path):
    return construir_orquestador(modelo_demo(), checkpointer=InMemorySaver(), informes=tmp_path)


def test_encola_devuelve_el_id_y_termina_la_consulta(tmp_path):
    with cliente(grafo_demo(tmp_path)) as api:
        respuesta = api.post("/tasks", json={"pregunta": PREGUNTA})
        assert respuesta.status_code == 202 and respuesta.json()["estado"] == "QUEUED"
        trabajo = esperar(api, respuesta.json()["job_id"])
    assert trabajo["estado"] == "COMPLETED" and trabajo["error"] is None
    assert trabajo["resultado"]["validada"] and "0,6014" in trabajo["resultado"]["respuesta"]
    assert [p["nodo"] for p in trabajo["resultado"]["pasos"]][0] == "supervisor"


def test_el_endpoint_no_espera_a_que_termine_el_grafo():
    with cliente(GrafoLento(1.0)) as api:
        inicio = time.perf_counter()
        job_id = api.post("/tasks", json={"pregunta": "p"}).json()["job_id"]
        demora = time.perf_counter() - inicio
        assert demora < 0.3
        assert api.get(f"/tasks/{job_id}").json()["estado"] in {"QUEUED", "RUNNING"}
        assert esperar(api, job_id)["estado"] == "COMPLETED"


def test_cinco_tareas_corren_a_la_vez():
    with cliente(GrafoLento(0.5), workers=5) as api:
        inicio = time.perf_counter()
        ids = [api.post("/tasks", json={"pregunta": f"p{n}"}).json()["job_id"] for n in range(5)]
        estados = [esperar(api, job_id)["estado"] for job_id in ids]
        total = time.perf_counter() - inicio
    assert estados == ["COMPLETED"] * 5 and len(set(ids)) == 5
    assert total < 1.5


def test_si_el_agente_falla_el_trabajo_queda_en_failed_y_el_worker_sigue():
    redis = RedisFalso()
    with cliente(GrafoQueFalla(0), redis, workers=1) as api:
        fallidos = [esperar(api, api.post("/tasks", json={"pregunta": f"p{n}"}).json()["job_id"]) for n in range(2)]
    assert [t["estado"] for t in fallidos] == ["FAILED", "FAILED"]
    assert fallidos[0]["error"] == "RuntimeError: se cayó el modelo"


def test_si_el_modelo_no_responde_el_trabajo_queda_en_failed(tmp_path):
    grafo = construir_orquestador(ModeloCaido(responses=[]), checkpointer=InMemorySaver(), informes=tmp_path)
    with cliente(grafo) as api:
        trabajo = esperar(api, api.post("/tasks", json={"pregunta": PREGUNTA}).json()["job_id"])
    assert trabajo["estado"] == "FAILED" and trabajo["error"] == "PermissionError: 401 invalid x-api-key"


def test_si_falla_el_guardado_final_el_trabajo_no_queda_en_running():
    with cliente(GrafoLento(0), registro=RegistroQueFallaAlTerminar(RedisFalso())) as api:
        trabajo = esperar(api, api.post("/tasks", json={"pregunta": "p"}).json()["job_id"])
    assert trabajo["estado"] == "FAILED" and trabajo["error"] == "ConnectionError: se cortó Redis"


def test_al_reiniciar_los_trabajos_a_medias_pasan_a_failed():
    redis = RedisFalso()
    with cliente(GrafoLento(30), redis, workers=1) as api:
        ids = [api.post("/tasks", json={"pregunta": f"p{n}"}).json()["job_id"] for n in range(2)]
        time.sleep(0.1)
        assert [api.get(f"/tasks/{job_id}").json()["estado"] for job_id in ids] == ["RUNNING", "QUEUED"]
    with cliente(GrafoLento(0), redis, workers=1) as api:
        trabajos = [api.get(f"/tasks/{job_id}").json() for job_id in ids]
    assert [t["estado"] for t in trabajos] == ["FAILED", "FAILED"]
    assert all("se reinició" in t["error"] for t in trabajos)


@pytest.mark.parametrize("valor", ["{", '{"job_id": "x", "estado": "RUNNING", "pregunta": "p", "campo_viejo": 1}'])
def test_un_trabajo_ilegible_no_impide_arrancar_ni_cerrar_los_demas(valor):
    redis = RedisFalso()
    redis.datos["job:x"] = valor
    redis.datos["job:y"] = Trabajo(job_id="y", estado="RUNNING", pregunta="p").model_dump_json()
    with cliente(GrafoLento(0), redis) as api:
        assert api.get("/tasks/y").json()["estado"] == "FAILED"
        assert api.get("/tasks/x").status_code == 404


def test_al_reiniciar_una_pausa_se_conserva_y_se_puede_aprobar(tmp_path):
    redis, grafo = RedisFalso(), grafo_demo(tmp_path)
    with cliente(grafo, redis) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA, "guardar_informe": True}).json()["job_id"]
        esperar(api, job_id)
    with cliente(grafo, redis) as api:
        assert api.get(f"/tasks/{job_id}").json()["estado"] == "WAITING_APPROVAL"
        api.post(f"/tasks/{job_id}/approval", json={"aprobado": True})
        assert esperar(api, job_id)["resultado"]["informe"]


def test_si_redis_se_corta_al_aprobar_se_puede_reintentar(tmp_path):
    redis = RedisFalso()
    with cliente(grafo_demo(tmp_path), registro=RegistroQueFallaAlAprobar(redis)) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA, "guardar_informe": True}).json()["job_id"]
        esperar(api, job_id)
        cortada = api.post(f"/tasks/{job_id}/approval", json={"aprobado": True})
        enseguida = api.post(f"/tasks/{job_id}/approval", json={"aprobado": True})
        reserva = next(clave for clave in redis.datos if clave.startswith("aprobacion:"))
        assert redis.vencimientos[reserva] == 30
        del redis.datos[reserva]
        assert api.post(f"/tasks/{job_id}/approval", json={"aprobado": True}).status_code == 202
        assert esperar(api, job_id)["estado"] == "COMPLETED"
    assert cortada.status_code == 503 and "Redis no está disponible" in cortada.json()["detail"]
    assert enseguida.status_code == 409 and "en curso" in enseguida.json()["detail"]


def test_guardar_el_informe_espera_la_aprobacion_y_despues_lo_escribe(tmp_path):
    with cliente(grafo_demo(tmp_path)) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA, "guardar_informe": True}).json()["job_id"]
        pausa = esperar(api, job_id)
        assert pausa["estado"] == "WAITING_APPROVAL" and pausa["pendiente"]["accion"] == "guardar_informe"
        assert list(tmp_path.iterdir()) == []
        aprobada = api.post(f"/tasks/{job_id}/approval", json={"aprobado": True, "comentario": "dale"})
        assert aprobada.status_code == 202 and aprobada.json()["estado"] == "QUEUED"
        final = esperar(api, job_id)
        repetida = api.post(f"/tasks/{job_id}/approval", json={"aprobado": True})
    assert final["estado"] == "COMPLETED" and final["pendiente"] is None
    aprobacion = final["aprobaciones"][0]
    assert aprobacion.pop("fecha")
    assert aprobacion == {"accion": "guardar_informe", "aprobado": True, "comentario": "dale"}
    assert final["resultado"]["informe"] == f"informe-{job_id}.md"
    assert (tmp_path / f"informe-{job_id}.md").exists()
    assert [p["nodo"] for p in final["resultado"]["pasos"]][-2:] == ["validacion", "guardar_informe"]
    assert repetida.status_code == 409


def test_si_se_rechaza_termina_sin_informe(tmp_path):
    with cliente(grafo_demo(tmp_path)) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA, "guardar_informe": True}).json()["job_id"]
        esperar(api, job_id)
        api.post(f"/tasks/{job_id}/approval", json={"aprobado": False, "comentario": "no hace falta"})
        final = esperar(api, job_id)
    assert final["estado"] == "COMPLETED" and final["resultado"]["informe"] == ""
    assert list(tmp_path.iterdir()) == []


def test_aprobar_un_trabajo_que_no_espera_da_conflicto(tmp_path):
    with cliente(grafo_demo(tmp_path)) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA}).json()["job_id"]
        esperar(api, job_id)
        respuesta = api.post(f"/tasks/{job_id}/approval", json={"aprobado": True})
    assert respuesta.status_code == 409 and "COMPLETED" in respuesta.json()["detail"]


def test_un_trabajo_que_no_existe_da_404():
    with cliente(GrafoLento(0)) as api:
        assert api.get("/tasks/no-existe").status_code == 404
        assert api.post("/tasks/no-existe/approval", json={"aprobado": True}).status_code == 404


@pytest.mark.parametrize(
    "cuerpo",
    [{"pregunta": ""}, {"pregunta": "   "}, {"pregunta": "a" * 1001}, {"pregunta": "p", "otro": 1}, {}],
)
def test_pedidos_invalidos_dan_422(cuerpo):
    with cliente(GrafoLento(0)) as api:
        assert api.post("/tasks", json=cuerpo).status_code == 422


@pytest.mark.parametrize("cuerpo", [{}, {"aprobado": "tal vez"}, {"aprobado": True, "comentario": "x" * 501}])
def test_una_aprobacion_invalida_da_422(cuerpo):
    with cliente(GrafoLento(0)) as api:
        assert api.post("/tasks/x/approval", json=cuerpo).status_code == 422


async def test_cada_pausa_se_aprueba_una_sola_vez():
    registro = RegistroTrabajos(RedisFalso())
    assert await registro.reservar_aprobacion("a", "p1") and not await registro.reservar_aprobacion("a", "p1")
    assert await registro.reservar_aprobacion("a", "p2")


def test_con_dos_pausas_se_aprueba_cada_una(tmp_path):
    modelo = modelo_demo()
    modelo.tokens = 800
    grafo = construir_orquestador(modelo, Settings(tope_tokens=1000), InMemorySaver(), tmp_path)
    with cliente(grafo) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA, "guardar_informe": True}).json()["job_id"]
        acciones = []
        for _ in range(2):
            pausa = esperar(api, job_id)
            acciones.append(pausa["pendiente"]["accion"])
            assert api.post(f"/tasks/{job_id}/approval", json={"aprobado": True}).status_code == 202
        final = esperar(api, job_id)
    assert acciones == ["seguir_con_costo_alto", "guardar_informe"]
    assert final["estado"] == "COMPLETED" and (tmp_path / final["resultado"]["informe"]).exists()


def test_salud_avisa_si_redis_no_responde():
    with cliente(GrafoLento(0)) as api:
        assert api.get("/health").json() == {"estado": "ok"}
    with cliente(GrafoLento(0), RedisFalso(responde=False)) as api:
        respuesta = api.get("/health")
    assert respuesta.status_code == 503 and "ConnectionError" in respuesta.json()["detail"]
