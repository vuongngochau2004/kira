# KIRA OCR server (CPU): PaddleOCR line detection + VietOCR recognition. Models are baked into the
# image at build time, so the container needs no internet access at run time.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    OCR_MODEL_DIR=/models/vietocr \
    PADDLE_PDX_CACHE_HOME=/models/paddlex \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

WORKDIR /app

# libgl1/libglib2.0-0: OpenCV (pulled in by PaddleOCR); libgomp1: PaddlePaddle
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /bin/

# Dependencies first for layer caching. uv.lock is gitignored, so fall back to resolving
# (the model packages are pinned in pyproject.toml).
COPY pyproject.toml uv.lock* ./
RUN if [ -f uv.lock ]; then uv sync --frozen --no-install-project --extra models; \
    else uv sync --no-install-project --extra models; fi

COPY ocr_server/ ocr_server/
RUN uv sync --inexact --extra models && python -m ocr_server.engine

EXPOSE 8889
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD curl -fsS http://localhost:8889/health || exit 1
CMD ["uvicorn", "ocr_server.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8889"]
