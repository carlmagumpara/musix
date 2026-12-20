# syntax=docker/dockerfile:1

# Render.com single-service image: FastAPI (serving the built React SPA) + one
# Demucs worker in the same container so both share one Render persistent disk.
# Local development still uses backend/Dockerfile and frontend/Dockerfile via
# docker-compose.yml.

FROM node:24-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MUSIX_DATA_DIR=/data \
    MUSIX_STATIC_DIR=/app/frontend_dist \
    TORCH_HOME=/opt/torch
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements-api.txt backend/requirements-worker.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt \
    && pip install --no-cache-dir --index-url "${TORCH_INDEX_URL}" "torch==2.5.1" "torchaudio==2.5.1" \
    && pip install --no-cache-dir -r requirements-worker.txt \
    && python -c "from demucs.pretrained import get_model; get_model('htdemucs')"

COPY backend/app ./app
COPY --from=frontend /frontend/dist ./frontend_dist

RUN useradd --create-home --uid 10001 musix \
    && mkdir -p /data /opt/torch \
    && chown -R musix:musix /data /app /opt/torch

USER musix
EXPOSE 10000
CMD ["python", "-m", "app.render"]
