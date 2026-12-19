import operator
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import HumanMessage
from langgraph.graph import MessagesState

Destino = Literal["investigador", "analista", "sintesis"]


class Aporte(TypedDict):
    agente: str
    instruccion: str
    resultado: str
    paso: int
    revision: int


class Decision(TypedDict):
    paso: int
    siguiente: str
    instruccion: str
    motivo: str


class Validacion(TypedDict):
    revision: int
    aprobada: bool
    observaciones: str


class EstadoOrquestador(MessagesState):
    pregunta: str
    siguiente: str
    instruccion: str
    aportes: Annotated[list[Aporte], operator.add]
    decisiones: Annotated[list[Decision], operator.add]
    validaciones: Annotated[list[Validacion], operator.add]
    pasos: int
    revisiones: int
    observaciones: str
    validada: bool
    guardar: bool
    informe: str
    tokens: Annotated[int, operator.add]
    costo: str


def estado_inicial(pregunta: str, guardar: bool = False) -> dict:
    return {
        "messages": [HumanMessage(pregunta)],
        "pregunta": pregunta,
        "siguiente": "",
        "instruccion": "",
        "aportes": [],
        "decisiones": [],
        "validaciones": [],
        "pasos": 0,
        "revisiones": 0,
        "observaciones": "",
        "validada": False,
        "guardar": guardar,
        "informe": "",
        "tokens": 0,
        "costo": "",
    }


def resultados_de(aportes: list[Aporte], agente: str) -> list[str]:
    return [a["resultado"] for a in aportes if a["agente"] == agente]


def juntar_versiones(resultados: list[str]) -> str:
    if len(resultados) == 1:
        return resultados[0]
    return "\n\n".join(f"Versión {numero}:\n{texto}" for numero, texto in enumerate(resultados, 1))
