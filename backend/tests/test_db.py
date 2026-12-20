from __future__ import annotations

from pathlib import Path

from app.db import JobStore


def _store(tmp_path: Path) -> JobStore:
    return JobStore(tmp_path / "db" / "jobs.sqlite3")


def _create(store: JobStore, job_id: str, *, now: float = 100.0, max_active: int = 10, normalize: bool = False):
    return store.create_job_if_capacity(
        job_id=job_id,
        filename=f"{job_id}.mp3",
        extension="mp3",
        size=1234,
        duration_seconds=12.5,
        sample_rate=44100,
        channels=2,
        bitrate_kbps=192,
        normalize=normalize,
        max_active=max_active,
        now=now,
    )


def test_create_get_and_claim_are_fifo(tmp_path):
    store = _store(tmp_path)
    first = _create(store, "a" * 32, now=1.0)
    second = _create(store, "b" * 32, now=2.0)
    assert first["status"] == "queued"
    assert first["normalize"] == 0
    assert second is not None

    claimed = store.claim_next("worker-1", now=50.0)
    assert claimed is not None
    assert claimed["id"] == "a" * 32
    assert claimed["status"] == "processing"
    assert claimed["stage"] == "preparing"
    assert claimed["worker_id"] == "worker-1"
    assert claimed["started_at"] == 50.0

    assert store.claim_next("worker-2")["id"] == "b" * 32
    assert store.claim_next("worker-2") is None


def test_capacity_counts_queued_and_processing(tmp_path):
    store = _store(tmp_path)
    assert _create(store, "a" * 32, max_active=2) is not None
    assert _create(store, "b" * 32, max_active=2) is not None
    assert _create(store, "c" * 32, max_active=2) is None
    store.claim_next("worker")
    assert _create(store, "c" * 32, max_active=2) is None
    store.complete_job("a" * 32, finished_at=10.0, expires_at=20.0)
    assert _create(store, "c" * 32, max_active=2) is not None


def test_update_complete_and_fail(tmp_path):
    store = _store(tmp_path)
    _create(store, "a" * 32)
    _create(store, "b" * 32)
    store.update_job("a" * 32, stage="separating", progress=42.5)
    assert store.get_job("a" * 32)["progress"] == 42.5

    store.complete_job("a" * 32, finished_at=200.0, expires_at=3800.0)
    completed = store.get_job("a" * 32)
    assert completed["status"] == "completed"
    assert completed["stage"] == "done"
    assert completed["progress"] == 100.0
    assert completed["error_code"] is None

    store.fail_job("b" * 32, "SEPARATION_FAILED", "Safe message", True, finished_at=201.0, expires_at=3801.0)
    failed = store.get_job("b" * 32)
    assert failed["status"] == "failed"
    assert failed["error_retryable"] == 1
    assert failed["error_message"] == "Safe message"


def test_update_rejects_unknown_column(tmp_path):
    store = _store(tmp_path)
    _create(store, "a" * 32)
    try:
        store.update_job("a" * 32, source_path="/etc/passwd")
    except ValueError as exc:
        assert "source_path" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_expirable_and_mark_expired_removes_metadata(tmp_path):
    store = _store(tmp_path)
    _create(store, "a" * 32)
    _create(store, "b" * 32)
    store.complete_job("a" * 32, finished_at=10.0, expires_at=50.0)
    store.fail_job("b" * 32, "SEPARATION_FAILED", "Safe", True, finished_at=10.0, expires_at=100.0)

    assert [job["id"] for job in store.list_expirable(49.0)] == []
    assert [job["id"] for job in store.list_expirable(50.0)] == ["a" * 32]
    assert {job["id"] for job in store.list_expirable(100.0)} == {"a" * 32, "b" * 32}

    store.mark_expired("a" * 32)
    expired = store.get_job("a" * 32)
    assert expired["status"] == "expired"
    assert expired["error_code"] == "JOB_EXPIRED"
    assert expired["error_retryable"] == 1
    assert expired["original_filename"] == ""
    assert expired["duration_seconds"] == 0
    assert store.list_expirable(1000.0) == [store.get_job("b" * 32)]


def test_recover_interrupted_jobs(tmp_path):
    store = _store(tmp_path)
    _create(store, "a" * 32)
    store.claim_next("dead-worker", now=10.0)
    recovered = store.recover_interrupted_jobs(now=20.0, retention_seconds=600)
    assert [job["id"] for job in recovered] == ["a" * 32]
    job = store.get_job("a" * 32)
    assert job["status"] == "failed"
    assert job["error_code"] == "WORKER_INTERRUPTED"
    assert job["error_retryable"] == 1
    assert job["expires_at"] == 620.0
