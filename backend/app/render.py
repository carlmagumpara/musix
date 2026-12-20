"""Render.com entry point: API + worker in one container.

Render persistent disks attach to a single service and cannot be shared between
a web service and a background worker. Musix keeps its SQLite queue and audio
files on one data directory, so this process runs the lightweight API and the
single Demucs worker side by side inside the same service/disk.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Sequence

from .config import get_settings
from .db import JobStore

logger = logging.getLogger("musix.render")

# Render's shutdown window is short for disk-backed services. Give the current
# worker step a brief chance to exit cleanly, then let startup recovery clean up.
SHUTDOWN_GRACE_SECONDS = 25.0


def _commands(port: str) -> tuple[list[str], list[str]]:
    api = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        port,
        "--proxy-headers",
        "--forwarded-allow-ips",
        "*",
    ]
    worker = [sys.executable, "-m", "app.worker"]
    return api, worker


def _stop(processes: Sequence[subprocess.Popen[bytes]]) -> None:
    for process in processes:
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass

    deadline = time.monotonic() + SHUTDOWN_GRACE_SECONDS
    for process in processes:
        if process.poll() is None:
            try:
                process.wait(timeout=max(0.0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass

    for process in processes:
        if process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def main() -> None:
    logging.basicConfig(
        level=os.getenv("MUSIX_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    port = os.getenv("PORT", "10000").strip() or "10000"
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        raise SystemExit(f"Invalid PORT environment variable: {port!r}")

    settings = get_settings()
    settings.ensure_dirs()
    # Create the SQLite schema before the API and worker start concurrently.
    JobStore(settings.db_path)

    api_command, worker_command = _commands(port)
    logger.info(
        "Starting Musix API on 0.0.0.0:%s and worker sharing %s",
        port,
        settings.data_dir,
    )

    stop_requested = threading.Event()

    def request_stop(signum: int, _frame: object) -> None:
        logger.info("Received signal %s; stopping API and worker", signum)
        stop_requested.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    api = subprocess.Popen(api_command)
    worker = subprocess.Popen(worker_command)
    processes = [api, worker]
    exit_code = 0

    try:
        while not stop_requested.is_set():
            for name, process in (("api", api), ("worker", worker)):
                code = process.poll()
                if code is not None:
                    logger.error("%s process exited unexpectedly with code %s", name, code)
                    exit_code = code if code != 0 else 1
                    stop_requested.set()
                    break
            else:
                stop_requested.wait(0.5)
    finally:
        _stop(processes)

    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
