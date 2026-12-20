"""Real Demucs integration tests.

These tests run the actual htdemucs model through the full pipeline:
prepared WAV -> Demucs two-stem separation -> FFmpeg MP3 encoding -> output
validation -> atomic publish. They are skipped unless MUSIX_RUN_REAL_DEMUCS=1
and are meant to run in the worker-test Docker image.

Inputs are generated deterministically:
  * speech: FFmpeg's built-in flite synthesizer
  * instrumental music: procedural NumPy synthesis (chords, bass, drums)
  * singing: an 8 s CC0 excerpt of a real a-cappella performance (see fixtures/README.md)
"""

from __future__ import annotations

import math
import os
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import pytest

try:
    import numpy as np
except ImportError:  # pragma: no cover - only the lightweight api-test image lacks numpy
    np = None

from app.audio import probe_audio
from app.cleanup import job_outputs_dir, job_source_dir, job_work_dir
from app.config import Settings
from app.db import JobStore
from app.pipeline import MUSIC_FILENAME, VOICE_FILENAME, process_job

pytestmark = [
    pytest.mark.real,
    pytest.mark.skipif(
        os.getenv("MUSIX_RUN_REAL_DEMUCS") != "1",
        reason="set MUSIX_RUN_REAL_DEMUCS=1 (use `make test-real`) to run real Demucs tests",
    ),
]

SR = 44100
FIXTURES = Path(__file__).parent / "fixtures"
SINGING_FIXTURE = FIXTURES / "singing_twinkle_cc0.ogg"

# Thresholds are deliberately looser than the observed training-free model
# output so that minor CPU/BLAS numeric variation does not make the suite flaky.
MIN_TARGET_CORRELATION = 0.80
MIN_CLEANLINESS_RATIO = 2.5
MIN_SI_SDR_DB = 6.0
MAX_CROSS_CORRELATION = 0.35
MAX_ALIGNMENT_ERROR_SECONDS = 0.03


def _ffmpeg(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *args],
        capture_output=True,
        check=True,
    )


def _write_wav(path: Path, audio: np.ndarray, sample_rate: int = SR) -> None:
    if audio.ndim == 1:
        audio = np.stack([audio, audio], axis=1)
    assert audio.shape[1] == 2
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    assert peak <= 0.995, f"fixture peak too high before writing: {peak}"
    pcm = np.clip(audio * 32767.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def _decode_mono(path: Path, sample_rate: int = SR) -> np.ndarray:
    """Decode any input (WAV/MP3/Vorbis) to mono float32 via FFmpeg."""
    completed = _ffmpeg(
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "-acodec",
        "pcm_f32le",
        "-",
    )
    return np.frombuffer(completed.stdout, dtype="<f4").astype(np.float64)


def _speech(tmpdir: Path, name: str, text: str) -> np.ndarray:
    raw = tmpdir / f"{name}.wav"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"flite=text='{text}'",
        "-ac",
        "1",
        "-ar",
        str(SR),
        "-c:a",
        "pcm_s16le",
        str(raw),
    )
    audio = _decode_mono(raw)
    rms = float(np.sqrt(np.mean(audio ** 2)))
    return audio * (0.12 / max(rms, 1e-9))


def _rms(audio: np.ndarray) -> float:
    return float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))


def _synth_music(duration: float, bpm: float = 112.0, seed: int = 7) -> np.ndarray:
    """Procedural stereo pop/rock instrumental: chords, arpeggio, bass, drums."""
    rng = np.random.default_rng(seed)
    n = int(round(duration * SR))
    mix = np.zeros((n, 2), dtype=np.float64)
    beat = 60.0 / bpm
    eighth = beat / 2.0
    bar = beat * 4.0

    def add_tone(
        start: float,
        freq: float,
        length: float,
        amp: float,
        pan: float,
        decay: float,
        harmonics: int = 5,
    ) -> None:
        begin = int(round(start * SR))
        if begin >= n:
            return
        count = min(int(round(length * SR)), n - begin)
        if count <= 0:
            return
        tt = np.arange(count) / SR
        envelope = (1.0 - np.exp(-tt / 0.004)) * np.exp(-tt * decay)
        signal = np.zeros(count)
        for h in range(1, harmonics + 1):
            signal += (1.0 / (h ** 1.6)) * np.sin(2 * np.pi * freq * h * tt + 0.2 * h)
        signal *= envelope * amp
        left = math.cos((pan + 1.0) * math.pi / 4.0)
        right = math.sin((pan + 1.0) * math.pi / 4.0)
        mix[begin : begin + count, 0] += signal * left
        mix[begin : begin + count, 1] += signal * right

    chords = [
        (45, [57, 60, 64, 69]),  # A minor
        (41, [53, 57, 60, 65]),  # F major
        (48, [55, 60, 64, 67]),  # C major
        (43, [55, 59, 62, 67]),  # G major
    ]
    for beat_index in range(int(math.ceil(duration / beat))):
        start = beat_index * beat
        root_midi, tones = chords[int(start // bar) % len(chords)]
        root_freq = 440.0 * 2 ** ((root_midi - 12 - 69) / 12.0)
        add_tone(start, root_freq, beat * 0.95, 0.22, 0.0, 3.0, harmonics=3)
        begin = int(start * SR)
        if beat_index % 2 == 0:
            count = min(int(0.18 * SR), n - begin)
            if count > 0:
                tt = np.arange(count) / SR
                freq = 48.0 + 95.0 * np.exp(-tt * 28.0)
                kick = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-tt * 19.0) * 0.34
                mix[begin : begin + count, 0] += kick
                mix[begin : begin + count, 1] += kick
        else:
            count = min(int(0.16 * SR), n - begin)
            if count > 0:
                tt = np.arange(count) / SR
                noise = rng.standard_normal(count)
                snare = noise * np.exp(-tt * 35.0) * 0.11 + np.sin(2 * np.pi * 185.0 * tt) * np.exp(-tt * 28.0) * 0.10
                mix[begin : begin + count, 0] += snare
                mix[begin : begin + count, 1] += snare * 0.9
        for half in range(2):
            note_start = start + half * eighth
            note_index = beat_index * 2 + half
            midi = tones[note_index % len(tones)] + (12 if (note_index // 2) % 4 == 3 else 0)
            freq = 440.0 * 2 ** ((midi - 69) / 12.0)
            pan = 0.35 if note_index % 2 == 0 else -0.35
            add_tone(note_start, freq, eighth * 2.2, 0.105, pan, 5.0, harmonics=6)
            hat_begin = int(note_start * SR)
            count = min(int(0.06 * SR), n - hat_begin)
            if count > 0:
                tt = np.arange(count) / SR
                hat = rng.standard_normal(count) * np.exp(-tt * 80.0) * 0.03
                mix[hat_begin : hat_begin + count, 0] += hat
                mix[hat_begin : hat_begin + count, 1] += hat * (0.8 if half else 1.0)
    fade = int(0.03 * SR)
    if n > 2 * fade:
        mix[:fade] *= np.linspace(0.0, 1.0, fade)[:, None]
        mix[-fade:] *= np.linspace(1.0, 0.0, fade)[:, None]
    rms = _rms(mix)
    return mix * (0.12 / max(rms, 1e-9))


def _stereo(mono: np.ndarray) -> np.ndarray:
    return np.stack([mono, mono], axis=1)


def _make_mixture(
    voice: np.ndarray,
    music: np.ndarray,
    directory: Path,
    stem: str,
    *,
    max_peak: float = 0.92,
    source_rate: int = SR,
) -> tuple[Path, Path, Path]:
    """Write a peak-safe mixture plus both truth stems; return their paths."""
    count = min(len(voice), len(music))
    voice_part = _stereo(voice[:count])
    music_part = music[:count].copy()
    mixed = voice_part + music_part
    peak = float(np.max(np.abs(mixed)))
    if peak > max_peak:
        scale = max_peak / peak
        voice_part *= scale
        music_part *= scale
        mixed *= scale

    source = directory / f"{stem}_mixture.wav"
    voice_path = directory / f"{stem}_voice_truth.wav"
    music_path = directory / f"{stem}_music_truth.wav"
    _write_wav(source, mixed, sample_rate=source_rate)
    _write_wav(voice_path, voice_part)
    _write_wav(music_path, music_part)
    return source, voice_path, music_path


@dataclass(frozen=True)
class Case:
    source: Path
    voice_truth: Path
    music_truth: Path
    duration: float
    sample_rate: int


@dataclass(frozen=True)
class RealFixtures:
    speech_music: Case
    singing_music: Case
    short_voice: Case
    music_only: Case
    long_mix: Case


@pytest.fixture(scope="session")
def real_fixtures(tmp_path_factory: pytest.TempPathFactory) -> RealFixtures:
    assert np is not None, "NumPy is required for real tests; run them in worker-test (`make test-real`)"
    assert SINGING_FIXTURE.is_file(), f"missing fixture: {SINGING_FIXTURE}"
    root = tmp_path_factory.mktemp("musix-real-fixtures")
    assert subprocess.run(["ffmpeg", "-version"], capture_output=True).returncode == 0

    full_speech_text = (
        "The quick brown fox jumps over the lazy dog. "
        "Pack my box with five dozen liquor jugs. "
        "She sells sea shells by the sea shore."
    )
    speech = _speech(root, "speech", full_speech_text)
    music8 = _synth_music(8.0)

    speech_mix = _make_mixture(speech, music8, root, "speech")

    singing_raw = root / "singing_raw.wav"
    _ffmpeg(
        "-i",
        str(SINGING_FIXTURE),
        "-ac",
        "1",
        "-ar",
        str(SR),
        "-c:a",
        "pcm_s16le",
        str(singing_raw),
    )
    singing = _decode_mono(singing_raw)[: int(8.0 * SR)]
    singing *= 0.13 / max(_rms(singing), 1e-9)
    assert len(singing) / SR == pytest.approx(8.0, abs=0.001)
    # Encode this mixture as 48 kHz WAV to exercise real rate restoration:
    # Demucs always works at 44.1 kHz internally, then the pipeline must restore 48 kHz.
    singing_dir = root / "singing48k"
    singing_dir.mkdir()
    base_sing = _make_mixture(singing, music8, root, "singing", source_rate=SR)
    source48 = singing_dir / "singing_mixture_48k.wav"
    _ffmpeg("-i", str(base_sing[0]), "-ar", "48000", "-c:a", "pcm_s16le", str(source48))
    singing_mix = Case(
        source=source48,
        voice_truth=base_sing[1],
        music_truth=base_sing[2],
        duration=8.0,
        sample_rate=48000,
    )

    short_text = "Hello there. This is a short voice note with a clear spoken message."
    short_voice_audio = _speech(root, "short_voice_raw", short_text)
    short_voice_path = root / "short_voice.wav"
    _write_wav(short_voice_path, _stereo(short_voice_audio))
    short_voice = Case(
        source=short_voice_path,
        voice_truth=short_voice_path,
        music_truth=root / "no_music_truth.wav",
        duration=len(short_voice_audio) / SR,
        sample_rate=SR,
    )
    assert 1.0 < short_voice.duration < 5.0

    music_only_audio = music8[: int(4.5 * SR)]
    music_only_path = root / "music_only.wav"
    _write_wav(music_only_path, music_only_audio)
    music_only = Case(
        source=music_only_path,
        voice_truth=root / "no_voice_truth.wav",
        music_truth=music_only_path,
        duration=4.5,
        sample_rate=SR,
    )

    # ~25 s long mixture with three sentences over continuous instrumental music.
    gap = np.zeros(int(0.2 * SR))
    long_voice = np.concatenate([speech, gap, speech, gap, speech])
    long_music = _synth_music(len(long_voice) / SR, bpm=112.0, seed=11)
    long_paths = _make_mixture(long_voice, long_music, root, "long")
    long_mix = Case(
        source=long_paths[0],
        voice_truth=long_paths[1],
        music_truth=long_paths[2],
        duration=len(long_voice) / SR,
        sample_rate=SR,
    )
    assert 24.0 < long_mix.duration < 27.0

    return RealFixtures(
        speech_music=Case(source=speech_mix[0], voice_truth=speech_mix[1], music_truth=speech_mix[2], duration=len(speech) / SR, sample_rate=SR),
        singing_music=singing_mix,
        short_voice=short_voice,
        music_only=music_only,
        long_mix=long_mix,
    )


def _run_pipeline(
    case: Case,
    tmp_path: Path,
    *,
    bitrate: int = 192,
    normalize: bool = False,
) -> tuple[Settings, JobStore, dict, Path]:
    settings = Settings(
        data_dir=tmp_path / "data",
        max_file_size_mb=10,
        min_duration_seconds=0.5,
        max_duration_seconds=60,
        processing_timeout_seconds=900,
        retention_minutes=60,
        min_free_disk_mb=64,
        mp3_bitrate_default=192,
        demucs_model="htdemucs",
        demucs_device=os.getenv("MUSIX_TEST_DEMUCS_DEVICE", "cpu"),
    )
    settings.ensure_dirs()
    store = JobStore(settings.db_path)
    job_id = uuid4().hex
    destination = job_source_dir(settings, job_id) / "source.wav"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(case.source.read_bytes())

    store.create_job_if_capacity(
        job_id=job_id,
        filename=case.source.name,
        extension="wav",
        size=case.source.stat().st_size,
        duration_seconds=case.duration,
        sample_rate=case.sample_rate,
        channels=2,
        bitrate_kbps=bitrate,
        normalize=normalize,
        max_active=8,
    )
    claimed = store.claim_next("real-test-worker")
    assert claimed is not None and claimed["id"] == job_id
    assert process_job(claimed, settings, store) is True

    job = store.get_job(job_id)
    assert job is not None
    assert job["status"] == "completed", job.get("error_message")
    assert job["stage"] == "done"
    assert job["progress"] == pytest.approx(100.0)
    assert not job_source_dir(settings, job_id).exists()
    assert not job_work_dir(settings, job_id).exists()

    output_dir = job_outputs_dir(settings, job_id)
    assert sorted(entry.name for entry in output_dir.iterdir()) == sorted([VOICE_FILENAME, MUSIC_FILENAME])
    voice = output_dir / VOICE_FILENAME
    music = output_dir / MUSIC_FILENAME
    for path in (voice, music):
        info = probe_audio(path, settings)
        target_rate = case.sample_rate if case.sample_rate in {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000} else 48000
        assert "mp3" in info.format_names
        assert info.codec_name == "mp3"
        assert info.sample_rate == target_rate
        assert info.channels == 2
        assert abs(info.duration_seconds - case.duration) <= 0.09
        assert info.bit_rate is not None and abs(info.bit_rate - bitrate * 1000) <= max(8000, bitrate * 100)
        _ffmpeg("-v", "error", "-xerror", "-i", str(path), "-f", "null", "-")
    return settings, store, job, output_dir


def _analyze(estimate_path: Path, target_path: Path) -> tuple[float, float, int]:
    """Return (aligned correlation, SI-SDR dB, lag samples) for estimate vs target."""
    estimate = _decode_mono(estimate_path)
    target = _decode_mono(target_path)
    max_lag = int(0.25 * SR)
    count = min(len(estimate), len(target)) - 2 * max_lag
    assert count > SR, "recording too short for alignment analysis"
    a = estimate[max_lag : max_lag + count]
    b = target[max_lag : max_lag + count]
    a = a - a.mean()
    b = b - b.mean()
    size = 1 << (count * 2).bit_length()
    spec_a = np.fft.rfft(a, size)
    spec_b = np.fft.rfft(b, size)
    corr = np.fft.irfft(spec_a * np.conj(spec_b), size)
    raw = np.concatenate([corr[: max_lag + 1], corr[-max_lag:]])
    lags = np.concatenate([np.arange(0, max_lag + 1), np.arange(-max_lag, 0)])
    denominator = math.sqrt(float(np.sum(a * a) * np.sum(b * b))) or 1.0
    coeffs = raw / denominator
    best = int(np.argmax(coeffs))
    corr_value = float(coeffs[best])
    lag = int(lags[best])

    if lag > 0:
        est_aligned = estimate[lag:]
        tgt_aligned = target
    elif lag < 0:
        est_aligned = estimate
        tgt_aligned = target[-lag:]
    else:
        est_aligned = estimate
        tgt_aligned = target
    n = min(len(est_aligned), len(tgt_aligned))
    est_aligned = est_aligned[:n]
    tgt_aligned = tgt_aligned[:n]
    alpha = float(np.dot(est_aligned, tgt_aligned) / max(float(np.dot(tgt_aligned, tgt_aligned)), 1e-12))
    scaled = alpha * tgt_aligned
    noise = est_aligned - scaled
    signal_power = float(np.dot(scaled, scaled))
    noise_power = float(np.dot(noise, noise))
    if signal_power <= 1e-10:
        sdr = float("-inf")
    else:
        sdr = 10.0 * math.log10(signal_power / max(noise_power, 1e-12))
    return corr_value, sdr, lag


def _assert_separated(
    voice_mp3: Path,
    music_mp3: Path,
    voice_truth: Path,
    music_truth: Path,
    *,
    min_corr: float = MIN_TARGET_CORRELATION,
    min_sdr: float = MIN_SI_SDR_DB,
    max_cross: float = MAX_CROSS_CORRELATION,
) -> None:
    voice_vs_voice, voice_sdr, voice_lag = _analyze(voice_mp3, voice_truth)
    voice_vs_music, _, _ = _analyze(voice_mp3, music_truth)
    music_vs_music, music_sdr, music_lag = _analyze(music_mp3, music_truth)
    music_vs_voice, _, _ = _analyze(music_mp3, voice_truth)

    # The target signal dominates each stem, and the opposite source is mostly absent.
    assert voice_vs_voice >= min_corr, f"voice/voice corr={voice_vs_voice:.3f}"
    assert music_vs_music >= min_corr, f"music/music corr={music_vs_music:.3f}"
    assert abs(voice_vs_music) <= max_cross, f"voice/music corr={voice_vs_music:.3f}"
    assert abs(music_vs_voice) <= max_cross, f"music/voice corr={music_vs_voice:.3f}"
    assert abs(voice_vs_voice) >= MIN_CLEANLINESS_RATIO * abs(voice_vs_music)
    assert abs(music_vs_music) >= MIN_CLEANLINESS_RATIO * abs(music_vs_voice)
    assert voice_sdr >= min_sdr, f"voice SI-SDR={voice_sdr:.2f} dB"
    assert music_sdr >= min_sdr, f"music SI-SDR={music_sdr:.2f} dB"

    # Both exported tracks preserve the original timing.
    lag_limit = int(MAX_ALIGNMENT_ERROR_SECONDS * SR)
    assert abs(voice_lag) <= lag_limit, f"voice alignment lag={voice_lag / SR * 1000:.1f} ms"
    assert abs(music_lag) <= lag_limit, f"music alignment lag={music_lag / SR * 1000:.1f} ms"
    assert abs(voice_lag - music_lag) <= lag_limit


def test_real_mixed_speech_and_music(tmp_path, real_fixtures):
    case = real_fixtures.speech_music
    settings, store, job, output_dir = _run_pipeline(case, tmp_path)
    voice, music = output_dir / VOICE_FILENAME, output_dir / MUSIC_FILENAME

    voice_info = probe_audio(voice, settings)
    music_info = probe_audio(music, settings)
    assert abs(voice_info.duration_seconds - music_info.duration_seconds) <= 0.03
    assert abs(voice_info.duration_seconds - case.duration) <= 0.09
    _assert_separated(voice, music, case.voice_truth, case.music_truth)


def test_real_singing_and_instrumental_restores_48khz(tmp_path, real_fixtures):
    case = real_fixtures.singing_music
    settings, store, job, output_dir = _run_pipeline(case, tmp_path, bitrate=256, normalize=True)
    voice, music = output_dir / VOICE_FILENAME, output_dir / MUSIC_FILENAME
    assert job["bitrate_kbps"] == 256
    assert job["normalize"] == 1
    assert probe_audio(voice, settings).sample_rate == 48000
    assert probe_audio(music, settings).sample_rate == 48000
    _assert_separated(voice, music, case.voice_truth, case.music_truth)


def test_real_short_and_single_source_recordings(tmp_path, real_fixtures):
    short = real_fixtures.short_voice
    settings, store, job, output_dir = _run_pipeline(short, tmp_path / "short", bitrate=128)
    voice_short = _decode_mono(output_dir / VOICE_FILENAME)
    music_short = _decode_mono(output_dir / MUSIC_FILENAME)
    voice_rms, music_rms = _rms(voice_short), _rms(music_short)
    # Speech-only input should land almost entirely in the voice stem.
    assert voice_rms >= 4.0 * max(music_rms, 1e-6), f"voice={voice_rms:.5f} music={music_rms:.5f}"
    corr, sdr, lag = _analyze(output_dir / VOICE_FILENAME, short.voice_truth)
    assert corr >= 0.85, f"short voice corr={corr:.3f}"
    assert sdr >= 8.0, f"short voice SI-SDR={sdr:.2f} dB"
    assert abs(lag) <= int(MAX_ALIGNMENT_ERROR_SECONDS * SR)
    voice_info = probe_audio(output_dir / VOICE_FILENAME, settings)
    music_info = probe_audio(output_dir / MUSIC_FILENAME, settings)
    assert abs(voice_info.duration_seconds - music_info.duration_seconds) <= 0.03

    only_music = real_fixtures.music_only
    settings2, store2, job2, output_dir2 = _run_pipeline(only_music, tmp_path / "music", bitrate=320)
    voice_only = _decode_mono(output_dir2 / VOICE_FILENAME)
    music_only = _decode_mono(output_dir2 / MUSIC_FILENAME)
    voice_rms, music_rms = _rms(voice_only), _rms(music_only)
    # Instrumental-only input should land almost entirely in the background stem.
    assert music_rms >= 4.0 * max(voice_rms, 1e-6), f"voice={voice_rms:.5f} music={music_rms:.5f}"
    corr, sdr, lag = _analyze(output_dir2 / MUSIC_FILENAME, only_music.music_truth)
    assert corr >= 0.85, f"music-only corr={corr:.3f}"
    assert sdr >= 8.0, f"music-only SI-SDR={sdr:.2f} dB"
    assert abs(lag) <= int(MAX_ALIGNMENT_ERROR_SECONDS * SR)
    info = probe_audio(output_dir2 / MUSIC_FILENAME, settings2)
    assert abs(info.duration_seconds - only_music.duration) <= 0.09


def test_real_long_recording_keeps_timing_and_separation(tmp_path, real_fixtures):
    case = real_fixtures.long_mix
    settings, store, job, output_dir = _run_pipeline(case, tmp_path)
    voice, music = output_dir / VOICE_FILENAME, output_dir / MUSIC_FILENAME
    voice_info = probe_audio(voice, settings)
    music_info = probe_audio(music, settings)
    assert abs(voice_info.duration_seconds - case.duration) <= 0.1
    assert abs(music_info.duration_seconds - case.duration) <= 0.1
    assert abs(voice_info.duration_seconds - music_info.duration_seconds) <= 0.03
    _assert_separated(
        voice,
        music,
        case.voice_truth,
        case.music_truth,
        min_corr=0.78,
        min_sdr=5.0,
        max_cross=0.4,
    )
