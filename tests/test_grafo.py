import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from langgraph.checkpoint.memory import InMemorySaver

from app.config import Settings
from app.graph import construir_orquestador
from modelo_simulado import ModeloSimulado, llamada, modelo_demo
from app.runner import consultar
from app.state import estado_inicial
from app.supervisor import DecisionSupervisor, Veredicto

PREGUNTA = "Buscá cómo se define el F1-Score y calculalo para precisión 0,43 y recall 1,00."


def decision(siguiente, instruccion="", motivo="porque sí"):
    return DecisionSupervisor(siguiente=siguiente, instruccion=instruccion, motivo=motivo)


def nodos(resultado):
    return [p.nodo for p in resultado.pasos]


async def test_flujo_completo_investigador_analista_sintesis_validacion():
    resultado = await consultar(construir_orquestador(modelo_demo()), PREGUNTA)
    assert nodos(resultado) == ["supervisor", "investigador", "supervisor", "analista", "supervisor", "sintesis", "validacion"]
    assert resultado.terminado and resultado.validada
    assert [d["siguiente"] for d in resultado.decisiones] == ["investigador", "analista", "sintesis"]
    assert [a["agente"] for a in resultado.aportes] == ["investigador", "analista"]
    assert "metricas-de-recuperacion.md" in resultado.respuesta and "0,6014" in resultado.respuesta
    assert all(p.ms >= 0 for p in resultado.pasos)


async def test_cada_aporte_queda_registrado_con_su_paso_y_su_instruccion():
    resultado = await consultar(construir_orquestador(modelo_demo()), PREGUNTA)
    investigador, analista = resultado.aportes
    assert (investigador["paso"], analista["paso"]) == (1, 2)
    assert investigador["instruccion"].startswith("Buscá en los apuntes")
    assert "0,6014" in analista["resultado"]


async def test_los_mensajes_del_grafo_no_arrastran_el_trabajo_de_los_especialistas():
    modelo = modelo_demo()
    grafo = construir_orquestador(modelo)
    final = await grafo.ainvoke(estado_inicial(PREGUNTA), {"recursion_limit": 40})
    assert [type(m) for m in final["messages"]] == [HumanMessage, AIMessage]


async def test_el_especialista_recibe_solo_su_instruccion_y_el_contexto_necesario():
    modelo = modelo_demo()
    await consultar(construir_orquestador(modelo), PREGUNTA)
    entradas_analista = [e for e in modelo.entradas if any("Calculá el F1" in str(getattr(m, "content", "")) for m in e)]
    primera = entradas_analista[0]
    humano = [m for m in primera if isinstance(m, HumanMessage)][0].content
    assert humano.startswith("Calculá el F1 con precisión 0,43 y recall 1,00.")
    assert "Datos que encontró el investigador" in humano and "media armónica" in humano
    assert not any(isinstance(m, ToolMessage) and "resultados" in m.content for m in primera)
    assert PREGUNTA not in humano


async def test_el_supervisor_ve_los_aportes_acumulados():
    modelo = modelo_demo()
    await consultar(construir_orquestador(modelo), PREGUNTA)
    vistos = [entrada[1].content for nombre, entrada in modelo.estructuradas if nombre == "DecisionSupervisor"]
    assert "(todavía no hay aportes)" in vistos[0]
    assert "investigador" in vistos[1] and "analista" not in vistos[1].split("Aportes hasta ahora:")[1]
    assert "analista" in vistos[2]


async def test_la_validacion_rechaza_y_el_supervisor_pide_refinar():
    modelo = ModeloSimulado(
        responses=[
            llamada("buscar_en_apuntes", {"consulta": "F1-Score"}, "b1"),
            AIMessage(content="Es la media armónica (metricas-de-recuperacion.md)."),
            AIMessage(content="El F1 es la media armónica."),
            llamada("buscar_en_apuntes", {"consulta": "F1-Score media armónica fuente"}, "b2"),
            AIMessage(content="Definición en metricas-de-recuperacion.md, sección F1-Score."),
            AIMessage(content="Según metricas-de-recuperacion.md, el F1 es la media armónica."),
        ],
        decisiones=[
            decision("investigador", "Buscá el F1."),
            decision("sintesis"),
            decision("investigador", "Buscá de nuevo y devolvé la fuente completa."),
            decision("sintesis"),
        ],
        veredictos=[Veredicto(aprobada=False, observaciones="La respuesta no nombra el archivo de origen."), Veredicto(aprobada=True)],
    )
    resultado = await consultar(construir_orquestador(modelo), "¿Qué es el F1?")
    assert resultado.validada and resultado.respuesta.startswith("Según metricas")
    assert [(v["revision"], v["aprobada"]) for v in resultado.validaciones] == [(1, False), (2, True)]
    assert "archivo" in resultado.validaciones[0]["observaciones"]
    assert [a["revision"] for a in resultado.aportes] == [1, 2]
    nuevo = [entrada for nombre, entrada in modelo.estructuradas if nombre == "DecisionSupervisor"][2][1].content
    assert "Observaciones de la validación" in nuevo


async def test_si_se_acaban_las_revisiones_termina_sin_validar():
    modelo = ModeloSimulado(
        responses=[AIMessage(content="Respuesta sin fuente"), AIMessage(content="Otra respuesta sin fuente")],
        decisiones=[decision("sintesis"), decision("sintesis")],
        veredictos=[Veredicto(aprobada=False, observaciones="falta el cálculo"), Veredicto(aprobada=False, observaciones="sigue faltando")],
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(max_revisiones=1)), "p")
    assert resultado.terminado and not resultado.validada
    assert resultado.observaciones == "sigue faltando"
    assert [v["revision"] for v in resultado.validaciones] == [1, 2]
    assert resultado.respuesta == "Otra respuesta sin fuente"


async def test_sin_revisiones_permitidas_el_primer_rechazo_termina():
    modelo = ModeloSimulado(
        responses=[AIMessage(content="Respuesta")], decisiones=[decision("sintesis")], veredictos=[Veredicto(aprobada=False, observaciones="no")]
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(max_revisiones=0)), "p")
    assert nodos(resultado) == ["supervisor", "sintesis", "validacion"] and not resultado.validada


async def test_el_tope_de_pasos_corta_a_un_supervisor_que_nunca_termina():
    modelo = ModeloSimulado(
        responses=[
            llamada("buscar_en_apuntes", {"consulta": "F1"}, "b1"),
            AIMessage(content="Dato en metricas-de-recuperacion.md"),
            llamada("buscar_en_apuntes", {"consulta": "F1"}, "b2"),
            AIMessage(content="Dato en metricas-de-recuperacion.md"),
            AIMessage(content="Respuesta final en metricas-de-recuperacion.md"),
        ],
        decisiones=[decision("investigador", "Buscá.") for _ in range(10)],
        veredictos=[Veredicto(aprobada=True)],
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(max_pasos=2)), "p")
    assert [d["siguiente"] for d in resultado.decisiones] == ["investigador", "investigador", "sintesis"]
    assert "tope de 2 pasos" in resultado.decisiones[-1]["motivo"]
    assert resultado.terminado


async def test_despues_de_un_rechazo_en_el_tope_el_supervisor_puede_mandar_a_corregir_una_vez():
    modelo = ModeloSimulado(
        responses=[
            AIMessage(content="Dato en metricas-de-recuperacion.md"),
            AIMessage(content="F1 = 0,5"),
            AIMessage(content="Según metricas-de-recuperacion.md, el F1 da 0,5."),
            AIMessage(content="F1 = 0,6014"),
            AIMessage(content="Según metricas-de-recuperacion.md, el F1 da 0,6014."),
        ],
        decisiones=[
            decision("investigador", "Buscá."),
            decision("analista", "Calculá."),
            decision("analista", "Recalculá con precisión 0,43."),
        ],
        veredictos=[Veredicto(aprobada=False, observaciones="El analista tiene que recalcular."), Veredicto(aprobada=True)],
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(max_pasos=2)), "p")
    assert [d["siguiente"] for d in resultado.decisiones] == ["investigador", "analista", "sintesis", "analista", "sintesis"]
    assert all("tope de 2 pasos" in d["motivo"] for d in (resultado.decisiones[2], resultado.decisiones[4]))
    tras_el_rechazo = modelo.estructuradas[3][1][1].content
    assert "Pasos usados: 2 de 2. Llegaste al tope: tenés una sola delegación más" in tras_el_rechazo
    assert resultado.validada and "0,6014" in resultado.respuesta
    assert modelo.decisiones == []


async def test_un_error_de_la_api_en_el_supervisor_o_la_validacion_no_corta_la_consulta(caplog):
    modelo = ModeloSimulado(
        responses=[AIMessage(content="Respuesta")],
        decisiones=[TimeoutError("sin respuesta")],
        veredictos=[TimeoutError("sin respuesta")],
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(max_revisiones=0)), "p")
    assert resultado.terminado and not resultado.validada
    assert "la llamada al modelo falló" in resultado.decisiones[0]["motivo"]
    assert resultado.observaciones == "La validación no devolvió un veredicto válido."
    assert "falló la llamada al modelo (TimeoutError" in caplog.text


async def test_el_limite_de_recursion_viaja_con_el_grafo():
    grafo = construir_orquestador(modelo_demo(), Settings(max_pasos=2, max_revisiones=0, recursion_limit=10))
    assert grafo.config["recursion_limit"] == 10


async def test_un_especialista_que_no_para_queda_cortado_por_su_limite():
    modelo = ModeloSimulado(
        responses=[llamada("buscar_en_apuntes", {"consulta": "F1"}, f"b{i}") for i in range(30)],
        decisiones=[decision("investigador", "Buscá."), decision("sintesis")],
        veredictos=[Veredicto(aprobada=False, observaciones="x")],
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(recursion_especialista=4, max_revisiones=0)), "p")
    assert "límite de 4 pasos" in resultado.aportes[0]["resultado"]


async def test_el_limite_de_recursion_del_grafo_se_informa_sin_propagar_el_error():
    modelo = ModeloSimulado(responses=[AIMessage(content="x")], decisiones=[decision("sintesis")] * 3, veredictos=[Veredicto(aprobada=False, observaciones="x")] * 3)
    resultado = await consultar(construir_orquestador(modelo, Settings(max_revisiones=3)).with_config(recursion_limit=4), "p")
    assert not resultado.terminado and resultado.respuesta.startswith("No pude completar")
    assert "Última respuesta parcial: x" in resultado.respuesta


class ModeloQueFallaUnaVez(ModeloSimulado):
    fallas: int = 1

    def _generate(self, messages, *args, **kwargs):
        if self.fallas:
            self.fallas -= 1
            raise TimeoutError("la API no respondió")
        return super()._generate(messages, *args, **kwargs)


async def test_un_error_de_la_api_en_un_especialista_vuelve_al_supervisor_sin_cortar_la_consulta(caplog):
    modelo = ModeloQueFallaUnaVez(
        responses=[
            AIMessage(content="Dato en metricas-de-recuperacion.md"),
            AIMessage(content="Según metricas-de-recuperacion.md, es la media armónica."),
        ],
        decisiones=[decision("investigador", "Buscá."), decision("investigador", "Buscá de nuevo."), decision("sintesis")],
        veredictos=[Veredicto(aprobada=True)],
    )
    resultado = await consultar(construir_orquestador(modelo), "p")
    assert resultado.terminado and resultado.validada
    fallido, bueno = resultado.aportes
    assert fallido["resultado"].startswith("No pude completar la tarea por un error (TimeoutError)")
    assert "metricas-de-recuperacion.md" in bueno["resultado"]
    assert "falló la tarea: TimeoutError" in caplog.text


async def test_un_error_de_la_api_en_la_sintesis_corta_la_consulta_para_que_quede_en_failed():
    modelo = ModeloQueFallaUnaVez(
        responses=[AIMessage(content="Según metricas-de-recuperacion.md, es la media armónica.")],
        decisiones=[decision("sintesis")],
        veredictos=[],
    )
    with pytest.raises(TimeoutError, match="la API no respond"):
        await consultar(construir_orquestador(modelo), "p")


@pytest.mark.parametrize("guardar", [False, True])
@pytest.mark.parametrize("pasos,revisiones", [(4, 0), (6, 1), (5, 3)])
async def test_la_formula_de_recursion_alcanza_justo_para_el_peor_caso(pasos, revisiones, guardar, tmp_path):
    necesario = 2 * pasos + 5 * revisiones + 4
    with pytest.raises(ValueError, match=f"al menos {necesario}"):
        Settings(max_pasos=pasos, max_revisiones=revisiones, recursion_limit=necesario - 1)

    def peor_caso():
        return ModeloSimulado(
            responses=[AIMessage(content="Dato en metricas-de-recuperacion.md")],
            decisiones=[decision("investigador", "Buscá.") for _ in range(pasos + revisiones)],
            veredictos=[Veredicto(aprobada=False, observaciones="x") for _ in range(revisiones)]
            + [Veredicto(aprobada=guardar, observaciones="" if guardar else "x")],
        )

    def grafo():
        return construir_orquestador(peor_caso(), settings, InMemorySaver(), tmp_path)

    settings = Settings(max_pasos=pasos, max_revisiones=revisiones, recursion_limit=necesario)
    hilo = {"configurable": {"thread_id": "peor"}}
    completo = await consultar(grafo(), "p", hilo, guardar=guardar)
    corto = await consultar(grafo().with_config(recursion_limit=necesario - 1), "p", hilo, guardar=guardar)
    assert completo.terminado and bool(completo.pendiente) == guardar and not corto.terminado
    assert sum(d["siguiente"] == "investigador" for d in completo.decisiones) == pasos + revisiones


async def test_un_argumento_invalido_del_especialista_vuelve_en_espanol():
    modelo = ModeloSimulado(
        responses=[
            llamada("calcular_metricas", {"precision": 2, "recall": 1}, "c1"),
            llamada("calcular_metricas", {"precision": 0.5, "recall": 1}, "c2"),
            AIMessage(content="F1 = 0,6667"),
        ],
        decisiones=[decision("analista", "Calculá."), decision("sintesis")],
        veredictos=[Veredicto(aprobada=True)],
    )
    resultado = await consultar(construir_orquestador(modelo), "p")
    errores = [m for e in modelo.entradas for m in e if isinstance(m, ToolMessage) and m.status == "error"]
    assert errores and "no es válido" in errores[0].content and "precision" in errores[0].content
    assert "less than or equal to 1" in errores[0].content
    assert "0,6667" in resultado.aportes[0]["resultado"]


async def test_un_argumento_demasiado_largo_explica_el_limite_sin_repetirlo_entero():
    modelo = ModeloSimulado(
        responses=[llamada("calcular", {"expresion": "1+" * 150 + "1"}, "c1"), AIMessage(content="No pude.")],
        decisiones=[decision("analista", "Calculá."), decision("sintesis")],
        veredictos=[Veredicto(aprobada=True)],
    )
    await consultar(construir_orquestador(modelo), "p")
    error = next(m for e in modelo.entradas for m in e if isinstance(m, ToolMessage) and m.status == "error")
    assert "at most 200 characters" in error.content and len(error.content) < 300


async def test_una_respuesta_cortada_por_tokens_se_marca_en_el_aporte_y_en_la_sintesis(caplog):
    cortada = {"stop_reason": "max_tokens"}
    modelo = ModeloSimulado(
        responses=[
            llamada("buscar_en_apuntes", {"consulta": "F1"}, "b1"),
            AIMessage(content="Dato en metricas-de-recuperacion.md, secc", response_metadata=cortada),
            AIMessage(content="Respuesta en metricas-de-recuperacion.md, que se cort", response_metadata={"finish_reason": "length"}),
        ],
        decisiones=[decision("investigador", "Buscá."), decision("sintesis")],
        veredictos=[Veredicto(aprobada=False, observaciones="cortada")],
    )
    resultado = await consultar(construir_orquestador(modelo, Settings(max_revisiones=0)), "p")
    assert resultado.aportes[0]["resultado"].endswith("[respuesta cortada por el límite de tokens]")
    assert resultado.respuesta.endswith("[respuesta cortada por el límite de tokens]")
    assert "se cortó por el límite de tokens" in caplog.text


async def test_una_respuesta_completa_no_lleva_el_aviso_de_corte():
    resultado = await consultar(construir_orquestador(modelo_demo()), PREGUNTA)
    assert "[respuesta cortada" not in resultado.respuesta
    assert all("[respuesta cortada" not in a["resultado"] for a in resultado.aportes)


def test_el_diagrama_mermaid_nombra_todos_los_nodos():
    diagrama = construir_orquestador(ModeloSimulado(responses=[])).get_graph().draw_mermaid()
    for nodo in ("supervisor", "investigador", "analista", "sintesis", "validacion"):
        assert nodo in diagrama
    assert diagrama.startswith("---") or diagrama.startswith("graph")


@pytest.mark.parametrize("pregunta", ["", "   ", "a" * 1001])
async def test_preguntas_invalidas(pregunta):
    with pytest.raises(ValueError):
        await consultar(construir_orquestador(modelo_demo()), pregunta)


async def test_pregunta_en_el_limite():
    modelo = ModeloSimulado(responses=[AIMessage(content="ok")], decisiones=[decision("sintesis")], veredictos=[Veredicto(aprobada=True)])
    assert (await consultar(construir_orquestador(modelo), "a" * 1000)).terminado
