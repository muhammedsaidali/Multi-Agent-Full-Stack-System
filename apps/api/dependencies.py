"""Lazy application dependencies shared by future API routes."""

from functools import lru_cache

from packages.models import ModelGateway, create_model_gateway


@lru_cache(maxsize=1)
def get_model_gateway() -> ModelGateway:
    """Return the process gateway without initializing it during import."""

    return create_model_gateway()
