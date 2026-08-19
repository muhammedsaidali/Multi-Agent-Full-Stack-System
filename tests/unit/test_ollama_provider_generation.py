"""Tests for Ollama text, embedding, and image operations."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest
from ollama import ChatResponse, EmbedResponse, ListResponse, Message
from pydantic import BaseModel

from packages.config import Settings
from packages.models import ModelResponseError
from packages.models.ollama_provider import OllamaProvider

pytestmark = pytest.mark.unit


class Picture(BaseModel):
    description: str
    confidence: float


@dataclass
class FakeOllamaClient:
    """In-memory replacement for native Ollama generation calls."""

    chat_response: ChatResponse
    embed_response: EmbedResponse = field(
        default_factory=lambda: EmbedResponse(embeddings=[[0.1, 0.2, 0.3]])
    )
    chat_calls: list[tuple[str, Sequence[Message], Mapping[str, object] | None]] = field(
        default_factory=list
    )
    chat_formats: list[Mapping[str, Any] | None] = field(default_factory=list)
    embed_calls: list[tuple[str, str, Mapping[str, object] | None]] = field(default_factory=list)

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
        self.chat_calls.append((model, messages, options))
        self.chat_formats.append(format)
        return self.chat_response

    def embed(
        self,
        model: str,
        text: str,
        *,
        options: Mapping[str, object] | None = None,
    ) -> EmbedResponse:
        self.embed_calls.append((model, text, options))
        return self.embed_response


def configured_settings() -> Settings:
    """Build valid settings without environment or file access."""

    return Settings.model_validate(
        {
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_text_model": "text-model",
            "ollama_vision_model": "vision-model",
            "ollama_embedding_model": "embedding-model",
            "ollama_context_limit": 4096,
            "ollama_request_timeout_seconds": 30,
            "ollama_max_retries": 2,
        }
    )


def test_text_generation_returns_non_empty_content() -> None:
    """TC-2.5: a small prompt returns non-empty provider text."""

    client = FakeOllamaClient(ChatResponse(message={"role": "assistant", "content": "  hi  "}))
    provider = OllamaProvider(configured_settings(), client=client)

    result = provider.generate_text("Hello", system_prompt="Be concise")

    assert result == "hi"
    model, messages, options = client.chat_calls[0]
    assert model == "text-model"
    assert [(message.role, message.content) for message in messages] == [
        ("system", "Be concise"),
        ("user", "Hello"),
    ]
    assert options == {"num_ctx": 4096}


def test_empty_text_generation_fails_safely() -> None:
    """An empty model response is never returned as a successful answer."""

    client = FakeOllamaClient(ChatResponse(message={"role": "assistant", "content": "  "}))
    provider = OllamaProvider(configured_settings(), client=client)

    with pytest.raises(ModelResponseError, match="empty text"):
        provider.generate_text("Hello")


def test_embedding_generation_returns_one_vector() -> None:
    """Embedding calls use the configured model and preserve vector values."""

    client = FakeOllamaClient(ChatResponse(message={"role": "assistant", "content": "ok"}))
    provider = OllamaProvider(configured_settings(), client=client)

    result = provider.generate_embedding("vectorize this")

    assert result == [0.1, 0.2, 0.3]
    assert client.embed_calls == [("embedding-model", "vectorize this", {"num_ctx": 4096})]


def test_invalid_embedding_response_fails_safely() -> None:
    """A missing vector becomes a controlled response error."""

    client = FakeOllamaClient(
        ChatResponse(message={"role": "assistant", "content": "ok"}),
        embed_response=EmbedResponse(embeddings=[]),
    )
    provider = OllamaProvider(configured_settings(), client=client)

    with pytest.raises(ModelResponseError, match="invalid embedding"):
        provider.generate_embedding("vectorize this")


def test_image_analysis_sends_bytes_to_the_vision_model() -> None:
    """Image analysis sends one typed image message to the vision model."""

    client = FakeOllamaClient(
        ChatResponse(message={"role": "assistant", "content": "a blue square"})
    )
    provider = OllamaProvider(configured_settings(), client=client)

    result = provider.analyze_image("Describe it", b"image-bytes", media_type="image/png")

    assert result == "a blue square"
    model, messages, options = client.chat_calls[0]
    assert model == "vision-model"
    assert options == {"num_ctx": 4096}
    assert len(messages) == 1
    assert messages[0].content == "Describe it"
    assert messages[0].images is not None
    assert messages[0].images[0].value == b"image-bytes"


def test_structured_image_analysis_uses_vision_schema() -> None:
    """Vision JSON mode validates structured evidence with the requested schema."""

    client = FakeOllamaClient(
        ChatResponse(
            message={
                "role": "assistant",
                "content": '{"description":"a blue square","confidence":0.9}',
            }
        )
    )
    provider = OllamaProvider(configured_settings(), client=client)

    result = provider.analyze_image_structured(
        "Describe it",
        b"image-bytes",
        Picture,
        media_type="image/png",
    )

    assert result == Picture(description="a blue square", confidence=0.9)
    assert client.chat_formats == [Picture.model_json_schema()]
    assert client.chat_calls[0][0] == "vision-model"


@pytest.mark.parametrize(
    ("prompt", "image", "media_type", "expected"),
    [
        ("", b"image", "image/png", "prompt must not be empty"),
        ("describe", b"", "image/png", "image must not be empty"),
        ("describe", b"image", "text/plain", "media_type must be an image type"),
    ],
)
def test_image_analysis_rejects_invalid_inputs(
    prompt: str,
    image: bytes,
    media_type: str,
    expected: str,
) -> None:
    """Invalid image requests fail before contacting Ollama."""

    client = FakeOllamaClient(ChatResponse(message={"role": "assistant", "content": "ok"}))
    provider = OllamaProvider(configured_settings(), client=client)

    with pytest.raises(ValueError, match=expected):
        provider.analyze_image(prompt, image, media_type=media_type)

    assert client.chat_calls == []
