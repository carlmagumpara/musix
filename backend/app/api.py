"""FastAPI application for upload, job status, and MP3 downloads."""

from __future__ import annotations

import logging
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .cleanup import expire_job, is_valid_job_id, job_outputs_dir, job_source_dir, remove_job_artifacts
from .config import Settings, get_settings
from .db import JobStore
from .errors import AppError
from .frontend import mount_frontend
from .pipeline import MUSIC_FILENAME, VOICE_FILENAME
from .schemas import JobError, JobOutput, JobResponse, PublicConfig
from .validation import (
    extension_for,
    file_too_large_error,
    normalize_filename,
    unsupported_format_error,
    validate_uploaded_audio,
)

logger = logging.getLogger("musix.api")

DOWNLOAD_FILES = {"voice": VOICE_FILENAME, "music": MUSIC_FILENAME}
DOWNLOAD_SUFFIXES = {"voice": "-voice.mp3", "music": "-bg.mp3"}
_HEADER_UNSAFE = re.compile(r'["\\]')
CHUNK_SIZE = 1024 * 1024
MULTIPART_OVERHEAD_ALLOWANCE = 2 * 1024 * 1024

# Mirrors frontend/nginx-security-headers.conf for the single-container Render
# image, where FastAPI serves the SPA without Nginx in front.
FRONTEND_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
        "font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; "
        "frame-ancestors 'none'"
    ),
}


def _iso(timestamp: float | None) -> datetime | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc)


def _download_filename(original_filename: str | None, kind: str) -> str:
    stem = Path(normalize_filename(original_filename)).stem or "audio"
    stem = _HEADER_UNSAFE.sub("_", stem)
    return f"{stem}{DOWNLOAD_SUFFIXES[kind]}"


def _job_response(job: dict[str, Any]) -> JobResponse:
    job_id = job["id"]
    status = job["status"]
    outputs: list[JobOutput] = []
    if status == "completed":
        outputs = [
            JobOutput(
                kind="voice",
                filename=_download_filename(job["original_filename"], "voice"),
                url=f"/api/jobs/{job_id}/download/voice",
                duration_seconds=job["duration_seconds"],
            ),
            JobOutput(
                kind="music",
                filename=_download_filename(job["original_filename"], "music"),
                url=f"/api/jobs/{job_id}/download/music",
                duration_seconds=job["duration_seconds"],
            ),
        ]
    error = None
    if job.get("error_code"):
        error = JobError(
            code=job["error_code"],
            message=job["error_message"] or "Something went wrong.",
            retryable=bool(job.get("error_retryable")),
        )
    return JobResponse(
        id=job_id,
        status=status,
        stage=job["stage"],
        progress=job["progress"],
        filename=job["original_filename"],
        duration_seconds=job["duration_seconds"],
        sample_rate=job["sample_rate"],
        bitrate_kbps=job["bitrate_kbps"],
        normalize=bool(job["normalize"]),
        created_at=_iso(job["created_at"]),  # type: ignore[arg-type]
        completed_at=_iso(job["finished_at"]) if status == "completed" else None,
        expires_at=_iso(job["expires_at"]) if status in ("completed", "expired") else None,
        error=error,
        outputs=outputs,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    store = JobStore(settings.db_path)

    app = FastAPI(
        title="Musix",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.store = store

    def get_job_or_404(job_id: str) -> dict[str, Any]:
        if not is_valid_job_id(job_id):
            raise AppError("JOB_NOT_FOUND")
        job = store.get_job(job_id)
        if job is None:
            raise AppError("JOB_NOT_FOUND")
        return job

    def expire_if_due(job: dict[str, Any]) -> dict[str, Any]:
        expires_at = job.get("expires_at")
        if (
            job["status"] in ("completed", "failed")
            and expires_at is not None
            and expires_at <= time.time()
        ):
            expire_job(store, settings, job["id"])
            refreshed = store.get_job(job["id"])
            if refreshed is not None:
                return refreshed
            raise AppError("JOB_EXPIRED")
        return job

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = uuid4().hex[:12]
        request.state.request_id = request_id
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "Unhandled error request_id=%s method=%s path=%s",
                request_id,
                request.method,
                request.url.path,
            )
            response = JSONResponse(AppError("INTERNAL_ERROR").body(), status_code=500)
        response.headers["X-Request-ID"] = request_id
        if settings.static_dir is not None:
            for name, value in FRONTEND_SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        elif settings.static_dir is not None:
            if request.url.path.startswith("/assets/"):
                response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
            elif request.url.path == "/favicon.svg":
                response.headers.setdefault("Cache-Control", "public, max-age=86400")
            else:
                response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        headers: dict[str, str] = {}
        if exc.code == "QUEUE_FULL":
            headers["Retry-After"] = "5"
        return JSONResponse(exc.body(), status_code=exc.http_status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        logger.info("Invalid request request_id=%s errors=%d", getattr(request.state, "request_id", "-"), len(exc.errors()))
        return JSONResponse(AppError("INVALID_REQUEST").body(), status_code=400)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            error = AppError("NOT_FOUND")
        elif exc.status_code == 405:
            error = AppError("METHOD_NOT_ALLOWED")
        elif exc.status_code == 413:
            error = file_too_large_error(settings)
        elif exc.status_code == 400:
            error = AppError("INVALID_UPLOAD")
        elif exc.status_code >= 500:
            error = AppError("INTERNAL_ERROR", http_status=exc.status_code)
        else:
            error = AppError("INVALID_REQUEST", http_status=exc.status_code)
        return JSONResponse(error.body(), status_code=exc.status_code, headers={"Cache-Control": "no-store"})

    @app.get("/api/health")
    def health() -> dict[str, str]:
        store.count_active()
        return {"status": "ok"}

    @app.get("/api/config", response_model=PublicConfig)
    def public_config() -> PublicConfig:
        return PublicConfig(
            accepted_formats=["mp3", "wav", "m4a"],
            max_file_size_bytes=settings.max_file_size_bytes,
            max_file_size_mb=settings.max_file_size_mb,
            min_duration_seconds=settings.min_duration_seconds,
            max_duration_seconds=settings.max_duration_seconds,
            bitrates_kbps=sorted(settings.allowed_bitrates),
            default_bitrate_kbps=settings.mp3_bitrate_default,
            normalize_default=False,
            retention_minutes=settings.retention_minutes,
            max_queue_size=settings.max_queue_size,
        )

    @app.post("/api/jobs", response_model=JobResponse, status_code=202)
    async def create_job(
        request: Request,
        file: UploadFile = File(...),
        bitrate_kbps: int | None = Form(default=None),
        normalize: bool = Form(default=False),
    ) -> JobResponse:
        if store.count_active() >= settings.max_queue_size:
            raise AppError("QUEUE_FULL")

        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit():
            if int(content_length) > settings.max_file_size_bytes + MULTIPART_OVERHEAD_ALLOWANCE:
                raise file_too_large_error(settings)

        bitrate = settings.mp3_bitrate_default if bitrate_kbps is None else bitrate_kbps
        if bitrate not in settings.allowed_bitrates:
            allowed = ", ".join(str(value) for value in sorted(settings.allowed_bitrates))
            raise AppError("INVALID_OPTIONS", f"Choose an MP3 bitrate from {allowed} kbps.")

        filename = normalize_filename(file.filename)
        extension = extension_for(filename)
        if extension is None:
            await file.close()
            raise unsupported_format_error(filename)

        job_id = uuid4().hex
        job_dir = job_source_dir(settings, job_id)
        job_dir.mkdir(parents=True, exist_ok=False)
        part_path = job_dir / "upload.part"

        try:
            size = 0
            with part_path.open("wb") as output:
                while True:
                    chunk = await file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > settings.max_file_size_bytes:
                        raise file_too_large_error(settings)
                    output.write(chunk)

            if size == 0:
                raise AppError("EMPTY_FILE")

            info = await run_in_threadpool(validate_uploaded_audio, part_path, filename, settings)
            final_path = job_dir / f"source.{extension}"
            part_path.replace(final_path)

            job = await run_in_threadpool(
                lambda: store.create_job_if_capacity(
                    job_id=job_id,
                    filename=filename,
                    extension=extension,
                    size=size,
                    duration_seconds=info.duration_seconds,
                    sample_rate=info.sample_rate,
                    channels=info.channels,
                    bitrate_kbps=bitrate,
                    normalize=normalize,
                    max_active=settings.max_queue_size,
                )
            )
            if job is None:
                raise AppError("QUEUE_FULL")
            return _job_response(job)
        except BaseException:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        finally:
            await file.close()

    @app.get("/api/jobs/{job_id}", response_model=JobResponse)
    def get_job(job_id: str) -> JobResponse:
        job = expire_if_due(get_job_or_404(job_id))
        return _job_response(job)

    @app.get("/api/jobs/{job_id}/download/{kind}")
    def download_job_output(
        job_id: str,
        kind: str,
        download: bool = Query(default=False),
    ) -> FileResponse:
        if kind not in DOWNLOAD_FILES:
            raise AppError("NOT_FOUND")
        job = expire_if_due(get_job_or_404(job_id))

        if job["status"] == "expired":
            raise AppError("JOB_EXPIRED", http_status=410)
        if job["status"] in ("queued", "processing"):
            raise AppError("JOB_NOT_READY")
        if job["status"] == "failed":
            raise AppError(
                "JOB_NOT_READY",
                "The MP3 files aren't available because processing didn't finish successfully. Start a new job to try again.",
                http_status=409,
            )

        path = job_outputs_dir(settings, job_id) / DOWNLOAD_FILES[kind]
        if not path.is_file():
            logger.error("Output file missing for completed job %s", job_id)
            expire_job(store, settings, job_id)
            raise AppError("JOB_EXPIRED", http_status=410)

        return FileResponse(
            path,
            media_type="audio/mpeg",
            filename=_download_filename(job["original_filename"], kind),
            content_disposition_type="attachment" if download else "inline",
            headers={
                "Cache-Control": "private, no-store, max-age=0",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.delete("/api/jobs/{job_id}", status_code=204, response_class=Response)
    def delete_job(job_id: str) -> Response:
        job = get_job_or_404(job_id)
        if job["status"] in ("queued", "processing"):
            # The worker may still be reading the source; expiry cleanup owns it.
            raise AppError("JOB_NOT_READY", "This job is still running and can't be removed yet.")
        remove_job_artifacts(settings, job_id)
        store.mark_expired(job_id)
        return Response(status_code=204)

    if settings.static_dir is not None:
        mount_frontend(app, settings.static_dir)

    return app
