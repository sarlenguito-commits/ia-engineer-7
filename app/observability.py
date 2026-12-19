import logging
import os

from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from phoenix.otel import register

from app.config import ServicioSettings

logger = logging.getLogger("orquestador")


def iniciar_observabilidad(servicio: ServicioSettings) -> TracerProvider:
    os.environ.setdefault("ANTHROPIC_OPEN_TELEMETRY", "false")
    proveedor = register(
        project_name=servicio.phoenix_proyecto, endpoint=servicio.phoenix_endpoint, batch=True, verbose=False
    )
    LangChainInstrumentor().instrument(tracer_provider=proveedor)
    logger.info("Trazas hacia Phoenix en %s, proyecto %s", servicio.phoenix_endpoint, servicio.phoenix_proyecto)
    return proveedor


def detener_observabilidad(proveedor: TracerProvider) -> None:
    LangChainInstrumentor().uninstrument()
    proveedor.shutdown()
