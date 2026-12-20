"""Thin, safe wrappers around ffprobe/ffmpeg used by the API and worker."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import Settings


class AudioProbeError(Exception):
    """Raised when ffprobe cannot describe a usable audio stream."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason  # "probe_failed" | "no_audio" | "no_duration"
        self.detail = detail
        super().__init__(detail or reason)


@dataclass(frozen=True)
class AudioInfo:
    duration_seconds: float
    sample_rate: int
    channels: int
    codec_name: str
    format_names: frozenset[str]
    bit_rate: int | None


def _parse_float(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _parse_int(value: object) -> int | None:
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def probe_audio(path: Path, settings: Settings, timeout: float = 20.0) -> AudioInfo:
    """Run ffprobe and return information about the first audio stream.

    The caller decides whether the container format, duration, or sample rate
    is acceptable. Errors never include paths.
    """
    cmd = [
        settings.ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AudioProbeError("probe_failed", "ffprobe timed out") from exc
    except OSError as exc:
        raise AudioProbeError("probe_failed", "ffprobe could not be started") from exc

    if completed.returncode != 0:
        raise AudioProbeError("probe_failed", completed.stderr.strip()[-1000:])

    try:
        data = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise AudioProbeError("probe_failed", "ffprobe returned invalid JSON") from exc

    streams = data.get("streams") or []
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if not audio_streams:
        raise AudioProbeError("no_audio", "no audio stream found")
    stream = audio_streams[0]
    fmt = data.get("format") or {}

    duration = _parse_float(fmt.get("duration"))
    if duration is None:
        duration = _parse_float(stream.get("duration"))
    if duration is None:
        time_base = _parse_float(stream.get("time_base")) if stream.get("time_base") else None
        # time_base is a rational string such as "1/44100"; parse it separately.
        raw_time_base = stream.get("time_base")
        if isinstance(raw_time_base, str) and "/" in raw_time_base:
            num, _, den = raw_time_base.partition("/")
            try:
                time_base = float(num) / float(den)
            except (ValueError, ZeroDivisionError):
                time_base = None
        duration_ts = _parse_float(stream.get("duration_ts"))
        if time_base and duration_ts is not None:
            duration = duration_ts * time_base

    if duration is None or duration <= 0:
        raise AudioProbeError("no_duration", "could not determine audio duration")

    sample_rate = _parse_int(stream.get("sample_rate"))
    channels = _parse_int(stream.get("channels"))
    if not sample_rate or sample_rate <= 0 or not channels or channels <= 0:
        raise AudioProbeError("probe_failed", "invalid audio stream metadata")

    format_names = frozenset(
        token.strip().lower() for token in str(fmt.get("format_name") or "").split(",") if token.strip()
    )
    bit_rate = _parse_int(fmt.get("bit_rate")) or _parse_int(stream.get("bit_rate"))

    return AudioInfo(
        duration_seconds=float(duration),
        sample_rate=int(sample_rate),
        channels=int(channels),
        codec_name=str(stream.get("codec_name") or ""),
        format_names=format_names,
        bit_rate=bit_rate,
    )


def format_container_matches(extension: str, info: AudioInfo) -> bool:
    """Check that the probed container really matches the allowed extension."""
    names = info.format_names
    if extension == "mp3":
        return "mp3" in names
    if extension == "wav":
        return bool(names & {"wav", "wave", "w64", "rf64"})
    if extension == "m4a":
        return bool(names & {"mp4", "m4a", "mov"})
    return False
