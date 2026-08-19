"""Provider-neutral contract and injectable model gateway."""

from dataclasses import dataclass
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from packages.models.errors import ModelConnectionError, ModelUnavailableError

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class ModelHealth:
    """One provider health snapshot and its required model inventory."""

    provider: str
    reachable: bool
    available_models: frozenset[str]
    required_models: tuple[str, ...]
    detail: str | None = None

    @property
    def missing_models(self) -> tuple[str, ...]:
        """Return configured models absent from the provider inventory."""

        return tuple(model for model in self.required_models if model not in self.available_models)

    @property
    def healthy(self) -> bool:
        """Report whether the provider and every required model are ready."""

        return self.reachable and not self.missing_models


@runtime_checkable
class ModelProvider(Protocol):
    """Interface implemented by real and deterministic test providers."""

    @property
    def provider_name(self) -> str:
        """Return a stable provider identifier."""

        ...

    def check_health(self) -> ModelHealth:
        """Return provider reachability and model availability."""

        ...

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate a text response."""

        ...

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        """Generate and validate a schema-bound response."""

        ...

    def generate_embedding(self, text: str) -> list[float]:
        """Generate one embedding vector."""

        ...

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        """Analyze one image using the configured vision model."""

        ...

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        """Analyze one image and validate a schema-bound response."""

        ...


class ModelGateway:
    """Single application entry point for all model interactions."""

    def __init__(self, provider: ModelProvider) -> None:
        self._provider = provider

    @property
    def provider_name(self) -> str:
        """Return the injected provider's stable identifier."""

        return self._provider.provider_name

    def check_health(self) -> ModelHealth:
        """Return the injected provider's current health snapshot."""

        return self._provider.check_health()

    def ensure_ready(self) -> ModelHealth:
        """Raise controlled errors unless the provider and models are ready."""

        health = self.check_health()
        if not health.reachable:
            detail = f": {health.detail}" if health.detail else ""
            raise ModelConnectionError(f"Model provider '{health.provider}' is unreachable{detail}")
        if health.missing_models:
            raise ModelUnavailableError(health.missing_models)
        return health

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate text through the injected provider."""

        return self._provider.generate_text(prompt, system_prompt=system_prompt)

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        """Generate structured output through the injected provider."""

        return self._provider.generate_structured(
            prompt,
            schema,
            system_prompt=system_prompt,
        )

    def generate_embedding(self, text: str) -> list[float]:
        """Generate an embedding through the injected provider."""

        return self._provider.generate_embedding(text)

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        """Analyze an image through the injected provider."""

        return self._provider.analyze_image(prompt, image, media_type=media_type)

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        """Analyze an image through a schema-constrained provider request."""

        return self._provider.analyze_image_structured(
            prompt,
            image,
            schema,
            media_type=media_type,
        )
