FROM ubuntu:24.04@sha256:33ceb71981b602c1a7443a53469e4dba065f7503eab3078a2d7a57a2ab987517

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app

RUN apt-get update \
    && apt-get upgrade --yes --no-install-recommends \
    && apt-get install --yes --no-install-recommends \
        python3-pip \
        python3-venv \
        tesseract-ocr \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

RUN python3 -m venv /opt/venv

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
