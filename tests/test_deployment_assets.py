"""Structural deployment checks that run without a local Docker daemon."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "infrastructure" / "compose.yaml"
DOCKER = ROOT / "infrastructure" / "docker"


def test_api_image_runs_as_non_root_and_exposes_liveness() -> None:
    dockerfile = (DOCKER / "api.Dockerfile").read_text(encoding="utf-8")

    assert "USER application" in dockerfile
    assert "@sha256:" in dockerfile
    assert '"apps.api.main:app"' in dockerfile
    assert "/health/live" in dockerfile
    assert "alembic.ini" in dockerfile


def test_web_image_uses_reviewed_next_standalone_output() -> None:
    dockerfile = (DOCKER / "web.Dockerfile").read_text(encoding="utf-8")
    next_config = (ROOT / "apps" / "web" / "next.config.ts").read_text(encoding="utf-8")

    assert "COPY package.json package-lock.json tsconfig.json ./" in dockerfile
    assert 'output: "standalone"' in next_config
    assert "npm ci" in dockerfile
    assert dockerfile.count("@sha256:") == 3
    assert "USER application" in dockerfile
    assert 'CMD ["node", "apps/web/server.js"]' in dockerfile


def test_compose_declares_migration_api_web_and_qdrant_services() -> None:
    compose = COMPOSE.read_text(encoding="utf-8")

    for service in ("migrate:", "storage-init:", "api:", "web:", "qdrant:"):
        assert f"  {service}" in compose
    assert 'command: ["python", "-m", "apps.api.storage_init"]' in compose
    assert "condition: service_completed_successfully" in compose
    assert "qdrant-data:/qdrant/storage" in compose
    assert "127.0.0.1:${WEB_HOST_PORT:-8080}:3000" in compose
    assert "127.0.0.1:${POSTGRES_HOST_PORT:-5432}:5432" in compose
