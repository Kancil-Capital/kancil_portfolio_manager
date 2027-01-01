FROM ghcr.io/astral-sh/uv:0.9.17 AS uv

FROM python:3.12-slim-bookworm
# Chromium + driver: the Yahoo scraper opens a headless browser to get its cookies.
# libgomp1: the OpenMP runtime XGBoost needs.
RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium chromium-driver libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv

# Same layout as the repo: the backend reads ../models, which is mounted at runtime
WORKDIR /app/backend
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY . .

RUN useradd --create-home app
USER app
ENV PATH="/app/backend/.venv/bin:$PATH" PYTHONUNBUFFERED=1
EXPOSE 8000
# One worker only: the scheduler and several caches live in this process, so a second
# worker would run every scheduled job twice
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
