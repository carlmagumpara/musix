"""SQLite-backed job store shared by the API and worker containers."""

from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .errors import AppError

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    original_filename TEXT NOT NULL,
    source_ext TEXT NOT NULL,
    source_size INTEGER NOT NULL,
    duration_seconds REAL NOT NULL,
    sample_rate INTEGER NOT NULL,
    channels INTEGER NOT NULL,
    bitrate_kbps INTEGER NOT NULL,
    normalize INTEGER NOT NULL,
    status TEXT NOT NULL,
    stage TEXT NOT NULL,
    progress REAL,
    error_code TEXT,
    error_message TEXT,
    error_retryable INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    expires_at REAL,
    worker_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs (status, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_expires ON jobs (expires_at);
"""

_UPDATABLE_COLUMNS = {
    "status",
    "stage",
    "progress",
    "error_code",
    "error_message",
    "error_retryable",
    "started_at",
    "finished_at",
    "expires_at",
    "worker_id",
}

ACTIVE_STATUSES = ("queued", "processing")


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.executescript(SCHEMA)

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def create_job_if_capacity(
        self,
        *,
        job_id: str,
        filename: str,
        extension: str,
        size: int,
        duration_seconds: float,
        sample_rate: int,
        channels: int,
        bitrate_kbps: int,
        normalize: bool,
        max_active: int,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Insert a queued job only if the active-job limit allows it."""
        created_at = time.time() if now is None else now
        with self._connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                active = conn.execute(
                    "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'processing')"
                ).fetchone()["n"]
                if active >= max_active:
                    conn.execute("ROLLBACK")
                    return None
                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, original_filename, source_ext, source_size, duration_seconds,
                        sample_rate, channels, bitrate_kbps, normalize, status, stage,
                        progress, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 'queued', 0, ?)
                    """,
                    (
                        job_id,
                        filename,
                        extension,
                        size,
                        duration_seconds,
                        sample_rate,
                        channels,
                        bitrate_kbps,
                        1 if normalize else 0,
                        created_at,
                    ),
                )
                conn.execute("COMMIT")
            except sqlite3.Error:
                conn.execute("ROLLBACK")
                raise
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connection() as conn:
            return self._row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())

    def list_jobs(self, statuses: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        with self._connection() as conn:
            if statuses:
                placeholders = ",".join("?" for _ in statuses)
                rows = conn.execute(
                    f"SELECT * FROM jobs WHERE status IN ({placeholders}) ORDER BY created_at", statuses
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM jobs ORDER BY created_at").fetchall()
            return [dict(row) for row in rows]

    def count_active(self) -> int:
        with self._connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'processing')"
            ).fetchone()
            return int(row["n"])

    def claim_next(self, worker_id: str, now: float | None = None) -> dict[str, Any] | None:
        started_at = time.time() if now is None else now
        with self._connection() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT id FROM jobs WHERE status = 'queued' ORDER BY created_at, id LIMIT 1"
                ).fetchone()
                if row is None:
                    conn.execute("COMMIT")
                    return None
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'processing', stage = 'preparing', progress = 5,
                        worker_id = ?, started_at = ?
                    WHERE id = ? AND status = 'queued'
                    """,
                    (worker_id, started_at, row["id"]),
                )
                conn.execute("COMMIT")
                job_id = row["id"]
            except sqlite3.Error:
                conn.execute("ROLLBACK")
                raise
        return self.get_job(job_id)

    def update_job(self, job_id: str, **fields: Any) -> None:
        unknown = set(fields) - _UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"Unsupported job columns: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = [int(value) if isinstance(value, bool) else value for value in fields.values()]
        values.append(job_id)
        with self._connection() as conn:
            conn.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", values)

    def fail_job(
        self,
        job_id: str,
        code: str,
        message: str,
        retryable: bool,
        *,
        finished_at: float,
        expires_at: float,
    ) -> None:
        self.update_job(
            job_id,
            status="failed",
            stage="failed",
            progress=None,
            error_code=code,
            error_message=message,
            error_retryable=1 if retryable else 0,
            finished_at=finished_at,
            expires_at=expires_at,
        )

    def complete_job(self, job_id: str, *, finished_at: float, expires_at: float) -> None:
        self.update_job(
            job_id,
            status="completed",
            stage="done",
            progress=100.0,
            error_code=None,
            error_message=None,
            error_retryable=0,
            finished_at=finished_at,
            expires_at=expires_at,
        )

    def recover_interrupted_jobs(self, *, now: float, retention_seconds: int) -> list[dict[str, Any]]:
        """Fail jobs left in 'processing' by a crashed worker (single-worker design)."""
        error = AppError("WORKER_INTERRUPTED").error_dict()
        interrupted = self.list_jobs(("processing",))
        for job in interrupted:
            self.fail_job(
                job["id"],
                error["code"],
                error["message"],
                error["retryable"],
                finished_at=now,
                expires_at=now + retention_seconds,
            )
        return interrupted

    def list_expirable(self, now: float) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE status IN ('completed', 'failed')
                  AND expires_at IS NOT NULL AND expires_at <= ?
                ORDER BY expires_at
                """,
                (now,),
            ).fetchall()
            return [dict(row) for row in rows]

    def mark_expired(self, job_id: str) -> None:
        """Remove file metadata and personal data while keeping a tombstone row."""
        error = AppError("JOB_EXPIRED").error_dict()
        with self._connection() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = 'expired', stage = 'expired', progress = NULL,
                    original_filename = '', source_ext = '', source_size = 0,
                    duration_seconds = 0, sample_rate = 0, channels = 0,
                    error_code = ?, error_message = ?, error_retryable = ?,
                    worker_id = NULL
                WHERE id = ? AND status != 'expired'
                """,
                (error["code"], error["message"], 1 if error["retryable"] else 0, job_id),
            )
