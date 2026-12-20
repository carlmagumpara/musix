"""Upload filename normalisation and pre-queue audio validation."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .audio import AudioInfo, AudioProbeError, format_container_matches, probe_audio
from .config import Settings
from .errors import AppError

ALLOWED_EXTENSIONS: dict[str, str] = {".mp3": "mp3", ".wav": "wav", ".m4a": "m4a"}
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def normalize_filename(raw: str | None, fallback_ext: str = "") -> str:
    """Return a display-only, path-free filename of bounded length."""
    if not raw:
        return f"audio{fallback_ext}"
    candidate = raw.replace("\\", "/").split("/")[-1]
    candidate = _CONTROL_CHARS.sub("", candidate).strip().strip(".")
    if not candidate:
        return f"audio{fallback_ext}"
    if len(candidate) > 180:
        stem, dot, ext = candidate.rpartition(".")
        if dot and len(ext) <= 10:
            candidate = f"{stem[: 180 - len(ext) - 1]}.{ext}"
        else:
            candidate = candidate[:180]
    return candidate


def extension_for(filename: str) -> str | None:
    suffix = Path(filename).suffix.lower()
    return ALLOWED_EXTENSIONS.get(suffix)


def format_duration_words(seconds: float) -> str:
    if seconds >= 60 and abs(seconds / 60 - round(seconds / 60)) < 1e-6:
        minutes = int(round(seconds / 60))
        return f"{minutes}-minute"
    if seconds >= 1:
        value = int(seconds) if float(seconds).is_integer() else seconds
        return f"{value}-second"
    return f"{seconds:g}-second"


def file_too_large_error(settings: Settings) -> AppError:
    return AppError(
        "FILE_TOO_LARGE",
        f"That file is larger than the {settings.max_file_size_mb} MB limit. "
        "Try a shorter recording or a smaller file.",
    )


def unsupported_format_error(filename: str) -> AppError:
    return AppError(
        "UNSUPPORTED_FORMAT",
        f"“{filename}” isn’t an MP3, WAV, or M4A audio file. Choose one of those formats.",
    )


def _smoke_decode(path: Path, settings: Settings) -> None:
    """Decode the first two seconds to catch obviously broken files early."""
    cmd = [
        settings.ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-t",
        "2",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        # A timeout here is unusual for two seconds of audio; let the worker
        # decide rather than rejecting a valid file on a slow host.
        return
    if completed.returncode != 0:
        raise AppError("CORRUPT_AUDIO")


def validate_uploaded_audio(path: Path, filename: str, settings: Settings) -> AudioInfo:
    """Validate a fully written temporary upload. Raises AppError on failure."""
    ext = extension_for(filename)
    if ext is None:
        raise unsupported_format_error(filename)

    try:
        info = probe_audio(path, settings, timeout=20.0)
    except AudioProbeError as exc:
        if exc.reason == "no_audio":
            raise AppError(
                "UNSUPPORTED_FORMAT",
                f"“{filename}” doesn’t contain an audio track. Choose an MP3, WAV, or M4A audio file.",
            ) from exc
        raise AppError("CORRUPT_AUDIO") from exc

    if not format_container_matches(ext, info):
        raise unsupported_format_error(filename)

    if info.duration_seconds < settings.min_duration_seconds:
        raise AppError(
            "DURATION_TOO_SHORT",
            f"That recording is shorter than the {format_duration_words(settings.min_duration_seconds)} minimum.",
        )
    if info.duration_seconds > settings.max_duration_seconds:
        raise AppError(
            "DURATION_TOO_LONG",
            f"That recording is longer than the {format_duration_words(settings.max_duration_seconds)} limit. "
            "Trim it and try again.",
        )

    _smoke_decode(path, settings)
    return info
