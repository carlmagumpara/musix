# syntax=docker/dockerfile:1

FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY app ./app

# Lightweight API image: FastAPI + FFmpeg, no ML runtime.
FROM base AS api
COPY requirements-api.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt \
    && useradd --create-home --uid 10001 musix \
    && mkdir -p /data && chown -R musix:musix /data /app
USER musix
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

# Test image for fast API/pipeline tests (uses a fake separator).
FROM api AS api-test
USER root
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY pytest.ini ./
COPY tests ./tests
RUN chown -R musix:musix /app
USER musix
CMD ["pytest", "-q", "-m", "not real"]

# Worker image: CPU PyTorch by default. Override TORCH_INDEX_URL for CUDA.
FROM base AS worker
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
ENV TORCH_HOME=/opt/torch
COPY requirements-api.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt \
    && pip install --no-cache-dir --index-url "${TORCH_INDEX_URL}" "torch==2.5.1" "torchaudio==2.5.1"
COPY requirements-worker.txt ./
RUN pip install --no-cache-dir -r requirements-worker.txt \
    && python -c "from demucs.pretrained import get_model; get_model('htdemucs')" \
    && useradd --create-home --uid 10001 musix \
    && mkdir -p /data && chown -R musix:musix /data /app
USER musix
CMD ["python", "-m", "app.worker"]

# Worker image with pytest for real-model integration tests.
FROM worker AS worker-test
USER root
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY pytest.ini ./
COPY tests ./tests
RUN chown -R musix:musix /app
USER musix
CMD ["pytest", "-q", "-m", "real"]
