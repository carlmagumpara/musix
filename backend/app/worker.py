"""Background worker entry point: claim jobs from SQLite and process them."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time

from .cleanup import cleanup_for_worker_startup, cleanup_stale_tmp, sweep_expired
from .config import Settings, get_settings
from .db import JobStore
from .pipeline import Separator, process_job, run_demucs

logger = logging.getLogger("musix.worker")


def _worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def run_worker(
    settings: Settings | None = None,
    *,
    stop_event: threading.Event | None = None,
    run_once: bool = False,
    separator: Separator = run_demucs,
) -> None:
    settings = settings or get_settings()
    stop = stop_event or threading.Event()
    settings.ensure_dirs()
    store = JobStore(settings.db_path)
    worker_id = _worker_id()

    try:
        cleanup_for_worker_startup(store, settings)
    except Exception:
        logger.exception("Worker startup cleanup failed")
    logger.info("Worker %s ready", worker_id)

    last_sweep = 0.0
    while not stop.is_set():
        now = time.time()
        if now - last_sweep >= settings.sweeper_interval_seconds:
            try:
                sweep_expired(store, settings, now)
                cleanup_stale_tmp(settings, now=now, max_age_seconds=settings.upload_ttl_minutes * 60)
            except Exception:
                logger.exception("Retention sweep failed")
            last_sweep = now

        try:
            job = store.claim_next(worker_id)
        except Exception:
            logger.exception("Could not claim a job")
            job = None

        if job is not None:
            process_job(job, settings, store, separator=separator)
            last_sweep = 0.0  # sweep again promptly after work completes
            continue

        if run_once:
            break
        stop.wait(settings.worker_poll_interval_seconds)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("MUSIX_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = get_settings()
    stop = threading.Event()

    def request_stop(signum: int, _frame: object) -> None:
        logger.info("Received signal %s; stopping after the current step", signum)
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    run_worker(settings, stop_event=stop)


if __name__ == "__main__":
    main()
