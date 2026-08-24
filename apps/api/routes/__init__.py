"""Versioned route composition boundary."""

from fastapi import APIRouter

from apps.api.routes.auth import router as auth_router

api_router = APIRouter(prefix="/v1")
api_router.include_router(auth_router)

__all__ = ["api_router"]
