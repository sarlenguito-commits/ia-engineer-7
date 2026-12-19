import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, Field

from app.agents.base import extraer_texto
from app.state import EstadoOrquestador

logger = logging.getLogger("orquestador")

ACCION = "guardar_informe"


class Aprobacion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aprobado: bool
    comentario: str = Field(default="", max_length=500)


def nombre_de_archivo(config: RunnableConfig) -> str:
    hilo = str(config.get("configurable", {}).get("thread_id", ""))
    limpio = re.sub(r"[^A-Za-z0-9_-]", "", hilo)[:64]
    return f"informe-{limpio or 'sin-id'}.md"


def ultima_respuesta(estado: EstadoOrquestador) -> str:
    respuestas = [m for m in estado["messages"] if isinstance(m, AIMessage)]
    return extraer_texto(respuestas[-1]) if respuestas else ""


def crear_guardar_informe(directorio: Path) -> Callable[[EstadoOrquestador, RunnableConfig], Awaitable[dict[str, Any]]]:
    async def nodo(estado: EstadoOrquestador, config: RunnableConfig) -> dict[str, Any]:
        archivo = directorio / nombre_de_archivo(config)
        respuesta = ultima_respuesta(estado)
        pedido = {"accion": ACCION, "archivo": archivo.name, "pregunta": estado["pregunta"], "respuesta": respuesta}
        aprobacion = Aprobacion.model_validate(interrupt(pedido))
        if not aprobacion.aprobado:
            logger.info("guardar_informe: rechazado (%s)", aprobacion.comentario or "sin comentario")
            return {"informe": ""}
        contenido = f"# Informe\n\nPregunta: {estado['pregunta']}\n\n{respuesta}\n"
        await asyncio.to_thread(directorio.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(archivo.write_text, contenido, encoding="utf-8")
        logger.info("guardar_informe: guardado en %s", archivo.name)
        return {"informe": archivo.name}

    return nodo
