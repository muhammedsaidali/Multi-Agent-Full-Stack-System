"""Ollama-backed model provider."""

from collections.abc import Mapping, Sequence
from typing import Protocol

import httpx
from ollama import ChatResponse, Client, EmbedResponse, Image, ListResponse, Message, ResponseError

from packages.config import Settings
from packages.models.errors import ModelResponseError
from packages.models.gateway import ModelHealth


class OllamaClient(Protocol):
    """Narrow native-client API used by the provider."""

    def list(self) -> ListResponse:
        """Return locally installed Ollama models."""

        ...

    def chat(
        self,
        model: str,
        messages: Sequence[Message],
        *,
        options: Mapping[str, object] | None = None,
    ) -> ChatResponse:
        """Return one non-streaming chat response."""

        ...

    def embed(
        self,
        model: str,
        text: str,
        *,
        options: Mapping[str, object] | None = None,
    ) -> EmbedResponse:
        """Return embeddings for one text value."""

        ...


class NativeOllamaClient:
    """Typed adapter around Ollama's broader native client signatures."""

    def __init__(self, host: str, timeout: float) -> None:
        self._client = Client(host=host, timeout=timeout)

    def list(self) -> ListResponse:
        """Return locally installed Ollama models."""

        return self._client.list()

    def chat(
        self,
        model: str,
        messages: Sequence[Message],
        *,
        options: Mapping[str, object] | None = None,
    ) -> ChatResponse:
        """Return one non-streaming chat response."""

        response = self._client.chat(
            model=model,
            messages=messages,
            stream=False,
            options=options,
        )
        if not isinstance(response, ChatResponse):
            raise ModelResponseError("Ollama unexpectedly returned a streaming response")
        return response

    def embed(
        self,
        model: str,
        text: str,
        *,
        options: Mapping[str, object] | None = None,
    ) -> EmbedResponse:
        """Return embeddings for one text value."""

        return self._client.embed(model=model, input=text, options=options)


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
        client: OllamaClient | None = None,
    ) -> None:
        self._settings = settings
        self._client = client or NativeOllamaClient(
            str(settings.ollama_base_url).rstrip("/"),
            settings.ollama_request_timeout_seconds,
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

    @property
    def _options(self) -> Mapping[str, object]:
        """Return request options shared by every configured model."""

        return {"num_ctx": self._settings.ollama_context_limit}

    @staticmethod
    def _required_text(value: str, label: str) -> str:
        """Return stripped input or reject an empty model request."""

        stripped = value.strip()
        if not stripped:
            raise ValueError(f"{label} must not be empty")
        return stripped

    @staticmethod
    def _response_text(response: ChatResponse, operation: str) -> str:
        """Return non-empty chat content through a stable response error."""

        content = (response.message.content or "").strip()
        if not content:
            raise ModelResponseError(f"Ollama returned an empty {operation} response")
        return content

    def _messages(self, prompt: str, system_prompt: str | None) -> list[Message]:
        """Build a typed text conversation for one request."""

        messages: list[Message] = []
        if system_prompt is not None:
            messages.append(
                Message(
                    role="system",
                    content=self._required_text(system_prompt, "system_prompt"),
                )
            )
        messages.append(Message(role="user", content=self._required_text(prompt, "prompt")))
        return messages

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate a non-empty text response with the configured text model."""

        response = self._client.chat(
            self._settings.ollama_text_model,
            self._messages(prompt, system_prompt),
            options=self._options,
        )
        return self._response_text(response, "text")

    def generate_embedding(self, text: str) -> list[float]:
        """Generate one non-empty embedding vector."""

        response = self._client.embed(
            self._settings.ollama_embedding_model,
            self._required_text(text, "text"),
            options=self._options,
        )
        if len(response.embeddings) != 1 or not response.embeddings[0]:
            raise ModelResponseError("Ollama returned an invalid embedding response")
        return list(response.embeddings[0])

    def analyze_image(
        self,
        prompt: str,
        image: bytes,
        *,
        media_type: str = "image/png",
    ) -> str:
        """Analyze one non-empty image with the configured vision model."""

        if not image:
            raise ValueError("image must not be empty")
        if not media_type.startswith("image/"):
            raise ValueError("media_type must be an image type")
        message = Message(
            role="user",
            content=self._required_text(prompt, "prompt"),
            images=[Image(value=image)],
        )
        response = self._client.chat(
            self._settings.ollama_vision_model,
            [message],
            options=self._options,
        )
        return self._response_text(response, "image-analysis")
