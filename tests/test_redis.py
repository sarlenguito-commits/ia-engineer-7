import socket
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from redis import Redis as RedisSincrono
from redis.asyncio import Redis

from app.config import ConfigError
from app.graph import construir_orquestador
from app.jobs import EstadoTrabajo, RegistroTrabajos, Trabajo
from app.main import Servicios, abrir_checkpointer, comprobar_redis, crear_app
from app.runner import consultar, reanudar
from modelo_simulado import modelo_demo

URL = "redis://127.0.0.1:6379"
URL_TRABAJOS = f"{URL}/1"
PREGUNTA = "¿Qué es el F1-Score y cuánto da con precisión 0,43 y recall 1,00?"
RESOLVER = socket.getaddrinfo


def redis_disponible() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 6379), timeout=0.3):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not redis_disponible(), reason="Redis no está corriendo en 127.0.0.1:6379")


@pytest.fixture(autouse=True)
def red_local(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", RESOLVER)


@pytest.fixture
def rastros():
    ids: list[str] = []
    yield ids
    for url in (URL, URL_TRABAJOS):
        with RedisSincrono.from_url(url, decode_responses=True) as redis:
            for rastro in ids:
                for clave in list(redis.scan_iter(f"*{rastro}*", count=1000)):
                    redis.delete(clave)


@pytest.fixture
def hilo(rastros) -> dict:
    rastros.append(f"prueba-{uuid4().hex}")
    return {"configurable": {"thread_id": rastros[0]}}


async def test_la_pausa_sobrevive_a_un_reinicio_de_la_api(tmp_path, hilo):
    async with AsyncRedisSaver.from_conn_string(URL) as checkpointer:
        await checkpointer.asetup()
        grafo = construir_orquestador(modelo_demo(), checkpointer=checkpointer, informes=tmp_path)
        pausa = await consultar(grafo, PREGUNTA, hilo, guardar=True)
    async with AsyncRedisSaver.from_conn_string(URL) as checkpointer:
        await checkpointer.asetup()
        grafo = construir_orquestador(modelo_demo(), checkpointer=checkpointer, informes=tmp_path)
        final = await reanudar(grafo, PREGUNTA, {"aprobado": True}, hilo)
    assert pausa.pendiente and final.informe
    assert (tmp_path / final.informe).read_text(encoding="utf-8").startswith("# Informe")
    assert len(final.decisiones) == 3 and final.validada


async def test_los_checkpoints_vencen_como_los_trabajos(tmp_path, hilo):
    async with abrir_checkpointer(URL, 1) as checkpointer:
        await checkpointer.asetup()
        grafo = construir_orquestador(modelo_demo(), checkpointer=checkpointer, informes=tmp_path)
        await consultar(grafo, PREGUNTA, hilo)
    redis = Redis.from_url(URL, decode_responses=True)
    claves = [clave async for clave in redis.scan_iter(f"*{hilo['configurable']['thread_id']}*")]
    vencimientos = [await redis.ttl(clave) for clave in claves]
    await redis.aclose()
    assert claves and all(0 < vence <= 3600 for vence in vencimientos)


async def test_el_estado_del_trabajo_queda_en_redis_con_vencimiento():
    redis = Redis.from_url(URL, decode_responses=True)
    trabajo = await RegistroTrabajos(redis, horas=1).guardar(Trabajo(pregunta="p"))
    await RegistroTrabajos(redis, horas=1).actualizar(trabajo.job_id, estado=EstadoTrabajo.FAILED, error="x")
    otra_conexion = Redis.from_url(URL, decode_responses=True)
    leido = await RegistroTrabajos(otra_conexion).obtener(trabajo.job_id)
    vence = await redis.ttl(f"job:{trabajo.job_id}")
    await redis.delete(f"job:{trabajo.job_id}")
    await redis.aclose()
    await otra_conexion.aclose()
    assert leido.estado == EstadoTrabajo.FAILED and leido.error == "x"
    assert 3500 < vence <= 3600


async def test_si_redis_no_responde_al_arrancar_el_error_es_claro():
    redis = Redis.from_url("redis://127.0.0.1:1")
    with pytest.raises(ConfigError, match="Redis no responde en 127.0.0.1:1 .*docker compose up -d"):
        await comprobar_redis(redis)
    await redis.aclose()


def test_la_api_con_redis_de_verdad_pausa_y_guarda(tmp_path, rastros):
    @asynccontextmanager
    async def armar():
        redis = Redis.from_url(URL_TRABAJOS, decode_responses=True)
        async with AsyncRedisSaver.from_conn_string(URL) as checkpointer:
            await checkpointer.asetup()
            grafo = construir_orquestador(modelo_demo(), checkpointer=checkpointer, informes=tmp_path)
            yield Servicios(grafo, RegistroTrabajos(redis, horas=1), 2)
        await redis.aclose()

    with TestClient(crear_app(armar)) as api:
        job_id = api.post("/tasks", json={"pregunta": PREGUNTA, "guardar_informe": True}).json()["job_id"]
        rastros.append(job_id)
        estados = []
        for _ in range(250):
            estado = api.get(f"/tasks/{job_id}").json()["estado"]
            if not estados or estados[-1] != estado:
                estados.append(estado)
            if estado == "WAITING_APPROVAL":
                api.post(f"/tasks/{job_id}/approval", json={"aprobado": True})
            if estado == "COMPLETED":
                break
            time.sleep(0.02)
        final = api.get(f"/tasks/{job_id}").json()
    assert "WAITING_APPROVAL" in estados and estados[-1] == "COMPLETED"
    assert (tmp_path / final["resultado"]["informe"]).exists()
