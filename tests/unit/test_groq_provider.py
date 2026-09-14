"""Groq provider request, validation, and missing-key behavior."""

import json

import httpx
import pytest
from pydantic import BaseModel

from packages.config import Settings
from packages.models import GroqProvider, ModelConnectionError


class Answer(BaseModel):
    text: str


def settings(*, api_key: str | None = "secret") -> Settings:
    return Settings.model_validate(
        {
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_text_model": "local-text",
            "ollama_vision_model": "local-vision",
            "ollama_embedding_model": "local-embedding",
            "ollama_context_limit": 4096,
            "ollama_request_timeout_seconds": 30,
            "ollama_max_retries": 1,
            "groq_api_key": api_key,
            "groq_text_model": "openai/gpt-oss-20b",
        }
    )


def test_text_completion_uses_bearer_auth_and_configured_model() -> None:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Cloud answer"}}]},
        )

    client = httpx.Client(
        base_url="https://api.groq.com/openai/v1",
        transport=httpx.MockTransport(respond),
    )
    provider = GroqProvider(settings(), client=client)

    assert provider.generate_text("Question", system_prompt="Grounded only") == "Cloud answer"
    request = requests[0]
    assert request.headers["authorization"] == "Bearer secret"
    payload = json.loads(request.content)
    assert payload["model"] == "openai/gpt-oss-20b"
    assert payload["messages"] == [
        {"role": "system", "content": "Grounded only"},
        {"role": "user", "content": "Question"},
    ]


def test_structured_completion_sends_schema_and_validates_response() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["response_format"]["type"] == "json_schema"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"text":"Grounded"}'}}]},
        )

    client = httpx.Client(
        base_url="https://api.groq.com/openai/v1",
        transport=httpx.MockTransport(respond),
    )

    assert GroqProvider(settings(), client=client).generate_structured(
        "Question", Answer
    ) == Answer(text="Grounded")


def test_missing_api_key_is_a_controlled_configuration_error() -> None:
    provider = GroqProvider(settings(api_key=None))

    assert not provider.check_health().healthy
    with pytest.raises(ModelConnectionError, match="GROQ_API_KEY"):
        provider.generate_text("Question")
