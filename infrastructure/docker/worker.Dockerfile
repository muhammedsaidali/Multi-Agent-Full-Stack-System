FROM python:3.13.15-slim-trixie@sha256:7ce4b6dfe35e55397b7cda544f8a13f191b7ae28dc5aad71fe664dbc9bc2623f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && apt-get install --yes --no-install-recommends tesseract-ocr \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY apps ./apps
COPY evaluations ./evaluations
COPY packages ./packages

RUN python -m pip install --no-cache-dir .

RUN groupadd --system application \
    && useradd --system --gid application --home-dir /app --no-create-home application \
    && chown --recursive application:application /app

USER application

CMD ["celery", "-A", "apps.worker.main:celery_app", "worker", "--loglevel=INFO", "--concurrency=1"]
