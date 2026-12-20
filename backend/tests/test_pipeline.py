from __future__ import annotations

import math
import re
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.audio import probe_audio
from app.cleanup import job_outputs_dir, job_source_dir, job_work_dir
from app.config import Settings
from app.db import JobStore
from app.pipeline import (
    MUSIC_FILENAME,
    VOICE_FILENAME,
    _looks_like_oom,
    compute_normalization_gain,
    process_job,
    target_sample_rate,
)


def _submit(
    settings: Settings,
    store: JobStore,
    source: Path,
    *,
    bitrate: int = 192,
    normalize: bool = False,
    duration: float = 2.0,
    sample_rate: int = 44100,
    channels: int = 2,
):
    job_id = uuid4().hex
    ext = source.suffix.lower().lstrip(".")
    destination = job_source_dir(settings, job_id) / f"source.{ext}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    store.create_job_if_capacity(
        job_id=job_id,
        filename=source.name,
        extension=ext,
        size=source.stat().st_size,
        duration_seconds=duration,
        sample_rate=sample_rate,
        channels=channels,
        bitrate_kbps=bitrate,
        normalize=normalize,
        max_active=10,
    )
    claimed = store.claim_next("test-worker")
    assert claimed is not None and claimed["id"] == job_id
    return job_id, claimed


def _stem_paths(settings: Settings, job_id: str) -> tuple[Path, Path]:
    directory = job_outputs_dir(settings, job_id)
    return directory / VOICE_FILENAME, directory / MUSIC_FILENAME


def _volumedetect(path: Path) -> tuple[float, float]:
    completed = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    mean_match = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", completed.stderr)
    max_match = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", completed.stderr)
    assert mean_match and max_match
    return float(mean_match.group(1)), float(max_match.group(1))


@pytest.mark.parametrize(
    ("source_rate", "expected"),
    [(44100, 44100), (48000, 48000), (22050, 22050), (96000, 48000), (40000, 44100), (88200, 48000)],
)
def test_target_sample_rate(source_rate, expected):
    assert target_sample_rate(source_rate) == expected


def test_successful_job_writes_exactly_two_valid_mp3s(make_settings, make_audio, fake_separator):
    settings = make_settings()
    store = JobStore(settings.db_path)
    source = make_audio("tone.mp3", kind="mp3", duration=2.0)
    job_id, job = _submit(settings, store, source)

    assert process_job(job, settings, store, separator=fake_separator()) is True

    completed = store.get_job(job_id)
    assert completed["status"] == "completed"
    assert completed["stage"] == "done"
    assert completed["progress"] == 100.0
    assert completed["error_code"] is None
    assert completed["expires_at"] == pytest.approx(completed["finished_at"] + 3600, abs=0.1)

    voice, music = _stem_paths(settings, job_id)
    directory = job_outputs_dir(settings, job_id)
    assert sorted(entry.name for entry in directory.iterdir()) == sorted([VOICE_FILENAME, MUSIC_FILENAME])
    assert voice.is_file() and music.is_file()
    assert not job_source_dir(settings, job_id).exists()
    assert not job_work_dir(settings, job_id).exists()

    for path in (voice, music):
        info = probe_audio(path, settings)
        assert "mp3" in info.format_names
        assert info.codec_name == "mp3"
        assert info.sample_rate == 44100
        assert info.channels == 2
        assert abs(info.duration_seconds - 2.0) <= 0.08
        assert info.bit_rate is not None and abs(info.bit_rate - 192_000) <= 192_000 * 0.1
        assert path.stat().st_size > 5_000
        # Full decode of each exported file succeeds.
        subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
            check=True,
            capture_output=True,
        )

    voice_info = probe_audio(voice, settings)
    music_info = probe_audio(music, settings)
    assert abs(voice_info.duration_seconds - music_info.duration_seconds) <= 0.03


def test_restores_original_48k_rate_and_uses_requested_bitrate(make_settings, make_audio, fake_separator):
    settings = make_settings()
    store = JobStore(settings.db_path)
    source = make_audio("wide.wav", kind="wav", duration=2.0, sample_rate=48000)
    job_id, job = _submit(settings, store, source, bitrate=256, sample_rate=48000)

    assert process_job(job, settings, store, separator=fake_separator()) is True

    voice, music = _stem_paths(settings, job_id)
    for path in (voice, music):
        info = probe_audio(path, settings)
        assert info.sample_rate == 48000
        assert abs(info.duration_seconds - 2.0) <= 0.08
        assert info.bit_rate is not None and abs(info.bit_rate - 256_000) <= 256_000 * 0.1


def test_optional_normalization_raises_level_without_clipping(make_settings, make_audio, fake_separator):
    settings = make_settings()
    store = JobStore(settings.db_path)
    source = make_audio("quiet.wav", kind="wav", duration=2.5, volume=0.05)
    input_mean, _ = _volumedetect(source)
    job_id, job = _submit(settings, store, source, normalize=True, duration=2.5)

    assert process_job(job, settings, store, separator=fake_separator()) is True

    voice, music = _stem_paths(settings, job_id)
    for path in (voice, music):
        mean, peak = _volumedetect(path)
        assert mean > input_mean + 3.5
        assert peak <= 0.0
        assert math.isfinite(mean)


def test_compute_normalization_gain_is_linear_peak_safe_and_capped():
    settings = Settings(_env_file=None)

    # Needs +14 dB for -16 LUFS, but the +12 dB cap applies.
    assert compute_normalization_gain({"input_i": "-30", "input_tp": "-20"}, settings) == pytest.approx(12.0)
    # Peak prevents more than +1 dB.
    assert compute_normalization_gain({"input_i": "-30", "input_tp": "-2"}, settings) == pytest.approx(1.0)
    # Loud input is attenuated rather than boosted.
    assert compute_normalization_gain({"input_i": "-10", "input_tp": "-3"}, settings) == pytest.approx(-6.0)
    # Silence and near-silence stems are never amplified.
    assert compute_normalization_gain({"input_i": "-inf", "input_tp": "-inf"}, settings) is None
    assert compute_normalization_gain({"input_i": "-70", "input_tp": "-60"}, settings) is None
    assert compute_normalization_gain({"input_i": "-16", "input_tp": "-10"}, settings) is None


@pytest.mark.parametrize(
    ("behavior", "expected_code"),
    [
        ("fail", "SEPARATION_FAILED"),
        ("oom", "INSUFFICIENT_RESOURCES"),
        ("crash", "INTERNAL_ERROR"),
    ],
)
def test_separator_failures_are_safe_and_clean_up(make_settings, make_audio, fake_separator, behavior, expected_code):
    settings = make_settings()
    store = JobStore(settings.db_path)
    source = make_audio("tone.wav", duration=2.0)
    job_id, job = _submit(settings, store, source)

    assert process_job(job, settings, store, separator=fake_separator(behavior=behavior)) is False

    failed = store.get_job(job_id)
    assert failed["status"] == "failed"
    assert failed["error_code"] == expected_code
    assert failed["error_message"]
    assert "simulated crash" not in failed["error_message"]
    assert str(settings.data_dir) not in failed["error_message"]
    assert not job_source_dir(settings, job_id).exists()
    assert not job_work_dir(settings, job_id).exists()
    assert not job_outputs_dir(settings, job_id).exists()


def test_processing_timeout_is_enforced(make_settings, make_audio, fake_separator):
    base = make_settings()
    settings = base.model_copy(update={"processing_timeout_seconds": 0.3})
    store = JobStore(settings.db_path)
    source = make_audio("tone.wav", duration=2.0)
    job_id, job = _submit(settings, store, source)

    assert process_job(job, settings, store, separator=fake_separator(delay=0.8)) is False

    failed = store.get_job(job_id)
    assert failed["status"] == "failed"
    assert failed["error_code"] == "PROCESSING_TIMEOUT"
    assert not job_work_dir(settings, job_id).exists()
    assert not job_outputs_dir(settings, job_id).exists()


def test_corrupt_source_fails_during_decode_and_is_removed(make_settings, tmp_path, ffmpeg_binaries, fake_separator):
    settings = make_settings()
    store = JobStore(settings.db_path)
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"not an mp3 at all" * 200)
    job_id, job = _submit(settings, store, broken)

    assert process_job(job, settings, store, separator=fake_separator()) is False

    failed = store.get_job(job_id)
    assert failed["error_code"] == "CORRUPT_AUDIO"
    assert not job_source_dir(settings, job_id).exists()
    assert not job_outputs_dir(settings, job_id).exists()


def test_insufficient_disk_space_fails_before_heavy_work(make_settings, make_audio, fake_separator):
    base = make_settings()
    settings = base.model_copy(update={"min_free_disk_mb": 10**9})
    store = JobStore(settings.db_path)
    source = make_audio("tone.wav", duration=2.0)
    job_id, job = _submit(settings, store, source)

    assert process_job(job, settings, store, separator=fake_separator()) is False

    failed = store.get_job(job_id)
    assert failed["error_code"] == "INSUFFICIENT_RESOURCES"
    assert "storage" in failed["error_message"].lower() or "resources" in failed["error_message"].lower()
    assert not job_outputs_dir(settings, job_id).exists()


def test_invalid_encoder_output_is_rejected_and_cleaned(make_settings, make_audio, fake_separator, monkeypatch):
    settings = make_settings()
    store = JobStore(settings.db_path)
    source = make_audio("tone.wav", duration=2.0)
    job_id, job = _submit(settings, store, source)

    def broken_encode(stem, destination, **kwargs):
        Path(destination).write_bytes(b"not really an mp3")

    monkeypatch.setattr("app.pipeline.encode_stem", broken_encode)

    assert process_job(job, settings, store, separator=fake_separator()) is False

    failed = store.get_job(job_id)
    assert failed["status"] == "failed"
    assert failed["error_code"] == "OUTPUT_VALIDATION_FAILED"
    assert not job_outputs_dir(settings, job_id).exists()
    assert not job_work_dir(settings, job_id).exists()


def test_oom_detection_helpers():
    assert _looks_like_oom("", -9)
    assert _looks_like_oom("RuntimeError: CUDA out of memory.", 1)
    assert _looks_like_oom("MemoryError", 1)
    assert not _looks_like_oom("normal error message", 1)
