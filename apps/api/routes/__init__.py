"""Versioned route composition boundary."""

from fastapi import APIRouter

api_router = APIRouter(prefix="/v1")

__all__ = ["api_router"]
