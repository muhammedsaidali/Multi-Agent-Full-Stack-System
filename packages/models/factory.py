"""Lazy construction for the application model gateway."""

from packages.config import Settings, get_settings
from packages.models.gateway import ModelGateway, ModelProvider
from packages.models.ollama_provider import OllamaProvider


def create_model_gateway(
    *,
    settings: Settings | None = None,
    provider: ModelProvider | None = None,
) -> ModelGateway:
    """Create a gateway from an injected provider or lazy Ollama configuration."""

    if settings is not None and provider is not None:
        raise ValueError("settings and provider are mutually exclusive")
    if provider is not None:
        return ModelGateway(provider)
    configured = settings or get_settings()
    return ModelGateway(
        OllamaProvider(configured),
        model_versions={
            "text": configured.ollama_text_model,
            "vision": configured.ollama_vision_model,
            "embedding": configured.ollama_embedding_model,
        },
    )
