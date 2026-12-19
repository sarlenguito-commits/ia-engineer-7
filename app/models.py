from collections.abc import Callable
from typing import TYPE_CHECKING

from langchain_core.language_models import BaseChatModel

if TYPE_CHECKING:
    from app.config import LLMSettings

Builder = Callable[..., BaseChatModel]

BUILDERS: dict[str, Builder] = {}
MODEL_PREFIXES: dict[str, tuple[str, ...]] = {}


def register_provider(name: str, model_prefixes: tuple[str, ...]) -> Callable[[Builder], Builder]:
    def decorator(builder: Builder) -> Builder:
        BUILDERS[name] = builder
        MODEL_PREFIXES[name] = model_prefixes
        return builder

    return decorator


@register_provider("anthropic", ("claude",))
def build_anthropic(model: str, api_key: str, max_tokens: int, timeout: float, max_retries: int) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(
        model=model, api_key=api_key, max_tokens=max_tokens, timeout=timeout, max_retries=max_retries, output_version="v0"
    )


@register_provider("openai", ("gpt", "o1", "o3", "o4"))
def build_openai(model: str, api_key: str, max_tokens: int, timeout: float, max_retries: int) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(model=model, api_key=api_key, max_tokens=max_tokens, timeout=timeout, max_retries=max_retries)


def create_model(settings: "LLMSettings") -> BaseChatModel:
    return BUILDERS[settings.provider](
        model=settings.model,
        api_key=settings.api_key.get_secret_value(),
        max_tokens=settings.max_tokens,
        timeout=settings.timeout,
        max_retries=settings.max_retries,
    )
