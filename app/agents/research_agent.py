from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from app.agents.base import ejecutar_especialista, crear_especialista
from app.herramientas import HERRAMIENTAS_INVESTIGADOR
from app.state import EstadoOrquestador

NOMBRE = "investigador"

INSTRUCCIONES = """Sos el investigador de un equipo. Tu única fuente son los apuntes del curso, que consultás con la
herramienta buscar_en_apuntes.

Reglas:
- Buscá solo lo que te pide la instrucción. Podés hacer más de una búsqueda si la primera no alcanza.
- Respondé con los datos que encontraste, citando de dónde salen (archivo y sección). No inventes nada.
- Si los apuntes no tienen la información, decilo claramente en vez de completar con lo que sabés.
- No hagas cálculos: de eso se ocupa el analista."""


def crear_investigador(modelo: BaseChatModel) -> CompiledStateGraph:
    return crear_especialista(NOMBRE, modelo, HERRAMIENTAS_INVESTIGADOR, INSTRUCCIONES)


def contexto_investigador(estado: EstadoOrquestador) -> str:
    return f"Observaciones a corregir: {estado['observaciones']}" if estado["observaciones"] else ""


def crear_nodo_investigador(
    agente: CompiledStateGraph, recursion_limit: int
) -> Callable[[EstadoOrquestador], Awaitable[dict[str, Any]]]:
    return ejecutar_especialista(NOMBRE, agente, contexto_investigador, recursion_limit)
