# syntax=docker/dockerfile:1.7
# Multi-stage production image for TeamFlow SaaS (Django + FastAPI + Celery)
# Hardened: slim base, compiled wheels in builder stage, non-root runtime user, no secrets baked in.

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

COPY pyproject.toml README.md ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && mkdir -p apps config public_api \
    && touch apps/__init__.py config/__init__.py public_api/__init__.py \
    && /opt/venv/bin/pip install .

COPY apps ./apps
COPY config ./config
COPY public_api ./public_api
RUN /opt/venv/bin/pip install --no-deps .

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
    libpq5 \
    postgresql-client \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && find /usr /opt -depth \( -name 'setuptools' -o -name 'setuptools-*.dist-info' -o -name 'setuptools-*.egg-info' -o -name 'setuptools-*.whl' \) -exec rm -rf {} + \
    && groupadd --system --gid 10001 teamflow \
    && useradd --system --uid 10001 --gid teamflow --create-home teamflow

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=teamflow:teamflow . /app

# Ensure no vulnerable bundled setuptools metadata remains anywhere in runtime layers
RUN find /usr /opt -depth \( -name 'setuptools' -o -name 'setuptools-*.dist-info' -o -name 'setuptools-*.egg-info' -o -name 'setuptools-*.whl' \) -exec rm -rf {} +

USER teamflow

EXPOSE 8000 8001

CMD ["gunicorn", "config.asgi:application", "-k", "uvicorn.workers.UvicornWorker", "--bind", "0.0.0.0:8000", "--workers", "2"]
