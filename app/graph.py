from pathlib import Path
from typing import Literal, cast

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.analyst_agent import crear_analista, crear_nodo_analista
from app.agents.research_agent import crear_investigador, crear_nodo_investigador
from app.config import BASE_DIR, Settings
from app.hitl import crear_guardar_informe
from app.state import Destino, EstadoOrquestador
from app.supervisor import crear_sintesis, crear_supervisor, crear_validacion


def construir_orquestador(
    modelo: BaseChatModel,
    settings: Settings | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    informes: Path = BASE_DIR / "informes",
) -> CompiledStateGraph:
    settings = settings or Settings()

    def ruta_supervisor(estado: EstadoOrquestador) -> Literal["investigador", "analista", "sintesis"]:
        return cast(Destino, estado["siguiente"])

    def ruta_validacion(estado: EstadoOrquestador) -> Literal["supervisor", "guardar_informe", "__end__"]:
        if estado["validada"] and estado["guardar"]:
            return "guardar_informe"
        if estado["validada"] or estado["costo"] == "rechazado" or estado["revisiones"] > settings.max_revisiones:
            return END
        return "supervisor"

    grafo = StateGraph(EstadoOrquestador)
    grafo.add_node("supervisor", crear_supervisor(modelo, settings.max_pasos, settings.tope_tokens))
    grafo.add_node(
        "investigador", crear_nodo_investigador(crear_investigador(modelo), settings.recursion_especialista)
    )
    grafo.add_node("analista", crear_nodo_analista(crear_analista(modelo), settings.recursion_especialista))
    grafo.add_node("sintesis", crear_sintesis(modelo))
    grafo.add_node("validacion", crear_validacion(modelo))
    grafo.add_node("guardar_informe", crear_guardar_informe(informes))
    grafo.add_edge(START, "supervisor")
    grafo.add_conditional_edges(
        "supervisor",
        ruta_supervisor,
        {"investigador": "investigador", "analista": "analista", "sintesis": "sintesis"},
    )
    grafo.add_edge("investigador", "supervisor")
    grafo.add_edge("analista", "supervisor")
    grafo.add_edge("sintesis", "validacion")
    grafo.add_conditional_edges(
        "validacion",
        ruta_validacion,
        {"supervisor": "supervisor", "guardar_informe": "guardar_informe", END: END},
    )
    grafo.add_edge("guardar_informe", END)
    compilado = grafo.compile(name="orquestador", checkpointer=checkpointer)
    return compilado.with_config(recursion_limit=settings.recursion_limit)
