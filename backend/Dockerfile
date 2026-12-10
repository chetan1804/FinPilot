# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

FROM base AS builder
# Optional extras, e.g. --build-arg UV_EXTRAS="--extra nemo" for the NeMo Guardrails provider
ARG UV_EXTRAS=""
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project $UV_EXTRAS
COPY backend/app ./app
COPY backend/alembic.ini ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev $UV_EXTRAS

FROM base AS runtime
RUN groupadd --system app && useradd --system --gid app --home /app app
COPY --from=builder /app /app
COPY config /config
ENV PATH="/app/.venv/bin:$PATH" MODELS_CONFIG_PATH=/config/models.yaml \
    HF_HOME=/tmp/hf FASTEMBED_CACHE_PATH=/tmp/fastembed
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
