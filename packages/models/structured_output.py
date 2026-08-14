"""Schema validation for structured model responses."""

from typing import TypeVar

from pydantic import BaseModel, ValidationError

from packages.models.errors import ModelResponseError

StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)


def parse_structured_output(
    content: str,
    schema: type[StructuredResultT],
) -> StructuredResultT:
    """Validate one JSON response without exposing malformed content in errors."""

    try:
        return schema.model_validate_json(content)
    except ValidationError as error:
        raise ModelResponseError(
            f"Ollama returned invalid structured output for {schema.__name__}"
        ) from error
