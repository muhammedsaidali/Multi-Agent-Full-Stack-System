"""Provider-neutral contract and injectable model gateway."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel

from packages.models.errors import ModelConnectionError, ModelUnavailableError
from packages.observability import Tracer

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

    def __init__(
        self,
        provider: ModelProvider,
        *,
        tracer: Tracer | None = None,
        model_versions: Mapping[str, str] | None = None,
    ) -> None:
        self._provider = provider
        self._tracer = tracer or Tracer()
        self._model_versions = dict(model_versions or {})

    @property
    def tracer(self) -> Tracer:
        """Return the shared tracer used for downstream query work."""

        return self._tracer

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

        attributes = self._request_attributes("text", prompt, system_prompt)
        with self._tracer.span("model.generate_text", attributes=attributes):
            result = self._provider.generate_text(prompt, system_prompt=system_prompt)
            attributes["output_tokens_estimated"] = _estimate_tokens(result)
            return result

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        """Generate structured output through the injected provider."""

        attributes = self._request_attributes("text", prompt, system_prompt)
        attributes["schema"] = schema.__name__
        with self._tracer.span("model.generate_structured", attributes=attributes):
            result = self._provider.generate_structured(
                prompt,
                schema,
                system_prompt=system_prompt,
            )
            attributes["output_tokens_estimated"] = _estimate_tokens(result.model_dump_json())
            return result

    def generate_embedding(self, text: str) -> list[float]:
        """Generate an embedding through the injected provider."""

        attributes = self._request_attributes("embedding", text, None)
        with self._tracer.span("model.generate_embedding", attributes=attributes):
            result = self._provider.generate_embedding(text)
            attributes["vector_dimensions"] = len(result)
            return result

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        """Analyze an image through the injected provider."""

        attributes = self._request_attributes("vision", prompt, None)
        attributes.update({"image_bytes": len(image), "media_type": media_type})
        with self._tracer.span("model.analyze_image", attributes=attributes):
            result = self._provider.analyze_image(prompt, image, media_type=media_type)
            attributes["output_tokens_estimated"] = _estimate_tokens(result)
            return result

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        """Analyze an image through a schema-constrained provider request."""

        attributes = self._request_attributes("vision", prompt, None)
        attributes.update(
            {
                "image_bytes": len(image),
                "media_type": media_type,
                "schema": schema.__name__,
            }
        )
        with self._tracer.span("model.analyze_image_structured", attributes=attributes):
            result = self._provider.analyze_image_structured(
                prompt,
                image,
                schema,
                media_type=media_type,
            )
            attributes["output_tokens_estimated"] = _estimate_tokens(result.model_dump_json())
            return result

    def _request_attributes(
        self,
        operation: str,
        prompt: str,
        system_prompt: str | None,
    ) -> dict[str, object]:
        return {
            "provider": self.provider_name,
            "model_version": self._model_versions.get(operation, "unconfigured"),
            "input_tokens_estimated": _estimate_tokens(prompt)
            + _estimate_tokens(system_prompt or ""),
            "has_system_prompt": system_prompt is not None,
        }


def _estimate_tokens(text: str) -> int:
    """Return a deterministic provider-neutral usage estimate without retaining text."""

    return (len(text) + 3) // 4 if text else 0
