"""Tests for structured output and bounded Ollama retries."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from ollama import ChatResponse, EmbedResponse, ListResponse, Message, ResponseError
from pydantic import BaseModel, Field

from packages.config import Settings
from packages.models import ModelResponseError, ModelTimeoutError, ModelUnavailableError
from packages.models.ollama_provider import OllamaProvider

pytestmark = pytest.mark.unit


class StructuredAnswer(BaseModel):
    """Schema used to verify provider-side JSON constraints and parsing."""

    answer: str
    confidence: float = Field(ge=0, le=1)


@dataclass
class SequencedOllamaClient:
    """Return or raise a configured chat outcome on each attempt."""

    outcomes: list[ChatResponse | Exception]
    calls: int = 0
    formats: list[Mapping[str, Any] | None] = field(default_factory=list)

    def list(self) -> ListResponse:
        return ListResponse(models=[])

    def chat(
        self,
        model: str,
        messages: Sequence[Message],
        *,
        format: Mapping[str, Any] | None = None,
        options: Mapping[str, object] | None = None,
    ) -> ChatResponse:
        del model, messages, options
        self.formats.append(format)
        outcome = self.outcomes[self.calls]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def embed(
        self,
        model: str,
        text: str,
        *,
        options: Mapping[str, object] | None = None,
    ) -> EmbedResponse:
        del model, text, options
        return EmbedResponse(embeddings=[[0.1]])


def configured_settings(*, max_retries: int = 2) -> Settings:
    """Build valid settings with an explicit retry limit."""

    return Settings.model_validate(
        {
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_text_model": "text-model",
            "ollama_vision_model": "vision-model",
            "ollama_embedding_model": "embedding-model",
            "ollama_context_limit": 4096,
            "ollama_request_timeout_seconds": 30,
            "ollama_max_retries": max_retries,
        }
    )


def chat_response(content: str) -> ChatResponse:
    """Build one assistant response for a sequenced fake client."""

    return ChatResponse(message={"role": "assistant", "content": content})


def test_structured_output_satisfies_pydantic_schema() -> None:
    """TC-2.6: valid JSON is parsed into the requested schema."""

    client = SequencedOllamaClient([chat_response('{"answer":"grounded","confidence":0.9}')])
    provider = OllamaProvider(configured_settings(), client=client)

    result = provider.generate_structured("Answer", StructuredAnswer)

    assert result == StructuredAnswer(answer="grounded", confidence=0.9)
    assert client.calls == 1
    assert client.formats == [StructuredAnswer.model_json_schema()]


def test_malformed_structured_output_retries_then_succeeds() -> None:
    """A transient malformed response is retried within the configured bound."""

    client = SequencedOllamaClient(
        [
            chat_response("not-json"),
            chat_response('{"answer":"valid","confidence":0.5}'),
        ]
    )
    provider = OllamaProvider(configured_settings(max_retries=1), client=client)

    result = provider.generate_structured("Answer", StructuredAnswer)

    assert result.answer == "valid"
    assert client.calls == 2


def test_malformed_structured_output_stops_at_retry_limit() -> None:
    """TC-2.7: malformed output fails safely after exactly the retry limit."""

    client = SequencedOllamaClient([chat_response("not-json")] * 3)
    provider = OllamaProvider(configured_settings(max_retries=2), client=client)

    with pytest.raises(ModelResponseError, match="StructuredAnswer"):
        provider.generate_structured("Answer", StructuredAnswer)

    assert client.calls == 3


def test_provider_timeout_stops_at_retry_limit() -> None:
    """TC-2.8: timeouts retry as configured and return a controlled error."""

    request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
    client = SequencedOllamaClient([httpx.ReadTimeout("timed out", request=request)] * 3)
    provider = OllamaProvider(configured_settings(max_retries=2), client=client)

    with pytest.raises(ModelTimeoutError) as captured:
        provider.generate_text("Hello")

    assert captured.value.operation == "text generation"
    assert captured.value.attempts == 3
    assert client.calls == 3


def test_zero_retries_makes_exactly_one_attempt() -> None:
    """A zero retry setting performs the initial attempt only."""

    request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
    client = SequencedOllamaClient([httpx.ReadTimeout("timed out", request=request)])
    provider = OllamaProvider(configured_settings(max_retries=0), client=client)

    with pytest.raises(ModelTimeoutError) as captured:
        provider.generate_text("Hello")

    assert captured.value.attempts == 1
    assert client.calls == 1


def test_temporary_server_failure_retries() -> None:
    """Temporary Ollama response failures can recover within the retry bound."""

    client = SequencedOllamaClient([ResponseError("busy", 503), chat_response("recovered")])
    provider = OllamaProvider(configured_settings(max_retries=1), client=client)

    assert provider.generate_text("Hello") == "recovered"
    assert client.calls == 2


def test_missing_model_response_is_not_retried() -> None:
    """A missing model maps immediately to the specific unavailable error."""

    client = SequencedOllamaClient([ResponseError("model not found", 404)])
    provider = OllamaProvider(configured_settings(max_retries=2), client=client)

    with pytest.raises(ModelUnavailableError) as captured:
        provider.generate_text("Hello")

    assert captured.value.models == ("text-model",)
    assert client.calls == 1
