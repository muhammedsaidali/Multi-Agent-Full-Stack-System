"""Ollama-backed model provider."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol, TypeVar

import httpx
from ollama import ChatResponse, Client, EmbedResponse, Image, ListResponse, Message, ResponseError
from pydantic import BaseModel

from packages.config import Settings
from packages.models.errors import (
    ModelConnectionError,
    ModelResponseError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from packages.models.gateway import ModelHealth
from packages.models.structured_output import parse_structured_output

OperationResultT = TypeVar("OperationResultT")
StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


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
        format: Mapping[str, Any] | None = None,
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
        format: Mapping[str, Any] | None = None,
        options: Mapping[str, object] | None = None,
    ) -> ChatResponse:
        """Return one non-streaming chat response."""

        response = self._client.chat(
            model=model,
            messages=messages,
            stream=False,
            format=dict(format) if format is not None else None,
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

    @staticmethod
    def _temporary_response_error(error: ResponseError) -> bool:
        """Return whether an Ollama response status is safe to retry."""

        return error.status_code in {408, 409, 425, 429} or error.status_code >= 500

    def _execute_with_retries(
        self,
        operation: str,
        model: str,
        request: Callable[[], OperationResultT],
    ) -> OperationResultT:
        """Execute one operation using exactly the configured retry bound."""

        total_attempts = self._settings.ollama_max_retries + 1
        for attempt in range(1, total_attempts + 1):
            try:
                return request()
            except httpx.TimeoutException as error:
                if attempt == total_attempts:
                    raise ModelTimeoutError(operation, attempt) from error
            except ResponseError as error:
                if error.status_code == 404:
                    raise ModelUnavailableError((model,)) from error
                if not self._temporary_response_error(error):
                    raise ModelResponseError(
                        f"Ollama {operation} failed with status {error.status_code}"
                    ) from error
                if attempt == total_attempts:
                    raise ModelResponseError(
                        f"Ollama {operation} failed after {attempt} attempt(s)"
                    ) from error
            except (httpx.TransportError, OSError) as error:
                if attempt == total_attempts:
                    raise ModelConnectionError(
                        f"Ollama {operation} failed after {attempt} attempt(s)"
                    ) from error
            except ModelResponseError:
                if attempt == total_attempts:
                    raise
        raise AssertionError("retry loop exhausted without returning or raising")

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        """Generate a non-empty text response with the configured text model."""

        messages = self._messages(prompt, system_prompt)

        def request() -> str:
            response = self._client.chat(
                self._settings.ollama_text_model,
                messages,
                options=self._options,
            )
            return self._response_text(response, "text")

        return self._execute_with_retries(
            "text generation",
            self._settings.ollama_text_model,
            request,
        )

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        """Generate JSON and validate it against the requested Pydantic schema."""

        messages = self._messages(prompt, system_prompt)

        def request() -> StructuredResultT:
            response = self._client.chat(
                self._settings.ollama_text_model,
                messages,
                format=schema.model_json_schema(),
                options=self._options,
            )
            content = self._response_text(response, "structured")
            return parse_structured_output(content, schema)

        return self._execute_with_retries(
            "structured generation",
            self._settings.ollama_text_model,
            request,
        )

    def generate_embedding(self, text: str) -> list[float]:
        """Generate one non-empty embedding vector."""

        validated_text = self._required_text(text, "text")

        def request() -> list[float]:
            response = self._client.embed(
                self._settings.ollama_embedding_model,
                validated_text,
                options=self._options,
            )
            if len(response.embeddings) != 1 or not response.embeddings[0]:
                raise ModelResponseError("Ollama returned an invalid embedding response")
            return list(response.embeddings[0])

        return self._execute_with_retries(
            "embedding generation",
            self._settings.ollama_embedding_model,
            request,
        )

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

        def request() -> str:
            response = self._client.chat(
                self._settings.ollama_vision_model,
                [message],
                options=self._options,
            )
            return self._response_text(response, "image-analysis")

        return self._execute_with_retries(
            "image analysis",
            self._settings.ollama_vision_model,
            request,
        )

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        """Analyze an image using Ollama's schema-constrained JSON mode."""

        if not image:
            raise ValueError("image must not be empty")
        if not media_type.startswith("image/"):
            raise ValueError("media_type must be an image type")
        message = Message(
            role="user",
            content=self._required_text(prompt, "prompt"),
            images=[Image(value=image)],
        )

        def request() -> StructuredResultT:
            response = self._client.chat(
                self._settings.ollama_vision_model,
                [message],
                format=schema.model_json_schema(),
                options=self._options,
            )
            content = self._response_text(response, "structured image-analysis")
            return parse_structured_output(content, schema)

        return self._execute_with_retries(
            "structured image analysis",
            self._settings.ollama_vision_model,
            request,
        )
