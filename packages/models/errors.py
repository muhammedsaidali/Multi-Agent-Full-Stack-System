"""Stable application-facing errors for model operations."""

from collections.abc import Iterable


class ModelGatewayError(RuntimeError):
    """Base class for controlled model-gateway failures."""


class ModelConnectionError(ModelGatewayError):
    """Raised when a configured model provider cannot be reached."""


class ModelUnavailableError(ModelGatewayError):
    """Raised when one or more configured models are unavailable."""

    def __init__(self, models: Iterable[str]) -> None:
        self.models = tuple(dict.fromkeys(models))
        rendered = ", ".join(self.models) or "unknown"
        super().__init__(f"Configured model unavailable: {rendered}")


class ModelTimeoutError(ModelGatewayError):
    """Raised after a model operation exhausts its timeout retries."""

    def __init__(self, operation: str, attempts: int) -> None:
        self.operation = operation
        self.attempts = attempts
        super().__init__(f"Model operation '{operation}' timed out after {attempts} attempt(s)")


class ModelResponseError(ModelGatewayError):
    """Raised when a provider response cannot be validated or is empty."""
