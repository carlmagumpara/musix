"""Temporary-file retention and job cleanup helpers."""

from __future__ import annotations

import logging
import re
import shutil
import time
from pathlib import Path

from .config import Settings
from .db import JobStore

logger = logging.getLogger("musix.cleanup")

_JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
STALE_UPLOAD_MIN_AGE_SECONDS = 300


def is_valid_job_id(value: str) -> bool:
    return bool(_JOB_ID_RE.fullmatch(value))


def job_source_dir(settings: Settings, job_id: str) -> Path:
    if not is_valid_job_id(job_id):
        raise ValueError("invalid job id")
    return settings.uploads_dir / job_id


def job_work_dir(settings: Settings, job_id: str) -> Path:
    if not is_valid_job_id(job_id):
        raise ValueError("invalid job id")
    return settings.work_dir / job_id


def job_outputs_dir(settings: Settings, job_id: str) -> Path:
    if not is_valid_job_id(job_id):
        raise ValueError("invalid job id")
    return settings.outputs_dir / job_id


def _rmtree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def remove_job_artifacts(settings: Settings, job_id: str, *, keep_outputs: bool = False) -> None:
    if not is_valid_job_id(job_id):
        return
    _rmtree(job_source_dir(settings, job_id))
    _rmtree(job_work_dir(settings, job_id))
    if not keep_outputs:
        _rmtree(job_outputs_dir(settings, job_id))


def expire_job(store: JobStore, settings: Settings, job_id: str) -> None:
    remove_job_artifacts(settings, job_id)
    store.mark_expired(job_id)


def sweep_expired(store: JobStore, settings: Settings, now: float | None = None) -> int:
    current = time.time() if now is None else now
    expired = store.list_expirable(current)
    for job in expired:
        expire_job(store, settings, job["id"])
    if expired:
        logger.info("Expired %d job(s)", len(expired))
    return len(expired)


def cleanup_stale_tmp(settings: Settings, *, now: float | None = None, max_age_seconds: int = 3600) -> int:
    current = time.time() if now is None else now
    removed = 0
    if not settings.tmp_dir.exists():
        return 0
    for entry in settings.tmp_dir.iterdir():
        try:
            age = current - entry.stat().st_mtime
        except OSError:
            continue
        if age < max_age_seconds:
            continue
        if entry.is_dir():
            _rmtree(entry)
        else:
            entry.unlink(missing_ok=True)
        removed += 1
    return removed


def _safe_age(entry: Path, now: float) -> float:
    try:
        return now - entry.stat().st_mtime
    except OSError:
        return 0.0


def cleanup_for_worker_startup(store: JobStore, settings: Settings, now: float | None = None) -> None:
    """Recover interrupted jobs, then remove orphaned files from a previous run."""
    current = time.time() if now is None else now
    store.recover_interrupted_jobs(now=current, retention_seconds=settings.retention_minutes * 60)

    # This worker is single-instance, so no work directory is live at startup.
    if settings.work_dir.exists():
        for entry in settings.work_dir.iterdir():
            if entry.is_dir():
                _rmtree(entry)
            else:
                entry.unlink(missing_ok=True)

    upload_ttl = settings.upload_ttl_minutes * 60
    if settings.uploads_dir.exists():
        for entry in settings.uploads_dir.iterdir():
            if not entry.is_dir():
                entry.unlink(missing_ok=True)
                continue
            job = store.get_job(entry.name) if is_valid_job_id(entry.name) else None
            if job is not None and job["status"] in ("queued", "processing"):
                continue
            # An upload without a job row may still be in flight in the API;
            # only remove it once it is clearly stale.
            if job is not None or _safe_age(entry, current) > max(upload_ttl, STALE_UPLOAD_MIN_AGE_SECONDS):
                _rmtree(entry)

    if settings.outputs_dir.exists():
        for entry in settings.outputs_dir.iterdir():
            if not entry.is_dir():
                entry.unlink(missing_ok=True)
                continue
            job = store.get_job(entry.name) if is_valid_job_id(entry.name) else None
            if job is None or job["status"] != "completed":
                _rmtree(entry)

    cleanup_stale_tmp(settings, now=current, max_age_seconds=max(upload_ttl, STALE_UPLOAD_MIN_AGE_SECONDS))
