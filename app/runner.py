import logging
import time
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field

from app.agents.base import extraer_texto
from app.state import estado_inicial

logger = logging.getLogger("orquestador")

MAX_PREGUNTA = 1000
LIMITE_LANGGRAPH = 25
INTERRUPCION = "__interrupt__"


class PasoTraza(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodo: str
    detalle: str
    ms: float = Field(ge=0)


class Resultado(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pregunta: str
    respuesta: str
    terminado: bool
    validada: bool
    observaciones: str
    informe: str = ""
    tokens: int = 0
    pendiente: dict[str, Any] | None = None
    pasos: list[PasoTraza]
    decisiones: list[dict[str, Any]]
    aportes: list[dict[str, Any]]
    validaciones: list[dict[str, Any]]


def validar_pregunta(pregunta: str) -> str:
    pregunta = pregunta.strip()
    if not pregunta:
        raise ValueError("La pregunta está vacía")
    if len(pregunta) > MAX_PREGUNTA:
        raise ValueError(f"La pregunta no puede superar {MAX_PREGUNTA} caracteres; se recibieron {len(pregunta)}")
    return pregunta


def describir_cambio(nodo: str, cambios: dict[str, Any]) -> str:
    if nodo == "supervisor":
        decision = cambios["decisiones"][-1]
        return f"decide {decision['siguiente']}: {decision['motivo']}"
    if nodo in ("investigador", "analista"):
        return cambios["aportes"][-1]["resultado"]
    if nodo == "sintesis":
        return extraer_texto(cambios["messages"][-1])
    if nodo == "guardar_informe":
        return f"informe guardado en {cambios['informe']}" if cambios["informe"] else "informe no aprobado"
    validacion = cambios["validaciones"][-1]
    return ("aprobada" if validacion["aprobada"] else "rechazada") + (
        f": {validacion['observaciones']}" if validacion["observaciones"] else ""
    )


async def recorrer(
    grafo: CompiledStateGraph, entrada: Any, pregunta: str, config: RunnableConfig | None = None
) -> Resultado:
    recursion_limit = (grafo.config or {}).get("recursion_limit", LIMITE_LANGGRAPH)
    pasos: list[PasoTraza] = []
    acumulado: dict[str, Any] = {"aportes": [], "decisiones": [], "validaciones": []}
    final: dict[str, Any] = {"respuesta": "", "validada": False, "observaciones": "", "informe": "", "tokens": 0}
    pendiente = None
    terminado = True
    inicio = anterior = time.perf_counter()
    try:
        async for actualizacion in grafo.astream(entrada, config, stream_mode="updates"):
            ahora = time.perf_counter()
            ms = round((ahora - anterior) * 1000, 1)
            anterior = ahora
            for nodo, cambios in actualizacion.items():
                if nodo == INTERRUPCION:
                    pendiente = {**cambios[0].value, "id": cambios[0].id}
                    logger.info("Consulta en pausa: espera aprobación para %s", pendiente["accion"])
                    continue
                if not cambios:
                    continue
                logger.info("Nodo %s: %.0f ms", nodo, ms)
                pasos.append(PasoTraza(nodo=nodo, detalle=describir_cambio(nodo, cambios), ms=ms))
                for clave in acumulado:
                    acumulado[clave].extend(cambios.get(clave, []))
                for mensaje in cambios.get("messages", []):
                    if isinstance(mensaje, AIMessage):
                        final["respuesta"] = extraer_texto(mensaje)
                for clave in ("validada", "observaciones", "informe"):
                    if clave in cambios:
                        final[clave] = cambios[clave]
                final["tokens"] += cambios.get("tokens", 0)
    except GraphRecursionError:
        logger.error("Se alcanzó el límite de %d pasos del grafo", recursion_limit)
        terminado = False
        aviso = f"No pude completar la consulta: se alcanzó el límite de {recursion_limit} pasos del grafo."
        final["respuesta"] = f"{aviso}\nÚltima respuesta parcial: {final['respuesta']}" if final["respuesta"] else aviso
    if grafo.checkpointer and config and terminado:
        valores = (await grafo.aget_state(config)).values
        acumulado = {clave: valores[clave] for clave in acumulado}
        respuestas = [m for m in valores["messages"] if isinstance(m, AIMessage)]
        final = {
            "respuesta": extraer_texto(respuestas[-1]) if respuestas else "",
            "validada": valores["validada"],
            "observaciones": valores["observaciones"],
            "informe": valores["informe"],
            "tokens": valores["tokens"],
        }
    logger.info("Consulta en %.0f ms con %d pasos del grafo", (time.perf_counter() - inicio) * 1000, len(pasos))
    return Resultado(pregunta=pregunta, terminado=terminado, pendiente=pendiente, pasos=pasos, **final, **acumulado)


async def consultar(
    grafo: CompiledStateGraph, pregunta: str, config: RunnableConfig | None = None, guardar: bool = False
) -> Resultado:
    pregunta = validar_pregunta(pregunta)
    return await recorrer(grafo, estado_inicial(pregunta, guardar), pregunta, config)


async def reanudar(
    grafo: CompiledStateGraph, pregunta: str, aprobacion: dict[str, Any], config: RunnableConfig
) -> Resultado:
    return await recorrer(grafo, Command(resume=aprobacion), pregunta, config)
