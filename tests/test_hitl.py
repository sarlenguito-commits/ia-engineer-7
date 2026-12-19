import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from app.config import Settings
from app.graph import construir_orquestador
from app.hitl import nombre_de_archivo
from app.runner import consultar, reanudar
from app.supervisor import DecisionSupervisor, Veredicto
from modelo_simulado import ModeloSimulado, llamada, modelo_demo

PREGUNTA = "¿Qué es el F1-Score y cuánto da con precisión 0,43 y recall 1,00?"


def hilo(nombre: str = "t1") -> dict:
    return {"configurable": {"thread_id": nombre}}


async def test_sin_pedir_informe_no_hay_pausa(tmp_path):
    grafo = construir_orquestador(modelo_demo(), checkpointer=InMemorySaver(), informes=tmp_path)
    resultado = await consultar(grafo, PREGUNTA, hilo())
    assert resultado.validada and resultado.pendiente is None and resultado.informe == ""
    assert list(tmp_path.iterdir()) == []


async def test_guardar_el_informe_pausa_antes_de_escribir(tmp_path):
    grafo = construir_orquestador(modelo_demo(), checkpointer=InMemorySaver(), informes=tmp_path)
    resultado = await consultar(grafo, PREGUNTA, hilo(), guardar=True)
    pausa = dict(resultado.pendiente)
    assert pausa.pop("id")
    assert pausa == {
        "accion": "guardar_informe",
        "archivo": "informe-t1.md",
        "pregunta": PREGUNTA,
        "respuesta": resultado.respuesta,
    }
    assert list(tmp_path.iterdir()) == []
    assert [p.nodo for p in resultado.pasos][-1] == "validacion"


async def test_con_la_aprobacion_se_escribe_el_informe(tmp_path):
    grafo = construir_orquestador(modelo_demo(), checkpointer=InMemorySaver(), informes=tmp_path)
    pausa = await consultar(grafo, PREGUNTA, hilo(), guardar=True)
    final = await reanudar(grafo, PREGUNTA, {"aprobado": True, "comentario": "ok"}, hilo())
    archivo = tmp_path / "informe-t1.md"
    assert final.informe == "informe-t1.md" and final.pendiente is None and final.validada
    assert archivo.read_text(encoding="utf-8") == f"# Informe\n\nPregunta: {PREGUNTA}\n\n{pausa.respuesta}\n"
    assert [p.nodo for p in final.pasos] == ["guardar_informe"]
    assert len(final.decisiones) == 3 and len(final.aportes) == 2


async def test_con_el_rechazo_no_se_escribe_nada(tmp_path):
    grafo = construir_orquestador(modelo_demo(), checkpointer=InMemorySaver(), informes=tmp_path)
    await consultar(grafo, PREGUNTA, hilo(), guardar=True)
    final = await reanudar(grafo, PREGUNTA, {"aprobado": False}, hilo())
    assert final.informe == "" and final.pasos[-1].detalle == "informe no aprobado"
    assert list(tmp_path.iterdir()) == []


async def test_una_respuesta_de_aprobacion_invalida_no_escribe(tmp_path):
    grafo = construir_orquestador(modelo_demo(), checkpointer=InMemorySaver(), informes=tmp_path)
    await consultar(grafo, PREGUNTA, hilo(), guardar=True)
    with pytest.raises(ValidationError):
        await reanudar(grafo, PREGUNTA, {"aprobado": "tal vez"}, hilo())
    assert list(tmp_path.iterdir()) == []


async def test_una_respuesta_rechazada_por_la_validacion_no_pide_guardar(tmp_path):
    modelo = ModeloSimulado(
        responses=[AIMessage(content="Respuesta floja.")],
        decisiones=[DecisionSupervisor(siguiente="sintesis", motivo="m")],
        veredictos=[Veredicto(aprobada=False, observaciones="No responde.")],
    )
    settings = Settings(max_revisiones=0, max_pasos=2, recursion_limit=10)
    grafo = construir_orquestador(modelo, settings, InMemorySaver(), tmp_path)
    resultado = await consultar(grafo, PREGUNTA, hilo(), guardar=True)
    assert not resultado.validada and resultado.pendiente is None
    assert list(tmp_path.iterdir()) == []


def grafo_con_tope(tmp_path):
    modelo = modelo_demo()
    modelo.tokens = 800
    return construir_orquestador(modelo, Settings(tope_tokens=1000), InMemorySaver(), tmp_path)


async def test_pasar_el_tope_de_tokens_pausa_antes_de_seguir(tmp_path):
    grafo = grafo_con_tope(tmp_path)
    resultado = await consultar(grafo, PREGUNTA, hilo())
    assert resultado.pendiente["accion"] == "seguir_con_costo_alto" and resultado.pendiente["tope"] == 1000
    assert resultado.pendiente["tokens"] > 1000 and [p.nodo for p in resultado.pasos] == ["supervisor", "investigador"]
    final = await reanudar(grafo, PREGUNTA, {"aprobado": True}, hilo())
    assert final.pendiente is None and final.validada and len(final.decisiones) == 3


async def test_si_no_se_aprueba_el_costo_responde_con_lo_que_tiene(tmp_path):
    grafo = grafo_con_tope(tmp_path)
    await consultar(grafo, PREGUNTA, hilo())
    final = await reanudar(grafo, PREGUNTA, {"aprobado": False}, hilo())
    assert final.pendiente is None and len(final.aportes) == 1
    assert final.decisiones[-1]["siguiente"] == "sintesis" and "No se aprobó seguir" in final.decisiones[-1]["motivo"]


async def test_tras_rechazar_el_costo_no_se_reescribe_aunque_la_validacion_rechace(tmp_path):
    modelo = modelo_demo()
    modelo.tokens = 800
    modelo.veredictos = [Veredicto(aprobada=False, observaciones="Falta la cuenta.")]
    grafo = construir_orquestador(modelo, Settings(tope_tokens=1000), InMemorySaver(), tmp_path)
    await consultar(grafo, PREGUNTA, hilo())
    final = await reanudar(grafo, PREGUNTA, {"aprobado": False}, hilo())
    assert [p.nodo for p in final.pasos] == ["supervisor", "sintesis", "validacion"] and not final.validada


async def test_un_especialista_en_bucle_cuenta_sus_tokens_y_frena_por_costo(tmp_path):
    modelo = ModeloSimulado(
        responses=[llamada("calcular", {"expresion": f"1 + {n}"}, f"c{n}") for n in range(6)],
        decisiones=[DecisionSupervisor(siguiente="analista", instruccion="Calculá.")],
        tokens=10000,
    )
    grafo = construir_orquestador(modelo, checkpointer=InMemorySaver(), informes=tmp_path)
    resultado = await consultar(grafo, PREGUNTA, hilo())
    assert "límite de 12 pasos" in resultado.aportes[0]["resultado"]
    assert resultado.tokens == 70000 and resultado.pendiente["accion"] == "seguir_con_costo_alto"


async def test_sin_pasar_el_tope_no_hay_pausa_y_se_cuentan_los_tokens(tmp_path):
    modelo = modelo_demo()
    modelo.tokens = 10
    grafo = construir_orquestador(modelo, checkpointer=InMemorySaver(), informes=tmp_path)
    resultado = await consultar(grafo, PREGUNTA, hilo())
    assert resultado.pendiente is None and resultado.tokens == 10 * 9


@pytest.mark.parametrize(
    "hilo_id,archivo",
    [("abc123", "informe-abc123.md"), ("../../windows/x", "informe-windowsx.md"), ("", "informe-sin-id.md")],
)
def test_el_nombre_del_informe_no_sale_de_la_carpeta(hilo_id, archivo):
    assert nombre_de_archivo({"configurable": {"thread_id": hilo_id}}) == archivo
