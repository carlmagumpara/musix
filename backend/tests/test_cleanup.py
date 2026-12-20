from __future__ import annotations

import os
from pathlib import Path

from app.cleanup import (
    cleanup_for_worker_startup,
    cleanup_stale_tmp,
    expire_job,
    is_valid_job_id,
    job_outputs_dir,
    job_source_dir,
    job_work_dir,
    sweep_expired,
)
from app.db import JobStore


def _job(store: JobStore, job_id: str, *, now: float = 100.0):
    return store.create_job_if_capacity(
        job_id=job_id,
        filename="song.mp3",
        extension="mp3",
        size=2048,
        duration_seconds=5.0,
        sample_rate=44100,
        channels=2,
        bitrate_kbps=192,
        normalize=False,
        max_active=10,
        now=now,
    )


def _write(path: Path, data: bytes = b"data") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_job_id_validation():
    assert is_valid_job_id("a" * 32)
    assert not is_valid_job_id("../../etc/passwd")
    assert not is_valid_job_id("A" * 32)
    assert not is_valid_job_id("a" * 31)


def test_expire_job_removes_all_artifacts(tmp_path, make_settings):
    settings = make_settings()
    store = JobStore(settings.db_path)
    job_id = "a" * 32
    _job(store, job_id)
    _write(job_source_dir(settings, job_id) / "source.mp3")
    _write(job_work_dir(settings, job_id) / "prepared.wav")
    _write(job_outputs_dir(settings, job_id) / "voice_only.mp3")
    _write(job_outputs_dir(settings, job_id) / "background_music_only.mp3")
    store.complete_job(job_id, finished_at=10.0, expires_at=20.0)

    expire_job(store, settings, job_id)

    assert not job_source_dir(settings, job_id).exists()
    assert not job_work_dir(settings, job_id).exists()
    assert not job_outputs_dir(settings, job_id).exists()
    assert store.get_job(job_id)["status"] == "expired"


def test_sweep_expired_respects_expiry_time(tmp_path, make_settings):
    settings = make_settings()
    store = JobStore(settings.db_path)
    due, later = "a" * 32, "b" * 32
    _job(store, due)
    _job(store, later)
    for job_id in (due, later):
        _write(job_outputs_dir(settings, job_id) / "voice_only.mp3")
    store.complete_job(due, finished_at=10.0, expires_at=50.0)
    store.complete_job(later, finished_at=10.0, expires_at=90.0)

    assert sweep_expired(store, settings, now=49.9) == 0
    assert sweep_expired(store, settings, now=50.0) == 1
    assert store.get_job(due)["status"] == "expired"
    assert job_outputs_dir(settings, due).exists() is False
    assert job_outputs_dir(settings, later).exists() is True
    assert store.get_job(later)["status"] == "completed"


def test_worker_startup_cleans_orphans_but_preserves_live_work(tmp_path, make_settings):
    settings = make_settings(upload_ttl_minutes=5)
    store = JobStore(settings.db_path)
    now = 10_000.0

    queued, interrupted, completed = "a" * 32, "b" * 32, "c" * 32
    _job(store, queued, now=1.0)
    _job(store, interrupted, now=2.0)
    _job(store, completed, now=3.0)
    store.claim_next("worker", now=4.0)
    store.update_job(interrupted, status="processing", worker_id="old-worker")
    store.claim_next("worker", now=5.0)  # claims the remaining queued job
    store.update_job(queued, status="queued", worker_id=None, started_at=None, stage="queued", progress=0)
    store.complete_job(completed, finished_at=6.0, expires_at=now + 600)

    _write(job_source_dir(settings, queued) / "source.mp3")
    _write(job_source_dir(settings, interrupted) / "source.mp3")
    _write(job_work_dir(settings, interrupted) / "prepared.wav")
    _write(job_outputs_dir(settings, interrupted) / "voice_only.mp3")
    _write(job_outputs_dir(settings, completed) / "voice_only.mp3")
    _write(job_source_dir(settings, completed) / "source.mp3")  # leftover after completion
    _write(job_work_dir(settings, "d" * 32) / "orphan.wav")

    stale_orphan = job_source_dir(settings, "e" * 32)
    _write(stale_orphan / "upload.part")
    old = now - 3600
    os.utime(stale_orphan / "upload.part", (old, old))
    os.utime(stale_orphan, (old, old))

    recent_orphan = job_source_dir(settings, "f" * 32)
    _write(recent_orphan / "upload.part")

    stale_tmp = settings.tmp_dir / "old.part"
    fresh_tmp = settings.tmp_dir / "new.part"
    _write(stale_tmp)
    _write(fresh_tmp)
    os.utime(stale_tmp, (old, old))

    cleanup_for_worker_startup(store, settings, now=now)

    interrupted_job = store.get_job(interrupted)
    assert interrupted_job["status"] == "failed"
    assert interrupted_job["error_code"] == "WORKER_INTERRUPTED"
    assert not job_source_dir(settings, interrupted).exists()
    assert not job_work_dir(settings, interrupted).exists()
    assert not job_outputs_dir(settings, interrupted).exists()

    assert store.get_job(queued)["status"] == "queued"
    assert job_source_dir(settings, queued).exists()
    assert not job_work_dir(settings, "d" * 32).exists()

    assert job_outputs_dir(settings, completed).exists()
    assert not job_source_dir(settings, completed).exists()
    assert not stale_orphan.exists()
    assert recent_orphan.exists()
    assert not stale_tmp.exists()
    assert fresh_tmp.exists()


def test_cleanup_stale_tmp_only_removes_old_entries(tmp_path, make_settings):
    settings = make_settings()
    old = settings.tmp_dir / "old-dir"
    fresh = settings.tmp_dir / "fresh.part"
    _write(old / "x", b"x")
    _write(fresh)
    os.utime(old, (10.0, 10.0))
    assert cleanup_stale_tmp(settings, now=5000.0, max_age_seconds=3600) >= 1
    assert not old.exists()
    assert fresh.exists()
