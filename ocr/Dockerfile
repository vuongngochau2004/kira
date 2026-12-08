# KIRA OCR server: PaddleOCR line detection + VietOCR recognition on an NVIDIA GPU (CUDA 13 wheels,
# driver >= 580; the container needs the GPU, see docker-compose.yml). Models are baked into the image
# at build time, so the container needs no internet access at run time.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH" \
    OCR_MODEL_DIR=/models/vietocr \
    PADDLE_PDX_CACHE_HOME=/models/paddlex \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True \
    OCR_DEVICE=gpu

WORKDIR /app

# libgl1/libglib2.0-0: OpenCV (pulled in by PaddleOCR); libgomp1: PaddlePaddle
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /bin/

# Dependencies first for layer caching. uv.lock is gitignored, so fall back to resolving
# (the model packages are pinned in pyproject.toml). uv's download cache lives in a build cache
# mount, not in the image: the CUDA wheels would otherwise be stored twice (about 10 GB).
COPY pyproject.toml uv.lock* ./
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ -f uv.lock ]; then uv sync --frozen --no-install-project --extra models; \
    else uv sync --no-install-project --extra models; fi

# VietOCR weights placed in weights/ are used as they are (checked against the SHA-256 in engine.py);
# with that folder empty, the build downloads them.
COPY weights/ /models/vietocr/

# Download the models (not loaded: the build has no GPU driver).
COPY ocr_server/ ocr_server/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --inexact --extra models && python -m ocr_server.engine

EXPOSE 8889
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD curl -fsS http://localhost:8889/health || exit 1
CMD ["uvicorn", "ocr_server.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8889"]
