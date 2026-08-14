"""Ollama-backed model provider."""

from typing import Protocol

import httpx
from ollama import Client, ListResponse, ResponseError

from packages.config import Settings
from packages.models.gateway import ModelHealth


class OllamaInventoryClient(Protocol):
    """Narrow Ollama inventory API used by the health check."""

    def list(self) -> ListResponse:
        """Return locally installed Ollama models."""

        ...


def _model_names(response: ListResponse) -> frozenset[str]:
    """Return model names plus aliases for Ollama's implicit latest tag."""

    names: set[str] = set()
    for model in response.models:
        if not model.model:
            continue
        names.add(model.model)
        if model.model.endswith(":latest"):
            names.add(model.model.removesuffix(":latest"))
    return frozenset(names)


class OllamaProvider:
    """Model provider configured for one local Ollama server."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: OllamaInventoryClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or Client(
            host=str(settings.ollama_base_url).rstrip("/"),
            timeout=settings.ollama_request_timeout_seconds,
        )

    @property
    def provider_name(self) -> str:
        """Return the provider identifier used in health reports."""

        return "ollama"

    @property
    def required_models(self) -> tuple[str, ...]:
        """Return configured models once each in operation order."""

        configured = (
            self._settings.ollama_text_model,
            self._settings.ollama_vision_model,
            self._settings.ollama_embedding_model,
        )
        return tuple(dict.fromkeys(configured))

    def check_health(self) -> ModelHealth:
        """Check Ollama reachability and required model availability."""

        try:
            response = self._client.list()
        except (httpx.HTTPError, ResponseError, OSError) as error:
            return ModelHealth(
                provider=self.provider_name,
                reachable=False,
                available_models=frozenset(),
                required_models=self.required_models,
                detail=f"{type(error).__name__}: {error}",
            )

        return ModelHealth(
            provider=self.provider_name,
            reachable=True,
            available_models=_model_names(response),
            required_models=self.required_models,
        )
