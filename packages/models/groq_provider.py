"""Groq-backed text generation through its OpenAI-compatible HTTPS API."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from packages.config import Settings
from packages.models.errors import (
    ModelConnectionError,
    ModelRateLimitError,
    ModelResponseError,
    ModelTimeoutError,
    ModelUnavailableError,
)
from packages.models.gateway import ModelHealth

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)
OperationResultT = TypeVar("OperationResultT")


class GroqProvider:
    """Use Groq for text operations while keeping local-only modalities explicit."""

    def __init__(self, settings: Settings, *, client: httpx.Client | None = None) -> None:
        self._settings = settings
        api_key = settings.groq_api_key.get_secret_value().strip() if settings.groq_api_key else ""
        self._api_key = api_key
        self._client = client or httpx.Client(
            base_url=str(settings.groq_base_url).rstrip("/"),
            timeout=settings.groq_request_timeout_seconds,
        )

    @property
    def provider_name(self) -> str:
        return "groq"

    def check_health(self) -> ModelHealth:
        if not self._api_key:
            return ModelHealth(
                provider=self.provider_name,
                reachable=False,
                available_models=frozenset(),
                required_models=(self._settings.groq_text_model,),
                detail="GROQ_API_KEY is not configured",
            )
        try:
            response = self._client.get("/models", headers=self._headers)
            response.raise_for_status()
            payload = response.json()
            models = frozenset(
                item["id"]
                for item in payload.get("data", [])
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            )
        except (httpx.HTTPError, ValueError, TypeError) as error:
            return ModelHealth(
                provider=self.provider_name,
                reachable=False,
                available_models=frozenset(),
                required_models=(self._settings.groq_text_model,),
                detail=type(error).__name__,
            )
        return ModelHealth(
            provider=self.provider_name,
            reachable=True,
            available_models=models,
            required_models=(self._settings.groq_text_model,),
        )

    @property
    def _headers(self) -> dict[str, str]:
        if not self._api_key:
            raise ModelConnectionError("GROQ_API_KEY is not configured")
        return {"Authorization": f"Bearer {self._api_key}"}

    def _execute(self, operation: str, request: Callable[[], OperationResultT]) -> OperationResultT:
        attempts = self._settings.groq_max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                return request()
            except httpx.TimeoutException as error:
                if attempt == attempts:
                    raise ModelTimeoutError(operation, attempt) from error
            except httpx.HTTPStatusError as error:
                if error.response.status_code == 404:
                    raise ModelUnavailableError((self._settings.groq_text_model,)) from error
                if error.response.status_code == 429:
                    retry_after = _retry_after_seconds(error.response)
                    if attempt == attempts or (retry_after is not None and retry_after > 30):
                        raise ModelRateLimitError(retry_after) from error
                    time.sleep(retry_after if retry_after is not None else min(2**attempt, 8))
                    continue
                retryable = (
                    error.response.status_code in {408, 409, 425}
                    or error.response.status_code >= 500
                )
                if not retryable or attempt == attempts:
                    raise ModelResponseError(
                        f"Groq {operation} failed with status {error.response.status_code}"
                    ) from error
            except httpx.TransportError as error:
                if attempt == attempts:
                    raise ModelConnectionError(
                        f"Groq {operation} failed after {attempt} attempt(s)"
                    ) from error
        raise AssertionError("retry loop exhausted without returning or raising")

    def _completion(
        self,
        prompt: str,
        *,
        system_prompt: str | None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        if not prompt.strip():
            raise ValueError("prompt must not be empty")
        messages: list[dict[str, str]] = []
        if system_prompt is not None:
            if not system_prompt.strip():
                raise ValueError("system_prompt must not be empty")
            messages.append({"role": "system", "content": system_prompt.strip()})
        messages.append({"role": "user", "content": prompt.strip()})
        body: dict[str, Any] = {
            "model": self._settings.groq_text_model,
            "messages": messages,
            "temperature": 0,
        }
        if response_format is not None:
            body["response_format"] = response_format
        response = self._client.post("/chat/completions", headers=self._headers, json=body)
        response.raise_for_status()
        try:
            content_value = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as error:
            raise ModelResponseError("Groq returned an invalid completion response") from error
        if not isinstance(content_value, str):
            raise ModelResponseError("Groq returned an invalid completion response")
        content = content_value.strip()
        if not content:
            raise ModelResponseError("Groq returned an empty completion response")
        return content

    def generate_text(self, prompt: str, *, system_prompt: str | None = None) -> str:
        return self._execute(
            "text generation",
            lambda: self._completion(prompt, system_prompt=system_prompt),
        )

    def generate_structured(
        self,
        prompt: str,
        schema: type[StructuredResultT],
        *,
        system_prompt: str | None = None,
    ) -> StructuredResultT:
        def request() -> StructuredResultT:
            content = self._completion(
                prompt,
                system_prompt=system_prompt,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema.__name__,
                        "strict": False,
                        "schema": schema.model_json_schema(),
                    },
                },
            )
            try:
                return schema.model_validate_json(content)
            except ValidationError as error:
                raise ModelResponseError(
                    f"Groq returned invalid structured output for {schema.__name__}"
                ) from error

        return self._execute("structured generation", request)

    def generate_embedding(self, text: str) -> list[float]:
        del text
        raise ModelUnavailableError(("Groq embeddings",))

    def analyze_image(self, prompt: str, image: bytes, *, media_type: str = "image/png") -> str:
        del prompt, image, media_type
        raise ModelUnavailableError(("Groq vision",))

    def analyze_image_structured(
        self,
        prompt: str,
        image: bytes,
        schema: type[StructuredResultT],
        *,
        media_type: str = "image/png",
    ) -> StructuredResultT:
        del prompt, image, schema, media_type
        raise ModelUnavailableError(("Groq vision",))


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """Accept Groq's documented seconds header, never an unbounded delay."""

    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None
