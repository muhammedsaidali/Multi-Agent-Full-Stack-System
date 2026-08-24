"""Versioned route composition boundary."""

from fastapi import APIRouter

from apps.api.routes.auth import router as auth_router
from apps.api.routes.chat import router as chat_router
from apps.api.routes.conversations import router as conversations_router
from apps.api.routes.documents import router as documents_router
from apps.api.routes.ingestion_jobs import router as ingestion_jobs_router
from apps.api.routes.runs import router as runs_router
from apps.api.routes.workspaces import router as workspaces_router

api_router = APIRouter(prefix="/v1")
api_router.include_router(auth_router)
api_router.include_router(workspaces_router)
api_router.include_router(documents_router)
api_router.include_router(ingestion_jobs_router)
api_router.include_router(conversations_router)
api_router.include_router(chat_router)
api_router.include_router(runs_router)

__all__ = ["api_router"]
