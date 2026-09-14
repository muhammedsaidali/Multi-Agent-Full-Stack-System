FROM python:3.13-slim-bookworm@sha256:ed86c82274b3c69b52fb5820f358f0bd7df0b603332063cb5c6e32bd220c3e6e

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app

RUN python -m venv /opt/venv

COPY pyproject.toml README.md alembic.ini ./
COPY apps ./apps
COPY evaluations ./evaluations
COPY infrastructure/alembic ./infrastructure/alembic
COPY packages ./packages

RUN python -m pip install --no-cache-dir . \
    && groupadd --system application \
    && useradd --system --gid application --home-dir /app --no-create-home application \
    && chown --recursive application:application /app

USER application

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"

CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
