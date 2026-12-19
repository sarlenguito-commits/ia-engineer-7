import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

from app.models import BUILDERS, MODEL_PREFIXES

BASE_DIR = Path(__file__).parent.parent
LIMITES = {"ge": "mayor o igual a", "le": "menor o igual a", "gt": "mayor que", "lt": "menor que"}


class ConfigError(Exception):
    pass


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_pasos: int = Field(default=6, ge=2, le=20)
    max_revisiones: int = Field(default=1, ge=0, le=3)
    recursion_limit: int = Field(default=40, ge=10, le=100)
    recursion_especialista: int = Field(default=12, ge=4, le=30)
    tope_tokens: int = Field(default=50000, ge=1000, le=1000000)

    @model_validator(mode="after")
    def alcanza_la_recursion(self) -> "Settings":
        necesario = 2 * self.max_pasos + 5 * self.max_revisiones + 4
        if self.recursion_limit < necesario:
            raise ValueError(
                f"RECURSION_LIMIT tiene que ser al menos {necesario} con MAX_PASOS={self.max_pasos} y "
                f"MAX_REVISIONES={self.max_revisiones}; se recibió {self.recursion_limit}"
            )
        return self


class ServicioSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    redis_url: str = Field(default="redis://127.0.0.1:6379", pattern=r"^rediss?://")
    workers: int = Field(default=5, ge=1, le=20)
    horas_trabajo: int = Field(default=24, ge=1, le=720)
    phoenix_endpoint: str = Field(default="http://127.0.0.1:6006/v1/traces", pattern=r"^https?://")
    phoenix_proyecto: str = Field(default="orquestador", min_length=1, max_length=100)


class LLMSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str = Field(min_length=1)
    api_key: SecretStr
    max_tokens: int = Field(default=4096, ge=64, le=8192)
    timeout: float = Field(default=30.0, gt=0, le=300)
    max_retries: int = Field(default=2, ge=0, le=5)

    @model_validator(mode="after")
    def validar_coherencia(self) -> "LLMSettings":
        prefijos = MODEL_PREFIXES[self.provider]
        if not self.model.lower().startswith(prefijos):
            raise ValueError(
                f"el modelo {self.model!r} no parece de {self.provider}; tendría que empezar con {' o '.join(prefijos)}"
            )
        return self


def explicar_errores(error: ValidationError) -> str:
    mensajes = []
    for detalle in error.errors():
        campo = ".".join(str(parte) for parte in detalle["loc"])
        if detalle["type"] in ("int_parsing", "float_parsing"):
            mensajes.append(f"{campo} tiene que ser un número; se recibió {detalle['input']!r}")
        elif set(detalle.get("ctx", {})) & set(LIMITES):
            clave = next(k for k in detalle["ctx"] if k in LIMITES)
            mensajes.append(f"{campo} tiene que ser {LIMITES[clave]} {detalle['ctx'][clave]}; se recibió {detalle['input']!r}")
        else:
            mensajes.append(detalle["msg"].removeprefix("Value error, "))
    return "; ".join(mensajes)


def read_env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    if env is None:
        load_dotenv(BASE_DIR / ".env")
        return os.environ
    return env


def presentes(env: Mapping[str, str], variables: dict[str, str]) -> dict[str, str]:
    return {campo: env[v].strip() for campo, v in variables.items() if env.get(v, "").strip()}


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = read_env(env)
    try:
        return Settings(
            **presentes(
                env,
                {
                    "max_pasos": "MAX_PASOS",
                    "max_revisiones": "MAX_REVISIONES",
                    "recursion_limit": "RECURSION_LIMIT",
                    "recursion_especialista": "RECURSION_ESPECIALISTA",
                    "tope_tokens": "TOPE_TOKENS",
                },
            )
        )
    except ValidationError as error:
        raise ConfigError(f"Configuración inválida: {explicar_errores(error)}") from error


def load_servicio_settings(env: Mapping[str, str] | None = None) -> ServicioSettings:
    env = read_env(env)
    try:
        return ServicioSettings(
            **presentes(
                env,
                {
                    "redis_url": "REDIS_URL",
                    "workers": "WORKERS",
                    "horas_trabajo": "HORAS_TRABAJO",
                    "phoenix_endpoint": "PHOENIX_ENDPOINT",
                    "phoenix_proyecto": "PHOENIX_PROYECTO",
                },
            )
        )
    except ValidationError as error:
        raise ConfigError(f"Configuración inválida: {explicar_errores(error)}") from error


def load_llm_settings(env: Mapping[str, str] | None = None) -> LLMSettings:
    env = read_env(env)
    provider = env.get("LLM_PROVIDER", "").strip().lower() or "anthropic"
    if provider not in BUILDERS:
        raise ConfigError(f"Proveedor desconocido: {provider}. Opciones: {', '.join(BUILDERS)}")
    prefijo = provider.upper()
    api_key = env.get(f"{prefijo}_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(f"Falta {prefijo}_API_KEY en el .env")
    model = env.get(f"{prefijo}_MODEL", "").strip()
    if not model:
        raise ConfigError(f"Falta {prefijo}_MODEL en el .env")
    try:
        return LLMSettings(
            provider=provider,
            model=model,
            api_key=SecretStr(api_key),
            **presentes(env, {"max_tokens": "LLM_MAX_TOKENS", "timeout": "LLM_TIMEOUT", "max_retries": "LLM_MAX_RETRIES"}),
        )
    except ValidationError as error:
        raise ConfigError(f"Configuración inválida: {explicar_errores(error)}") from error
