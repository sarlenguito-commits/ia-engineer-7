import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.prebuilt.tool_node import ToolInvocationError

from app.state import Aporte, EstadoOrquestador

logger = logging.getLogger("orquestador")


def explicar_error_herramienta(error: ToolInvocationError) -> str:
    if not isinstance(error, ToolInvocationError):
        raise error
    detalles = []
    for detalle in error.source.errors():
        campo = ".".join(str(parte) for parte in detalle["loc"]) or "argumentos"
        if detalle["type"] == "missing":
            detalles.append(f"falta el campo {campo}")
        elif detalle["type"] == "extra_forbidden":
            detalles.append(f"sobra el campo {campo}")
        else:
            recibido = repr(detalle["input"])
            recibido = recibido if len(recibido) <= 80 else recibido[:80] + "..."
            detalles.append(f"el campo {campo} no es válido ({detalle['msg']}; se recibió {recibido})")
    return f"Argumentos inválidos para {error.tool_name}: {'; '.join(detalles)}. Corregilos y volvé a llamar."


AVISO_CORTE = " [respuesta cortada por el límite de tokens]"


def fue_cortada(mensaje: BaseMessage) -> bool:
    metadata = mensaje.response_metadata
    return metadata.get("stop_reason") == "max_tokens" or metadata.get("finish_reason") == "length"


def contar_tokens(mensajes: list[BaseMessage]) -> int:
    return sum(m.usage_metadata["total_tokens"] for m in mensajes if isinstance(m, AIMessage) and m.usage_metadata)


def extraer_texto(mensaje: BaseMessage) -> str:
    contenido = mensaje.content
    if isinstance(contenido, str):
        return contenido
    return "".join(
        bloque if isinstance(bloque, str) else bloque.get("text", "")
        for bloque in contenido
        if isinstance(bloque, str) or bloque.get("type") == "text"
    )


def ejecutar_especialista(
    nombre: str,
    agente: CompiledStateGraph,
    contexto: Callable[[EstadoOrquestador], str],
    recursion_limit: int,
) -> Callable[[EstadoOrquestador], Awaitable[dict[str, Any]]]:
    async def nodo(estado: EstadoOrquestador) -> dict[str, Any]:
        instruccion = estado["instruccion"]
        extra = contexto(estado)
        entrada = instruccion if not extra else f"{instruccion}\n\n{extra}"
        inicio = time.perf_counter()
        mensajes: list[BaseMessage] = []
        try:
            async for parcial in agente.astream(
                {"messages": [HumanMessage(entrada)]}, {"recursion_limit": recursion_limit}, stream_mode="values"
            ):
                mensajes = parcial["messages"]
            final = mensajes[-1]
            texto = extraer_texto(final) or "El especialista no devolvió texto."
            if fue_cortada(final):
                logger.warning("%s: la respuesta se cortó por el límite de tokens", nombre)
                texto += AVISO_CORTE
        except GraphRecursionError:
            logger.error("%s: se alcanzó el límite de %d pasos", nombre, recursion_limit)
            texto = f"No pude completar la tarea: se alcanzó el límite de {recursion_limit} pasos."
        except Exception as error:
            logger.error("%s: falló la tarea: %s: %s", nombre, type(error).__name__, str(error)[:300])
            texto = f"No pude completar la tarea por un error ({type(error).__name__}). Se puede intentar de nuevo."
        logger.info("%s: tarea en %.0f ms", nombre, (time.perf_counter() - inicio) * 1000)
        revision = sum(1 for a in estado["aportes"] if a["agente"] == nombre) + 1
        aporte: Aporte = {
            "agente": nombre,
            "instruccion": instruccion,
            "resultado": texto,
            "paso": estado["pasos"],
            "revision": revision,
        }
        return {"aportes": [aporte], "tokens": contar_tokens(mensajes)}

    return nodo


def crear_especialista(
    nombre: str, modelo: BaseChatModel, herramientas: list[BaseTool], instrucciones: str
) -> CompiledStateGraph:
    con_herramientas = modelo.bind_tools(herramientas)

    async def llamar_modelo(estado: MessagesState) -> dict[str, Any]:
        inicio = time.perf_counter()
        respuesta = await con_herramientas.ainvoke([SystemMessage(instrucciones), *estado["messages"]])
        logger.info("%s: llamada al modelo en %.0f ms", nombre, (time.perf_counter() - inicio) * 1000)
        return {"messages": [respuesta]}

    grafo = StateGraph(MessagesState)
    grafo.add_node("modelo", llamar_modelo)
    grafo.add_node("herramientas", ToolNode(herramientas, handle_tool_errors=explicar_error_herramienta))
    grafo.add_edge(START, "modelo")
    grafo.add_conditional_edges("modelo", tools_condition, {"tools": "herramientas", END: END})
    grafo.add_edge("herramientas", "modelo")
    return grafo.compile(name=nombre)
