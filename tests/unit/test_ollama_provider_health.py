"""Tests for Ollama reachability and model inventory checks."""

from dataclasses import dataclass

import httpx
import pytest
from ollama import ListResponse

from packages.config import Settings
from packages.models import ModelConnectionError, ModelGateway, ModelUnavailableError
from packages.models.ollama_provider import OllamaProvider

pytestmark = pytest.mark.unit


@dataclass
class FakeInventoryClient:
    """Deterministic replacement for Ollama's inventory endpoint."""

    response: ListResponse | Exception
    calls: int = 0

    def list(self) -> ListResponse:
        self.calls += 1
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def configured_settings() -> Settings:
    """Build valid settings without reading process environment or .env."""

    return Settings.model_validate(
        {
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_text_model": "text-model",
            "ollama_vision_model": "vision-model:latest",
            "ollama_embedding_model": "embedding-model:v1",
            "ollama_context_limit": 8192,
            "ollama_request_timeout_seconds": 30,
            "ollama_max_retries": 2,
        }
    )


def test_available_ollama_models_report_healthy() -> None:
    """TC-2.3: an available Ollama inventory reports healthy."""

    client = FakeInventoryClient(
        ListResponse(
            models=[
                {"model": "text-model:latest"},
                {"model": "vision-model:latest"},
                {"model": "embedding-model:v1"},
            ]
        )
    )
    provider = OllamaProvider(configured_settings(), client=client)

    assert client.calls == 0
    health = provider.check_health()

    assert client.calls == 1
    assert health.healthy
    assert health.reachable
    assert health.missing_models == ()
    assert "text-model" in health.available_models


def test_missing_ollama_model_raises_specific_error() -> None:
    """TC-2.4: readiness names the configured model Ollama lacks."""

    client = FakeInventoryClient(
        ListResponse(
            models=[
                {"model": "text-model:latest"},
                {"model": "embedding-model:v1"},
            ]
        )
    )
    gateway = ModelGateway(OllamaProvider(configured_settings(), client=client))

    with pytest.raises(ModelUnavailableError) as captured:
        gateway.ensure_ready()

    assert captured.value.models == ("vision-model:latest",)


def test_unreachable_ollama_returns_controlled_connection_error() -> None:
    """A transport failure is reported through the stable gateway error."""

    client = FakeInventoryClient(httpx.ConnectError("connection refused"))
    gateway = ModelGateway(OllamaProvider(configured_settings(), client=client))

    with pytest.raises(ModelConnectionError, match="connection refused"):
        gateway.ensure_ready()
