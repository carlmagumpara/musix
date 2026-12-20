"""AI stem separation → MP3 encoding pipeline.

Demucs does the actual separation. FFmpeg only decodes, aligns, optionally
applies linear loudness gain, encodes MP3, and verifies the results.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .audio import AudioInfo, AudioProbeError, probe_audio
from .cleanup import job_outputs_dir, job_source_dir, job_work_dir
from .config import Settings
from .db import JobStore
from .errors import AppError

logger = logging.getLogger("musix.pipeline")

PREPARED_SAMPLE_RATE = 44100
VOICE_FILENAME = "voice_only.mp3"
MUSIC_FILENAME = "background_music_only.mp3"
STEM_FILENAMES = (VOICE_FILENAME, MUSIC_FILENAME)

# Sample rates that MPEG-1/2/2.5 Layer III can carry.
MP3_SAMPLE_RATES = frozenset({8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000})

_PERCENT_RE = re.compile(r"(\d{1,3})%")
_LOUDNESS_JSON_RE = re.compile(r"\{\s*\"input_i\".*?\}", re.DOTALL)
_OOM_RE = re.compile(
    r"out of memory|memoryerror|cannot allocate memory|bad_alloc|not enough memory|\bkilled\b",
    re.IGNORECASE,
)


@dataclass
class Deadline:
    """Monotonic deadline shared by every step of one job."""

    expires_at: float

    def remaining(self) -> float:
        remaining = self.expires_at - time.monotonic()
        if remaining <= 0.05:
            raise AppError("PROCESSING_TIMEOUT")
        return remaining


Separator = Callable[[Path, Path, Settings, Deadline, Callable[[float], None]], tuple[Path, Path]]


def target_sample_rate(source_rate: int) -> int:
    if source_rate in MP3_SAMPLE_RATES:
        return source_rate
    return 48000 if source_rate > 48000 else 44100


def _rmtree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def _log_tail(text: str, limit: int = 3000) -> str:
    return text[-limit:] if len(text) > limit else text


def ensure_disk_space(settings: Settings, duration_seconds: float, bitrate_kbps: int) -> None:
    """Check for roughly the space needed by the WAV, stems, and MP3s."""
    prepared = PREPARED_SAMPLE_RATE * 2 * 2 * duration_seconds  # s16 stereo WAV
    stems = 2 * PREPARED_SAMPLE_RATE * 2 * 4 * duration_seconds  # float32 stereo stems
    outputs = 2 * (bitrate_kbps * 1000 / 8) * duration_seconds
    estimate = int((prepared + stems + outputs) * 1.15) + 64 * 1024 * 1024
    required = max(estimate, settings.min_free_disk_mb * 1024 * 1024)
    try:
        free = shutil.disk_usage(settings.data_dir).free
    except OSError as exc:
        raise AppError("INSUFFICIENT_RESOURCES") from exc
    if free < required:
        logger.warning("Insufficient disk space: free=%d required=%d", free, required)
        raise AppError(
            "INSUFFICIENT_RESOURCES",
            "The server doesn't have enough free storage to process this file right now. "
            "Try a shorter file or try again later.",
        )


def _run_ffmpeg(
    settings: Settings,
    deadline: Deadline,
    args: list[str],
    *,
    error_code: str,
    error_message: str | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [settings.ffmpeg_bin, "-nostdin", "-hide_banner", *args]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=deadline.remaining(),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AppError("PROCESSING_TIMEOUT") from exc
    except OSError as exc:
        logger.exception("Could not start FFmpeg")
        raise AppError("INTERNAL_ERROR") from exc
    if completed.returncode != 0:
        logger.warning("FFmpeg step %s failed: %s", error_code, _log_tail(completed.stderr))
        raise AppError(error_code, error_message)
    return completed


def decode_input(source: Path, prepared: Path, settings: Settings, deadline: Deadline) -> None:
    """Decode the first audio stream into a 44.1 kHz stereo PCM WAV."""
    args = [
        "-v",
        "error",
        "-xerror",
        "-y",
        "-i",
        str(source),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-ac",
        "2",
        "-ar",
        str(PREPARED_SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        str(prepared),
    ]
    _run_ffmpeg(
        settings,
        deadline,
        args,
        error_code="CORRUPT_AUDIO",
        error_message="We couldn't decode this audio file. It may be damaged or incomplete.",
    )


def _kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - non-POSIX fallback
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _looks_like_oom(stderr: str, returncode: int | None) -> bool:
    if returncode in (-9, 137):
        return True
    return bool(_OOM_RE.search(stderr or ""))


def _find_stems(root: Path) -> tuple[Path, Path]:
    pairs = [
        (vocals, vocals.parent / "no_vocals.wav")
        for vocals in root.rglob("vocals.wav")
        if (vocals.parent / "no_vocals.wav").is_file()
    ]
    if len(pairs) != 1:
        raise AppError("SEPARATION_FAILED")
    return pairs[0]


def run_demucs(
    prepared: Path,
    output_dir: Path,
    settings: Settings,
    deadline: Deadline,
    on_progress: Callable[[float], None],
) -> tuple[Path, Path]:
    """Run Demucs two-stem separation in an isolated subprocess."""
    output_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "demucs",
        "-n",
        settings.demucs_model,
        "--two-stems",
        "vocals",
        "--float32",
        "-o",
        str(output_dir),
    ]
    if settings.demucs_device != "auto":
        command.extend(["-d", settings.demucs_device])
    command.append(str(prepared))

    env = os.environ.copy()
    env.setdefault("PYTHONUNBUFFERED", "1")

    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
    except OSError as exc:
        logger.exception("Could not start Demucs")
        raise AppError("SEPARATION_FAILED") from exc

    tail: deque[str] = deque(maxlen=40)
    last_percent = -1

    def process_segment(segment: str) -> None:
        nonlocal last_percent
        matches = _PERCENT_RE.findall(segment)
        if not matches:
            return
        try:
            percent = int(matches[-1])
        except ValueError:
            return
        percent = max(0, min(100, percent))
        if percent != last_percent:
            last_percent = percent
            try:
                on_progress(percent / 100.0)
            except Exception:  # progress UI updates must never kill separation
                logger.exception("Progress callback failed")

    def read_stderr() -> None:
        buffer = ""
        assert proc.stderr is not None
        fd = proc.stderr.fileno()
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            text = chunk.decode("utf-8", "replace")
            tail.append(text)
            buffer += text
            parts = re.split(r"[\r\n]", buffer)
            buffer = parts.pop()
            for part in parts:
                process_segment(part)
        if buffer:
            tail.append(buffer)
            process_segment(buffer)

    reader = threading.Thread(target=read_stderr, name="demucs-stderr", daemon=True)
    reader.start()

    timed_out = False
    try:
        proc.wait(timeout=deadline.remaining())
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_process_group(proc)
    finally:
        reader.join(timeout=5)

    stderr_text = "".join(tail)
    if timed_out:
        logger.warning("Demucs timed out; process group killed")
        raise AppError("PROCESSING_TIMEOUT")
    if proc.returncode != 0:
        if _looks_like_oom(stderr_text, proc.returncode):
            logger.error("Demucs ran out of memory (return code %s)", proc.returncode)
            raise AppError("INSUFFICIENT_RESOURCES")
        logger.error(
            "Demucs failed (return code %s): %s",
            proc.returncode,
            _log_tail(stderr_text, 4000),
        )
        raise AppError("SEPARATION_FAILED")

    on_progress(1.0)
    stems = _find_stems(output_dir)
    if any(not path.is_file() or path.stat().st_size == 0 for path in stems):
        raise AppError("SEPARATION_FAILED")
    return stems


def _base_filter(source_rate: int, target_rate: int, duration: float) -> str:
    duration_text = f"{duration:.6f}"
    parts: list[str] = []
    if target_rate != source_rate:
        parts.append(f"aresample={target_rate}")
    parts.extend(
        [
            f"atrim=end={duration_text}",
            "asetpts=N/SR/TB",
            f"apad=whole_dur={duration_text}",
        ]
    )
    return ",".join(parts)


def _measure_loudness(
    stem: Path,
    base_filter: str,
    settings: Settings,
    deadline: Deadline,
) -> dict[str, str]:
    completed = _run_ffmpeg(
        settings,
        deadline,
        [
            "-nostats",
            "-v",
            "info",
            "-i",
            str(stem),
            "-af",
            f"{base_filter},loudnorm=print_format=json",
            "-f",
            "null",
            "-",
        ],
        error_code="ENCODING_FAILED",
    )
    matches = _LOUDNESS_JSON_RE.findall(completed.stderr)
    if not matches:
        logger.error("Could not parse loudness measurement output")
        raise AppError("ENCODING_FAILED")
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError as exc:
        logger.error("Invalid loudness JSON: %s", exc)
        raise AppError("ENCODING_FAILED") from exc


def compute_normalization_gain(stats: dict[str, str], settings: Settings) -> float | None:
    """Return a linear gain in dB, or None for silence/skip.

    Only a single gain is applied: no compression, limiting, or EQ. The gain is
    capped so the measured true peak stays under the configured ceiling and so
    quiet stems are not amplified excessively.
    """
    try:
        integrated = float(stats.get("input_i", "-inf"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(integrated) or integrated <= settings.normalize_silence_threshold_lufs:
        return None

    gain = settings.normalize_target_lufs - integrated
    try:
        true_peak = float(stats.get("input_tp", "-inf"))
    except (TypeError, ValueError):
        true_peak = float("-inf")
    if math.isfinite(true_peak):
        gain = min(gain, settings.normalize_peak_db - true_peak)
    gain = min(gain, settings.normalize_max_gain_db)
    if abs(gain) < 0.05:
        return None
    return gain


def encode_stem(
    stem: Path,
    destination: Path,
    *,
    title: str,
    bitrate_kbps: int,
    target_rate: int,
    duration: float,
    normalize: bool,
    settings: Settings,
    deadline: Deadline,
) -> None:
    base_filter = _base_filter(PREPARED_SAMPLE_RATE, target_rate, duration)
    filter_chain = base_filter
    if normalize:
        stats = _measure_loudness(stem, base_filter, settings, deadline)
        gain = compute_normalization_gain(stats, settings)
        if gain is not None:
            logger.info("Applying linear normalization gain of %.2f dB", gain)
            filter_chain = f"{base_filter},volume={gain:.3f}dB"

    args = [
        "-v",
        "error",
        "-xerror",
        "-y",
        "-i",
        str(stem),
        "-af",
        filter_chain,
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-vn",
        "-ac",
        "2",
        "-ar",
        str(target_rate),
        "-c:a",
        "libmp3lame",
        "-b:a",
        f"{bitrate_kbps}k",
        "-id3v2_version",
        "3",
        "-metadata",
        f"title={title}",
        "-metadata",
        "artist=Musix",
        "-f",
        "mp3",
        str(destination),
    ]
    _run_ffmpeg(settings, deadline, args, error_code="ENCODING_FAILED")


def validate_mp3(
    path: Path,
    *,
    target_duration: float,
    target_rate: int,
    bitrate_kbps: int,
    settings: Settings,
    deadline: Deadline,
) -> AudioInfo:
    try:
        info = probe_audio(path, settings, timeout=min(20.0, deadline.remaining()))
    except AudioProbeError as exc:
        logger.error("Output probe failed: %s", exc.detail)
        raise AppError("OUTPUT_VALIDATION_FAILED") from exc

    tolerance = max(0.06, (1152.0 / target_rate) * 2 + 0.01)
    expected_bitrate = bitrate_kbps * 1000
    valid = (
        path.is_file()
        and path.stat().st_size > 0
        and "mp3" in info.format_names
        and info.codec_name == "mp3"
        and info.sample_rate == target_rate
        and info.channels == 2
        and abs(info.duration_seconds - target_duration) <= tolerance
        and info.bit_rate is not None
        and abs(info.bit_rate - expected_bitrate) <= max(8000, expected_bitrate * 0.10)
    )
    if not valid:
        logger.error(
            "Output validation mismatch: format=%s codec=%s rate=%s channels=%s duration=%.4f expected=%.4f bitrate=%s",
            sorted(info.format_names),
            info.codec_name,
            info.sample_rate,
            info.channels,
            info.duration_seconds,
            target_duration,
            info.bit_rate,
        )
        raise AppError("OUTPUT_VALIDATION_FAILED")

    # A full decode catches truncated or malformed MP3 data that ffprobe accepts.
    _run_ffmpeg(
        settings,
        deadline,
        ["-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
        error_code="OUTPUT_VALIDATION_FAILED",
    )
    return info


def _mark_failed(store: JobStore, job_id: str, error: AppError, settings: Settings) -> None:
    finished = time.time()
    try:
        store.fail_job(
            job_id,
            error.code,
            error.message,
            error.retryable,
            finished_at=finished,
            expires_at=finished + settings.retention_minutes * 60,
        )
    except Exception:
        logger.exception("Could not record failure for job %s", job_id)


def process_job(
    job: dict,
    settings: Settings,
    store: JobStore,
    *,
    separator: Separator = run_demucs,
) -> bool:
    """Process one claimed job. Returns True on success; never raises for job errors."""
    job_id = job["id"]
    started = time.monotonic()
    deadline = Deadline(started + settings.processing_timeout_seconds)
    work_dir = job_work_dir(settings, job_id)
    final_dir = job_outputs_dir(settings, job_id)
    source_dir = job_source_dir(settings, job_id)
    source = source_dir / f"source.{job['source_ext']}"

    success = False
    try:
        settings.ensure_dirs()
        ensure_disk_space(settings, job["duration_seconds"], job["bitrate_kbps"])
        work_dir.mkdir(parents=True, exist_ok=True)
        logger.info("job_start job=%s duration=%.2fs", job_id, job["duration_seconds"])

        store.update_job(job_id, stage="preparing", progress=8)
        prepared = work_dir / "prepared.wav"
        decode_input(source, prepared, settings, deadline)

        try:
            prepared_info = probe_audio(prepared, settings, timeout=min(20.0, deadline.remaining()))
        except AudioProbeError as exc:
            raise AppError("CORRUPT_AUDIO") from exc
        target_duration = prepared_info.duration_seconds

        store.update_job(job_id, stage="separating", progress=10)
        last_progress = {"value": 10.0}

        def on_progress(fraction: float) -> None:
            value = round(10.0 + 70.0 * max(0.0, min(1.0, fraction)), 1)
            if value >= 80.0 or value - last_progress["value"] >= 0.5:
                last_progress["value"] = value
                store.update_job(job_id, stage="separating", progress=value)

        voice_stem, music_stem = separator(prepared, work_dir / "demucs", settings, deadline, on_progress)
        for stem in (voice_stem, music_stem):
            if not stem.is_file() or stem.stat().st_size == 0:
                raise AppError("SEPARATION_FAILED")

        target_rate = target_sample_rate(int(job["sample_rate"]))
        bitrate = int(job["bitrate_kbps"])

        encode_dir = work_dir / "final"
        encode_dir.mkdir(parents=True, exist_ok=True)
        voice_mp3 = encode_dir / VOICE_FILENAME
        music_mp3 = encode_dir / MUSIC_FILENAME

        store.update_job(job_id, stage="encoding", progress=84)
        encode_stem(
            voice_stem,
            voice_mp3,
            title="Voice Only",
            bitrate_kbps=bitrate,
            target_rate=target_rate,
            duration=target_duration,
            normalize=bool(job["normalize"]),
            settings=settings,
            deadline=deadline,
        )
        store.update_job(job_id, stage="encoding", progress=92)
        encode_stem(
            music_stem,
            music_mp3,
            title="Background Music Only",
            bitrate_kbps=bitrate,
            target_rate=target_rate,
            duration=target_duration,
            normalize=bool(job["normalize"]),
            settings=settings,
            deadline=deadline,
        )

        store.update_job(job_id, stage="validating", progress=96)
        for path in (voice_mp3, music_mp3):
            validate_mp3(
                path,
                target_duration=target_duration,
                target_rate=target_rate,
                bitrate_kbps=bitrate,
                settings=settings,
                deadline=deadline,
            )

        produced = sorted(path.name for path in encode_dir.iterdir() if path.is_file())
        if produced != sorted(STEM_FILENAMES):
            raise AppError("OUTPUT_VALIDATION_FAILED")

        if final_dir.exists():
            _rmtree(final_dir)
        final_dir.mkdir(parents=True, exist_ok=True)
        os.replace(voice_mp3, final_dir / VOICE_FILENAME)
        os.replace(music_mp3, final_dir / MUSIC_FILENAME)

        published = sorted(path.name for path in final_dir.iterdir() if path.is_file())
        if published != sorted(STEM_FILENAMES):
            raise AppError("OUTPUT_VALIDATION_FAILED")

        finished = time.time()
        store.complete_job(
            job_id,
            finished_at=finished,
            expires_at=finished + settings.retention_minutes * 60,
        )
        success = True
        logger.info(
            "job_complete job=%s elapsed=%.1fs bitrate=%skbps sample_rate=%s",
            job_id,
            time.monotonic() - started,
            bitrate,
            target_rate,
        )
    except AppError as exc:
        logger.warning("job_failed job=%s code=%s detail=%s", job_id, exc.code, exc.message)
        _mark_failed(store, job_id, exc, settings)
    except Exception:
        logger.exception("job_crashed job=%s", job_id)
        _mark_failed(store, job_id, AppError("INTERNAL_ERROR"), settings)
    finally:
        _rmtree(work_dir)
        _rmtree(source_dir)
        if not success:
            _rmtree(final_dir)
    return success
