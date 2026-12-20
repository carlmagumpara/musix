from __future__ import annotations

import itertools
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from app.config import Settings
from app.errors import AppError


def _require_binary(name: str) -> None:
    if shutil.which(name) is None:
        pytest.skip(f"{name} is not installed (run tests in the backend Docker images)")


@pytest.fixture(scope="session")
def ffmpeg_binaries() -> None:
    _require_binary("ffmpeg")
    _require_binary("ffprobe")


@pytest.fixture
def make_settings(tmp_path: Path) -> Callable[..., Settings]:
    counter = itertools.count()

    def _make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "data_dir": tmp_path / f"data-{next(counter)}",
            "max_file_size_mb": 2,
            "max_duration_seconds": 60,
            "min_duration_seconds": 0.5,
            "processing_timeout_seconds": 60,
            "retention_minutes": 60,
            "upload_ttl_minutes": 5,
            "sweeper_interval_seconds": 3600,
            "worker_poll_interval_seconds": 0.01,
            "min_free_disk_mb": 64,
            "mp3_bitrate_default": 192,
        }
        values.update(overrides)
        settings = Settings(**values)
        settings.ensure_dirs()
        return settings

    return _make


@pytest.fixture
def make_audio(tmp_path: Path, ffmpeg_binaries: None) -> Callable[..., Path]:
    outdir = tmp_path / "audio-fixtures"
    outdir.mkdir(exist_ok=True)

    def _make(
        name: str,
        *,
        duration: float = 2.0,
        kind: str = "wav",
        sample_rate: int = 44100,
        channels: int = 2,
        frequency: int = 440,
        volume: float = 1.0,
    ) -> Path:
        path = outdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        args: list[str] = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:sample_rate={sample_rate}:duration={duration}",
            "-ac",
            str(channels),
            "-af",
            f"volume={volume}",
        ]
        if kind == "wav":
            args += ["-c:a", "pcm_s16le", "-f", "wav", str(path)]
        elif kind == "mp3":
            args += ["-c:a", "libmp3lame", "-b:a", "192k", str(path)]
        elif kind == "m4a":
            args += ["-c:a", "aac", "-b:a", "128k", str(path)]
        else:
            raise ValueError(f"Unsupported fixture kind: {kind}")
        subprocess.run(args, check=True, capture_output=True, text=True)
        return path

    return _make


@pytest.fixture
def fake_separator() -> Callable[..., Callable[..., tuple[Path, Path]]]:
    """Build a stand-in separator that copies the prepared WAV into two stems."""

    def _make(
        *,
        behavior: str = "copy",
        delay: float = 0.0,
        progress: tuple[float, ...] = (0.25, 0.6, 0.9),
    ) -> Callable[..., tuple[Path, Path]]:
        def separator(prepared, out_dir, settings, deadline, on_progress):  # type: ignore[no-untyped-def]
            for value in progress:
                on_progress(value)
            if delay:
                time.sleep(delay)
            if behavior == "fail":
                raise AppError("SEPARATION_FAILED")
            if behavior == "oom":
                raise AppError("INSUFFICIENT_RESOURCES")
            if behavior == "crash":
                raise RuntimeError("simulated crash with internal detail")
            # Evaluating the deadline exercises the shared timeout budget.
            deadline.remaining()
            stem_dir = Path(out_dir) / "htdemucs" / "prepared"
            stem_dir.mkdir(parents=True, exist_ok=True)
            vocals = stem_dir / "vocals.wav"
            no_vocals = stem_dir / "no_vocals.wav"
            shutil.copyfile(prepared, vocals)
            shutil.copyfile(prepared, no_vocals)
            return vocals, no_vocals

        return separator

    return _make
