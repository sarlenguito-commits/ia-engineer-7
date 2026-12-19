import asyncio
import logging
from typing import Any

from langgraph.graph.state import CompiledStateGraph
from openinference.instrumentation import using_session
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from app.jobs import EstadoTrabajo, RegistroTrabajos
from app.runner import consultar, reanudar

logger = logging.getLogger("orquestador")
tracer = trace.get_tracer("orquestador")


class Worker:
    def __init__(self, grafo: CompiledStateGraph, registro: RegistroTrabajos, cantidad: int) -> None:
        self.grafo = grafo
        self.registro = registro
        self.cantidad = cantidad
        self.cola: asyncio.Queue[tuple[str, dict[str, Any] | None]] = asyncio.Queue()
        self.tareas: list[asyncio.Task[None]] = []

    def iniciar(self) -> None:
        self.tareas = [asyncio.create_task(self.atender(numero)) for numero in range(self.cantidad)]

    async def detener(self) -> None:
        for tarea in self.tareas:
            tarea.cancel()
        await asyncio.gather(*self.tareas, return_exceptions=True)

    async def encolar(self, job_id: str, aprobacion: dict[str, Any] | None = None) -> None:
        await self.cola.put((job_id, aprobacion))

    async def atender(self, numero: int) -> None:
        while True:
            job_id, aprobacion = await self.cola.get()
            try:
                await self.procesar(job_id, aprobacion)
            except Exception:
                logger.exception("worker %d: no se pudo registrar el trabajo %s", numero, job_id)
            finally:
                self.cola.task_done()

    async def procesar(self, job_id: str, aprobacion: dict[str, Any] | None) -> None:
        with (
            tracer.start_as_current_span("trabajo") as span,
            using_session(job_id),
        ):
            span.set_attributes({"openinference.span.kind": "CHAIN", "session.id": job_id})
            try:
                await self.ejecutar(job_id, aprobacion, span)
            except Exception as error:
                logger.exception("Trabajo %s: falló", job_id)
                span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                await self.registro.actualizar(
                    job_id, estado=EstadoTrabajo.FAILED, error=f"{type(error).__name__}: {str(error)[:300]}"
                )
                return
            span.set_status(Status(StatusCode.OK))

    async def ejecutar(self, job_id: str, aprobacion: dict[str, Any] | None, span: trace.Span) -> None:
        trabajo = await self.registro.actualizar(job_id, estado=EstadoTrabajo.RUNNING, pendiente=None)
        span.set_attribute("input.value", trabajo.pregunta)
        config = {"configurable": {"thread_id": job_id}}
        if aprobacion is None:
            resultado = await consultar(self.grafo, trabajo.pregunta, config, trabajo.guardar_informe)
        else:
            resultado = await reanudar(self.grafo, trabajo.pregunta, aprobacion, config)
        span.set_attribute("output.value", resultado.respuesta)
        estado = EstadoTrabajo.WAITING_APPROVAL if resultado.pendiente else EstadoTrabajo.COMPLETED
        datos = resultado.model_dump(mode="json")
        if aprobacion is not None and trabajo.resultado:
            datos["pasos"] = trabajo.resultado["pasos"] + datos["pasos"]
        await self.registro.actualizar(job_id, estado=estado, pendiente=resultado.pendiente, resultado=datos)
        logger.info("Trabajo %s: %s", job_id, estado)

