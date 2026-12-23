FROM python:3.14-slim-bookworm AS build-container

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/matplotlib

# Install dependencies first for better Docker layer caching
COPY pyproject.toml uv.lock /app/
RUN uv sync --locked --no-dev --no-install-project

# Copy project source and install drive-ibd into /app/.venv
COPY ./src /app/src
COPY ./tests /app/tests
COPY LICENSE /app/LICENSE
COPY ./README.md /app/README.md

RUN uv sync --locked --no-dev --no-editable
RUN uv run --no-sync drive utilities test

FROM python:3.14-slim-bookworm AS runtime-container

LABEL maintainer="belowlab"
LABEL version="3.2.0b3"

WORKDIR /app

COPY --from=build-container /app/.venv /app/.venv
COPY --from=build-container /app/LICENSE /app/LICENSE
COPY --from=build-container /app/tests /app/tests

ENV PATH="/app/.venv/bin:$PATH" \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/matplotlib
