"""Opt-in live acceptance tests for the configured Ollama gateway."""

from __future__ import annotations

import math
import os
from pathlib import Path

import pytest
from pydantic import BaseModel

from packages.models import ModelGateway, create_model_gateway

pytestmark = [pytest.mark.integration, pytest.mark.slow]

if os.getenv("RUN_OLLAMA_INTEGRATION") != "1":
    pytest.skip(
        "set RUN_OLLAMA_INTEGRATION=1 to run live Ollama acceptance tests",
        allow_module_level=True,
    )

ROOT = Path(__file__).resolve().parents[2]


class LiveStructuredAnswer(BaseModel):
    """Minimal schema used for live structured-output validation."""

    answer: str


@pytest.fixture(scope="module")
def gateway() -> ModelGateway:
    """Create one lazy gateway from the test process environment."""

    return create_model_gateway()


def test_live_ollama_health(gateway: ModelGateway) -> None:
    """TC-2.3: Ollama and every configured model report ready."""

    health = gateway.ensure_ready()

    assert health.healthy
    assert health.missing_models == ()


def test_live_text_generation(gateway: ModelGateway) -> None:
    """TC-2.5: a small real prompt returns non-empty text."""

    assert gateway.generate_text("Reply with exactly: gateway ready")


def test_live_structured_generation(gateway: ModelGateway) -> None:
    """TC-2.6: real structured output satisfies its Pydantic schema."""

    result = gateway.generate_structured(
        "Return JSON with answer set to structured ready.",
        LiveStructuredAnswer,
    )

    assert result.answer


def test_live_embedding_generation(gateway: ModelGateway) -> None:
    """The configured embedding model returns a finite, non-empty vector."""

    embedding = gateway.generate_embedding("gateway smoke test")

    assert embedding
    assert all(math.isfinite(value) for value in embedding)


def test_live_image_analysis(gateway: ModelGateway) -> None:
    """The configured vision model analyzes a retained baseline image."""

    image = (ROOT / "baseline" / "fixtures" / "images" / "office-desk.png").read_bytes()

    assert gateway.analyze_image("Describe the main objects briefly.", image)
