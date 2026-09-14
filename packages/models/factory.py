"""Lazy construction for the application model gateway."""

from packages.config import Settings, get_settings
from packages.models.gateway import ModelGateway, ModelProvider
from packages.models.groq_provider import GroqProvider
from packages.models.ollama_provider import OllamaProvider
from packages.observability import get_observability_runtime


def create_model_gateway(
    *,
    settings: Settings | None = None,
    provider: ModelProvider | None = None,
    provider_name: str = "ollama",
) -> ModelGateway:
    """Create a gateway from an injected provider or lazy Ollama configuration."""

    if settings is not None and provider is not None:
        raise ValueError("settings and provider are mutually exclusive")
    if provider is not None:
        return ModelGateway(provider)
    configured = settings or get_settings()
    observability = get_observability_runtime()
    if provider_name == "groq":
        return ModelGateway(
            GroqProvider(configured),
            tracer=observability.tracer,
            model_versions={"text": configured.groq_text_model},
        )
    if provider_name != "ollama":
        raise ValueError(f"unsupported model provider: {provider_name}")
    return ModelGateway(
        OllamaProvider(configured),
        tracer=observability.tracer,
        model_versions={
            "text": configured.ollama_text_model,
            "vision": configured.ollama_vision_model,
            "embedding": configured.ollama_embedding_model,
        },
    )
