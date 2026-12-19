import logging
from collections.abc import AsyncIterator
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger("orquestador")

SEGUNDOS_RESERVA = 30
INTERRUMPIDO = "La API se reinició antes de terminar este trabajo. Hay que enviarlo de nuevo."


class EstadoTrabajo(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Trabajo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(default_factory=lambda: uuid4().hex)
    estado: EstadoTrabajo = EstadoTrabajo.QUEUED
    pregunta: str
    guardar_informe: bool = False
    creado: datetime = Field(default_factory=datetime.now)
    actualizado: datetime = Field(default_factory=datetime.now)
    pendiente: dict[str, Any] | None = None
    aprobaciones: list[dict[str, Any]] = Field(default_factory=list)
    resultado: dict[str, Any] | None = None
    error: str | None = None


class ClienteRedis(Protocol):
    async def get(self, clave: str) -> str | None: ...

    async def set(self, clave: str, valor: str, ex: int | None = None, nx: bool = False) -> bool | None: ...

    async def ping(self) -> bool: ...

    def scan_iter(self, match: str) -> AsyncIterator[str]: ...


class RegistroTrabajos:
    def __init__(self, redis: ClienteRedis, horas: int = 24) -> None:
        self.redis = redis
        self.segundos = horas * 3600

    async def guardar(self, trabajo: Trabajo) -> Trabajo:
        trabajo.actualizado = datetime.now()
        await self.redis.set(f"job:{trabajo.job_id}", trabajo.model_dump_json(), ex=self.segundos)
        return trabajo

    async def obtener(self, job_id: str) -> Trabajo | None:
        valor = await self.redis.get(f"job:{job_id}")
        if valor is None:
            return None
        try:
            return Trabajo.model_validate_json(valor)
        except ValidationError:
            logger.warning("El trabajo %s tiene un formato que no se puede leer y se ignora", job_id)
            return None

    async def actualizar(self, job_id: str, **cambios: Any) -> Trabajo:
        trabajo = await self.obtener(job_id)
        if trabajo is None:
            raise KeyError(f"No existe el trabajo {job_id}")
        return await self.guardar(trabajo.model_copy(update=cambios))

    async def reservar_aprobacion(self, job_id: str, pausa: str) -> bool:
        return bool(await self.redis.set(f"aprobacion:{job_id}:{pausa}", "1", ex=SEGUNDOS_RESERVA, nx=True))

    async def cerrar_interrumpidos(self) -> int:
        cerrados = 0
        async for clave in self.redis.scan_iter("job:*"):
            job_id = clave.removeprefix("job:")
            trabajo = await self.obtener(job_id)
            if trabajo and trabajo.estado in (EstadoTrabajo.QUEUED, EstadoTrabajo.RUNNING):
                await self.actualizar(job_id, estado=EstadoTrabajo.FAILED, error=INTERRUMPIDO)
                cerrados += 1
        return cerrados
