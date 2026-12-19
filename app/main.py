import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import BASE_DIR, ConfigError, load_llm_settings, load_servicio_settings, load_settings
from app.graph import construir_orquestador
from app.hitl import Aprobacion
from app.jobs import EstadoTrabajo, RegistroTrabajos, Trabajo
from app.models import create_model
from app.observability import detener_observabilidad, iniciar_observabilidad
from app.runner import MAX_PREGUNTA
from app.worker import Worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("orquestador")


@dataclass
class Servicios:
    grafo: CompiledStateGraph
    registro: RegistroTrabajos
    workers: int


class Tarea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pregunta: str = Field(min_length=1, max_length=MAX_PREGUNTA)
    guardar_informe: bool = False


class Encolado(BaseModel):
    job_id: str
    estado: EstadoTrabajo


def abrir_checkpointer(redis_url: str, horas: int) -> AbstractAsyncContextManager[AsyncRedisSaver]:
    return AsyncRedisSaver.from_conn_string(redis_url, ttl={"default_ttl": horas * 60, "refresh_on_read": True})


async def comprobar_redis(redis: Redis) -> None:
    datos = redis.connection_pool.connection_kwargs
    try:
        await redis.ping()
    except RedisError as error:
        raise ConfigError(
            f"Redis no responde en {datos.get('host')}:{datos.get('port')} ({type(error).__name__}). "
            "Se levanta con: docker compose up -d"
        ) from None


@asynccontextmanager
async def servicios_reales() -> AsyncIterator[Servicios]:
    servicio = load_servicio_settings()
    settings = load_settings()
    modelo = create_model(load_llm_settings())
    proveedor = iniciar_observabilidad(servicio)
    redis = Redis.from_url(servicio.redis_url, decode_responses=True)
    try:
        await comprobar_redis(redis)
        async with abrir_checkpointer(servicio.redis_url, servicio.horas_trabajo) as checkpointer:
            await checkpointer.asetup()
            grafo = construir_orquestador(modelo, settings, checkpointer, BASE_DIR / "informes")
            yield Servicios(grafo, RegistroTrabajos(redis, servicio.horas_trabajo), servicio.workers)
    finally:
        await redis.aclose()
        detener_observabilidad(proveedor)


def crear_app(armar: Callable[[], AbstractAsyncContextManager[Servicios]] = servicios_reales) -> FastAPI:
    @asynccontextmanager
    async def ciclo(app: FastAPI) -> AsyncIterator[None]:
        async with armar() as servicios:
            cerrados = await servicios.registro.cerrar_interrumpidos()
            if cerrados:
                logger.warning("Trabajos que quedaron a medias en el arranque anterior y pasan a FAILED: %d", cerrados)
            worker = Worker(servicios.grafo, servicios.registro, servicios.workers)
            worker.iniciar()
            app.state.registro = servicios.registro
            app.state.worker = worker
            try:
                yield
            finally:
                await worker.detener()

    app = FastAPI(title="Orquestador multi-agente", lifespan=ciclo, telemetry={"tracing": False})

    @app.exception_handler(RedisError)
    async def sin_redis(request: Request, error: RedisError) -> JSONResponse:
        detalle = f"Redis no está disponible ({type(error).__name__})"
        return JSONResponse({"detail": detalle}, status.HTTP_503_SERVICE_UNAVAILABLE)

    async def buscar(request: Request, job_id: str) -> Trabajo:
        trabajo = await request.app.state.registro.obtener(job_id)
        if trabajo is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No existe el trabajo {job_id}")
        return trabajo

    @app.post("/tasks", status_code=status.HTTP_202_ACCEPTED)
    async def crear_tarea(tarea: Tarea, request: Request) -> Encolado:
        pregunta = tarea.pregunta.strip()
        if not pregunta:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "La pregunta está vacía")
        trabajo = await request.app.state.registro.guardar(
            Trabajo(pregunta=pregunta, guardar_informe=tarea.guardar_informe)
        )
        await request.app.state.worker.encolar(trabajo.job_id)
        return Encolado(job_id=trabajo.job_id, estado=trabajo.estado)

    @app.get("/tasks/{job_id}")
    async def ver_tarea(job_id: str, request: Request) -> Trabajo:
        return await buscar(request, job_id)

    @app.post("/tasks/{job_id}/approval", status_code=status.HTTP_202_ACCEPTED)
    async def aprobar(job_id: str, aprobacion: Aprobacion, request: Request) -> Encolado:
        trabajo = await buscar(request, job_id)
        registro: RegistroTrabajos = request.app.state.registro
        if trabajo.estado != EstadoTrabajo.WAITING_APPROVAL:
            raise HTTPException(status.HTTP_409_CONFLICT, f"El trabajo está en {trabajo.estado}, no espera aprobación")
        if not await registro.reservar_aprobacion(job_id, trabajo.pendiente["id"]):
            raise HTTPException(status.HTTP_409_CONFLICT, "Otra aprobación de esta pausa está en curso")
        respuesta = {
            "accion": trabajo.pendiente["accion"],
            **aprobacion.model_dump(),
            "fecha": datetime.now().isoformat(timespec="seconds"),
        }
        trabajo = await registro.actualizar(
            job_id, estado=EstadoTrabajo.QUEUED, aprobaciones=[*trabajo.aprobaciones, respuesta]
        )
        await request.app.state.worker.encolar(job_id, aprobacion.model_dump())
        return Encolado(job_id=job_id, estado=trabajo.estado)

    @app.get("/health")
    async def salud(request: Request) -> dict[str, str]:
        await request.app.state.registro.redis.ping()
        return {"estado": "ok"}

    return app


app = crear_app()
