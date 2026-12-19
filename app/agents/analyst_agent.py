from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.graph.state import CompiledStateGraph

from app.agents.base import crear_especialista, ejecutar_especialista
from app.herramientas import HERRAMIENTAS_ANALISTA
from app.state import EstadoOrquestador, juntar_versiones, resultados_de

NOMBRE = "analista"

INSTRUCCIONES = """Sos el analista de un equipo. Hacés cuentas con las herramientas calcular_metricas y calcular.

Reglas:
- Usá solo los datos que te pasan en la instrucción y en el contexto. No inventes valores.
- Hacé las cuentas con las herramientas, nunca de cabeza. Mostrá la fórmula o la herramienta usada y el resultado.
- Calculá solo lo que te piden: no agregues comparaciones ni cuentas que nadie pidió.
- Si falta un dato para calcular, decí cuál falta en vez de suponerlo.
- Si los datos del investigador traen varias versiones que se contradicen, usá la más nueva.
- No busques información en los apuntes: de eso se ocupa el investigador."""


def crear_analista(modelo: BaseChatModel) -> CompiledStateGraph:
    return crear_especialista(NOMBRE, modelo, HERRAMIENTAS_ANALISTA, INSTRUCCIONES)


def contexto_analista(estado: EstadoOrquestador) -> str:
    partes = []
    investigacion = resultados_de(estado["aportes"], "investigador")
    if investigacion:
        partes.append(f"Datos que encontró el investigador:\n{juntar_versiones(investigacion)}")
    if estado["observaciones"]:
        partes.append(f"Observaciones a corregir: {estado['observaciones']}")
    return "\n\n".join(partes)


def crear_nodo_analista(
    agente: CompiledStateGraph, recursion_limit: int
) -> Callable[[EstadoOrquestador], Awaitable[dict[str, Any]]]:
    return ejecutar_especialista(NOMBRE, agente, contexto_analista, recursion_limit)
