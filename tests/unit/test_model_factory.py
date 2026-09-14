"""Tests for lazy model-gateway construction."""

from dataclasses import dataclass
from typing import TypeVar

import pytest
from pydantic import BaseModel

from packages.config import Settings
from packages.models import ModelGateway, ModelHealth, ModelProvider, create_model_gateway

pytestmark = pytest.mark.unit

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


@dataclass
class FactoryFakeProvider:
    """Complete provider contract used to test factory injection."""

    @property
    def provider_name(self) -> str:
        return "factory-fake"

    def check_health(self) -> ModelHealth:
        return ModelHealth(
            provider=self.provider_name,
            reachable=True,
            available_models=frozenset({"fake-model"}),
            required_models=("fake-model",),
        )

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        del prompt, system_prompt
        return "factory response"

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        del prompt, system_prompt
        return schema.model_validate({})

    def generate_embedding(self, text: str) -> list[float]:
        del text
        return [1.0]

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        del prompt, image, media_type
        return "factory image response"

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        del prompt, image, media_type
        return schema.model_validate({})


def configured_settings() -> Settings:
    """Build valid settings without reading environment or files."""

    return Settings.model_validate(
        {
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_text_model": "text-model",
            "ollama_vision_model": "vision-model",
            "ollama_embedding_model": "embedding-model",
            "ollama_context_limit": 4096,
            "ollama_request_timeout_seconds": 30,
            "ollama_max_retries": 1,
        }
    )


def test_factory_uses_injected_provider_without_configuration() -> None:
    """TC-2.9: injection bypasses settings and a live Ollama service."""

    provider = FactoryFakeProvider()

    gateway = create_model_gateway(provider=provider)

    assert isinstance(gateway, ModelGateway)
    assert isinstance(provider, ModelProvider)
    assert gateway.generate_text("ignored") == "factory response"


def test_factory_rejects_ambiguous_sources() -> None:
    """A caller cannot silently provide both settings and a provider."""

    with pytest.raises(ValueError, match="mutually exclusive"):
        create_model_gateway(
            settings=configured_settings(),
            provider=FactoryFakeProvider(),
        )


def test_factory_creates_selected_groq_gateway_lazily() -> None:
    gateway = create_model_gateway(settings=configured_settings(), provider_name="groq")

    assert gateway.provider_name == "groq"


def test_factory_rejects_unknown_provider() -> None:
    with pytest.raises(ValueError, match="unsupported model provider"):
        create_model_gateway(settings=configured_settings(), provider_name="unknown")
