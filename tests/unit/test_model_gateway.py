"""Tests for the provider-neutral model gateway contract."""

from dataclasses import dataclass, field
from typing import TypeVar

import pytest
from pydantic import BaseModel

from packages.models import (
    ModelConnectionError,
    ModelGateway,
    ModelHealth,
    ModelUnavailableError,
)
from packages.observability import InMemorySpanSink, Tracer

pytestmark = pytest.mark.unit

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


class Topic(BaseModel):
    """Small schema used to verify generic structured delegation."""

    name: str


@dataclass
class FakeModelProvider:
    """Deterministic in-memory provider requiring no Ollama process."""

    health: ModelHealth
    calls: list[str] = field(default_factory=list)

    @property
    def provider_name(self) -> str:
        return "fake"

    def check_health(self) -> ModelHealth:
        self.calls.append("check_health")
        return self.health

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        self.calls.append(f"text:{system_prompt}:{prompt}")
        return "deterministic text"

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        self.calls.append(f"structured:{system_prompt}:{prompt}")
        return schema.model_validate({"name": "deterministic topic"})

    def generate_embedding(self, text: str) -> list[float]:
        self.calls.append(f"embedding:{text}")
        return [0.25, 0.5, 0.75]

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        self.calls.append(f"image:{media_type}:{len(image)}:{prompt}")
        return "deterministic image analysis"

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        self.calls.append(f"structured-image:{media_type}:{len(image)}:{prompt}")
        return schema.model_validate({"name": "deterministic visual"})


def healthy_provider() -> FakeModelProvider:
    """Build a provider with every configured model available."""

    required = ("text-model", "vision-model", "embedding-model")
    return FakeModelProvider(
        ModelHealth(
            provider="fake",
            reachable=True,
            available_models=frozenset(required),
            required_models=required,
        )
    )


def test_gateway_uses_injected_provider_without_ollama() -> None:
    """TC-2.9: every operation is deterministic with an injected fake."""

    provider = healthy_provider()
    gateway = ModelGateway(provider)

    assert gateway.provider_name == "fake"
    assert gateway.generate_text("hello", system_prompt="concise") == "deterministic text"
    assert gateway.generate_structured("topic", Topic).name == "deterministic topic"
    assert gateway.generate_embedding("hello") == [0.25, 0.5, 0.75]
    assert gateway.analyze_image("describe", b"image") == "deterministic image analysis"
    assert gateway.analyze_image_structured("classify", b"image", Topic).name == (
        "deterministic visual"
    )
    assert provider.calls == [
        "text:concise:hello",
        "structured:None:topic",
        "embedding:hello",
        "image:image/png:5:describe",
        "structured-image:image/png:5:classify",
    ]


def test_gateway_records_redacted_model_usage_without_inputs() -> None:
    """TC-15.3/15.7: usage is traceable without retaining prompts or images."""

    sink = InMemorySpanSink()
    gateway = ModelGateway(
        healthy_provider(),
        tracer=Tracer(sink),
        model_versions={
            "text": "text-model",
            "vision": "vision-model",
            "embedding": "embedding-model",
        },
    )

    gateway.generate_text("private prompt", system_prompt="secret instruction")
    gateway.generate_structured("private topic", Topic)
    gateway.generate_embedding("private embedding input")
    gateway.analyze_image("private visual prompt", b"private-image")
    gateway.analyze_image_structured("private classification", b"private-image", Topic)

    spans = sink.spans()
    assert {span.name for span in spans} == {
        "model.generate_text",
        "model.generate_structured",
        "model.generate_embedding",
        "model.analyze_image",
        "model.analyze_image_structured",
    }
    assert all(span.attributes["provider"] == "fake" for span in spans)
    assert all("input_tokens_estimated" in span.attributes for span in spans)
    assert (
        next(span for span in spans if span.name == "model.generate_embedding").attributes[
            "vector_dimensions"
        ]
        == 3
    )
    serialized = " ".join(str(span.attributes) for span in spans)
    assert "private" not in serialized
    assert "secret instruction" not in serialized


def test_ensure_ready_returns_healthy_snapshot() -> None:
    """A reachable provider with all required models passes readiness."""

    gateway = ModelGateway(healthy_provider())

    health = gateway.ensure_ready()

    assert health.healthy
    assert health.missing_models == ()


def test_ensure_ready_reports_unreachable_provider() -> None:
    """Provider connection failures become a controlled gateway error."""

    provider = FakeModelProvider(
        ModelHealth(
            provider="fake",
            reachable=False,
            available_models=frozenset(),
            required_models=("text-model",),
            detail="connection refused",
        )
    )

    with pytest.raises(ModelConnectionError, match="connection refused"):
        ModelGateway(provider).ensure_ready()


def test_ensure_ready_reports_each_missing_model() -> None:
    """Missing configured models produce the specific unavailable error."""

    provider = FakeModelProvider(
        ModelHealth(
            provider="fake",
            reachable=True,
            available_models=frozenset({"text-model"}),
            required_models=("text-model", "vision-model", "embedding-model"),
        )
    )

    with pytest.raises(ModelUnavailableError) as captured:
        ModelGateway(provider).ensure_ready()

    assert captured.value.models == ("vision-model", "embedding-model")
