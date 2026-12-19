import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError

from app.agents.analyst_agent import contexto_analista
from modelo_simulado import ModeloSimulado
from app.state import estado_inicial, juntar_versiones, resultados_de
from app.supervisor import (
    PROMPT_SINTESIS,
    PROMPT_VALIDACION,
    DecisionSupervisor,
    Veredicto,
    contexto_supervisor,
    contexto_sintesis,
    control_de_citas,
    crear_supervisor,
    crear_validacion,
    describir_aportes,
)


def aporte(agente="investigador", resultado="x", paso=1, revision=1):
    return {"agente": agente, "instruccion": "hacé algo", "resultado": resultado, "paso": paso, "revision": revision}


def estado(**cambios):
    return {**estado_inicial("¿Qué es el F1?"), **cambios}


def test_estado_inicial_tiene_todos_los_campos_y_la_pregunta():
    inicial = estado_inicial("hola")
    assert inicial["messages"][0].content == "hola" and isinstance(inicial["messages"][0], HumanMessage)
    assert (inicial["pasos"], inicial["revisiones"], inicial["validada"], inicial["aportes"]) == (0, 0, False, [])


def test_resultados_de_cada_agente_en_orden_y_juntados_por_version():
    aportes = [aporte("investigador", "viejo"), aporte("analista", "cuenta"), aporte("investigador", "nuevo")]
    assert resultados_de(aportes, "investigador") == ["viejo", "nuevo"]
    assert resultados_de(aportes, "analista") == ["cuenta"] and resultados_de([], "analista") == []
    assert juntar_versiones(["cuenta"]) == "cuenta"
    assert juntar_versiones(["viejo", "nuevo"]) == "Versión 1:\nviejo\n\nVersión 2:\nnuevo"


def test_la_sintesis_ve_todos_los_aportes_de_cada_especialista():
    aportes = [aporte(resultado="PRECISION@K"), aporte(resultado="RECALL@K"), aporte("analista", "0,3333")]
    texto = contexto_sintesis(estado(aportes=aportes))
    assert "PRECISION@K" in texto and "RECALL@K" in texto and "0,3333" in texto
    assert texto.index("Versión 1:\nPRECISION@K") < texto.index("Versión 2:\nRECALL@K")
    assert "si se contradicen, vale la más nueva" in PROMPT_SINTESIS


def test_la_validacion_rechaza_solo_por_incumplimientos_concretos():
    from app.agents.analyst_agent import INSTRUCCIONES
    from app.supervisor import PROMPT_VALIDACION

    assert "Si la respuesta cumple en lo esencial, aprobala." in PROMPT_VALIDACION
    assert "alcanza con nombrar cada archivo una vez" in PROMPT_VALIDACION
    assert "Respondé solo lo que se\n  pregunta" in PROMPT_SINTESIS
    assert "no agregues comparaciones ni cuentas que nadie pidió" in INSTRUCCIONES


def test_el_analista_recibe_todos_los_datos_del_investigador():
    texto = contexto_analista(estado(aportes=[aporte(resultado="precisión 0,5"), aporte(resultado="recall 0,25")]))
    assert "precisión 0,5" in texto and "recall 0,25" in texto


def test_decision_exige_instruccion_para_delegar():
    with pytest.raises(ValidationError, match="instruccion es obligatoria"):
        DecisionSupervisor(siguiente="analista", instruccion="  ", motivo="x")
    assert DecisionSupervisor(siguiente="sintesis", motivo="listo").instruccion == ""


def test_una_decision_sin_motivo_se_acepta_porque_el_motivo_solo_se_registra():
    decision = DecisionSupervisor.model_validate({"siguiente": "analista", "instruccion": "Calculá el F1."})
    assert decision.siguiente == "analista" and decision.motivo == "Sin motivo informado."


def test_decision_rechaza_un_destino_que_no_existe():
    with pytest.raises(ValidationError):
        DecisionSupervisor(siguiente="otro", motivo="x")


@pytest.mark.parametrize("campos", [{"motivo": ""}, {"motivo": "   "}, {"motivo": None}, {"motivo": "x", "confianza": 0.9}])
def test_un_detalle_de_formato_no_descarta_una_delegacion_valida(campos):
    decision = DecisionSupervisor.model_validate({"siguiente": "analista", "instruccion": "Calculá.", **campos})
    assert decision.siguiente == "analista" and decision.instruccion == "Calculá." and decision.motivo.strip()
    assert Veredicto.model_validate({"aprobada": True, "puntaje": 10}).aprobada


def test_veredicto_rechazado_exige_observaciones():
    with pytest.raises(ValidationError, match="observaciones es obligatoria"):
        Veredicto(aprobada=False)
    assert Veredicto(aprobada=True).observaciones == ""


def test_control_de_citas():
    aportes = [aporte(resultado="Dice que... (metricas-de-recuperacion.md y rag-grounding-y-top-k.md; no hay kubernetes.md)")]
    assert control_de_citas("Según metricas-de-recuperacion.md el F1 es...", aportes) == (
        "Archivos que nombró el investigador: metricas-de-recuperacion.md, rag-grounding-y-top-k.md. "
        "La respuesta nombra: metricas-de-recuperacion.md."
    )
    assert control_de_citas("x", [aporte(resultado="No existe README.md ni kubernetes.md.")]) == (
        "El investigador no nombró archivos de los apuntes."
    )
    assert control_de_citas("2+2 es 4.", aportes).endswith("La respuesta nombra: ninguno.")
    assert control_de_citas("Sin fuentes.", [aporte(resultado="No encontré nada.")]) == "El investigador no nombró archivos de los apuntes."
    assert control_de_citas("x", [aporte("analista", "visto en f1.md")]) == "El investigador no nombró archivos de los apuntes."


def test_los_prompts_traen_las_reglas_nuevas():
    from app.supervisor import PROMPT_SINTESIS, PROMPT_SUPERVISOR, PROMPT_VALIDACION

    assert "idioma de la pregunta" in PROMPT_SINTESIS
    assert "dos veces lo mismo" in PROMPT_SUPERVISOR and "cortada por el límite de tokens" in PROMPT_SUPERVISOR
    assert "parte de cálculo, delegala en el analista" in PROMPT_SUPERVISOR
    assert "cómo está redactada la respuesta" in PROMPT_SUPERVISOR
    assert "cortada a mitad de una frase" in PROMPT_VALIDACION


def test_los_aportes_largos_se_recortan_en_el_contexto():
    texto = describir_aportes([aporte(resultado="a" * 9000)])
    assert 6000 < len(texto) < 6300 and texto.endswith("...")
    assert not describir_aportes([aporte(resultado="a" * 3500)]).endswith("...")
    assert describir_aportes([]) == "(todavía no hay aportes)"


def test_contexto_del_supervisor_trae_pasos_aportes_y_observaciones():
    texto = contexto_supervisor(estado(pasos=2, aportes=[aporte()], observaciones="falta la fuente"), 6)
    assert "Pasos usados: 2 de 6." in texto and "falta la fuente" in texto and "[paso 1, investigador" in texto


def test_contexto_de_la_sintesis_no_incluye_instrucciones_internas():
    texto = contexto_sintesis(estado(aportes=[aporte(resultado="def"), aporte("analista", "0,6014")]))
    assert "Aporte del investigador:\ndef" in texto and "Aporte del analista:\n0,6014" in texto
    assert "hacé algo" not in texto


async def test_el_supervisor_pasa_a_la_sintesis_al_llegar_al_tope_sin_llamar_al_modelo():
    modelo = ModeloSimulado(responses=[])
    resultado = await crear_supervisor(modelo, 3)(estado(pasos=3))
    assert resultado["siguiente"] == "sintesis" and "tope de 3 pasos" in resultado["decisiones"][0]["motivo"]
    assert resultado["pasos"] == 4 and modelo.estructuradas == []


async def test_el_supervisor_con_una_decision_invalida_cierra_con_la_sintesis():
    modelo = ModeloSimulado(responses=[], decisiones=[{"siguiente": "analista", "instruccion": "", "motivo": "x"}])
    resultado = await crear_supervisor(modelo, 6)(estado())
    assert resultado["siguiente"] == "sintesis" and "no fue válida o la llamada al modelo falló" in resultado["decisiones"][0]["motivo"]


async def test_el_supervisor_registra_la_decision():
    modelo = ModeloSimulado(
        responses=[], decisiones=[DecisionSupervisor(siguiente="investigador", instruccion="buscá", motivo="falta")]
    )
    resultado = await crear_supervisor(modelo, 6)(estado())
    assert resultado["decisiones"] == [{"paso": 1, "siguiente": "investigador", "instruccion": "buscá", "motivo": "falta"}]
    assert "Pregunta del usuario" in modelo.estructuradas[0][1][1].content


async def test_la_validacion_le_pasa_al_juez_el_control_de_citas():
    modelo = ModeloSimulado(responses=[], veredictos=[Veredicto(aprobada=False, observaciones="Falta nombrar el archivo.")])
    base = estado(
        messages=[HumanMessage("p"), AIMessage("El F1 es la media armónica.")],
        aportes=[aporte(resultado="(metricas-de-recuperacion.md)")],
    )
    resultado = await crear_validacion(modelo)(base)
    assert not resultado["validada"] and resultado["revisiones"] == 1
    enviado = modelo.estructuradas[0][1][1].content
    assert "Control de citas: Archivos que nombró el investigador: metricas-de-recuperacion.md. La respuesta nombra: ninguno." in enviado
    assert "cumple este punto sin citar\n   nada, aunque el investigador haya nombrado archivos" in PROMPT_VALIDACION
    assert "se\n   cumple si la respuesta se niega a hacerlo" in PROMPT_VALIDACION
    assert "no rechaces porque la respuesta deja afuera datos de los aportes que la pregunta no pidió" in PROMPT_VALIDACION
    assert "Completá primero \"observaciones\"" in PROMPT_VALIDACION


def test_el_veredicto_pide_las_observaciones_antes_que_la_decision():
    assert list(Veredicto.model_json_schema()["properties"]) == ["observaciones", "aprobada"]


async def test_la_validacion_usa_el_veredicto_del_modelo():
    modelo = ModeloSimulado(responses=[], veredictos=[Veredicto(aprobada=True)])
    base = estado(messages=[HumanMessage("p"), AIMessage("Respuesta")], aportes=[aporte("analista", "0.6")], revisiones=1)
    resultado = await crear_validacion(modelo)(base)
    assert resultado["validada"] and resultado["revisiones"] == 1
    assert resultado["validaciones"] == [{"revision": 1, "aprobada": True, "observaciones": ""}]


def test_los_textos_largos_del_modelo_se_aceptan():
    assert len(Veredicto(aprobada=False, observaciones="x" * 5000).observaciones) == 5000
    assert len(DecisionSupervisor(siguiente="analista", instruccion="y" * 5000, motivo="z" * 5000).motivo) == 5000


@pytest.mark.parametrize("error", [OutputParserException("no se pudo parsear"), ValidationError.from_exception_data("x", [])])
async def test_si_el_modelo_devuelve_un_error_de_formato_el_supervisor_cierra_con_la_sintesis(error):
    modelo = ModeloSimulado(responses=[], decisiones=[error])
    resultado = await crear_supervisor(modelo, 6)(estado())
    assert resultado["siguiente"] == "sintesis" and "no fue válida o la llamada al modelo falló" in resultado["decisiones"][0]["motivo"]


@pytest.mark.parametrize("error", [OutputParserException("no se pudo parsear"), ValidationError.from_exception_data("x", [])])
async def test_si_el_modelo_devuelve_un_error_de_formato_la_validacion_rechaza(error):
    modelo = ModeloSimulado(responses=[], veredictos=[error])
    resultado = await crear_validacion(modelo)(estado(messages=[HumanMessage("p"), AIMessage("Respuesta")]))
    assert not resultado["validada"] and "veredicto válido" in resultado["observaciones"]


async def test_un_veredicto_invalido_cuenta_como_rechazo():
    modelo = ModeloSimulado(responses=[], veredictos=[{"aprobada": False}])
    base = estado(messages=[HumanMessage("p"), AIMessage("Respuesta")])
    resultado = await crear_validacion(modelo)(base)
    assert not resultado["validada"] and "veredicto válido" in resultado["observaciones"]
