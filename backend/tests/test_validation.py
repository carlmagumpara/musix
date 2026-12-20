from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.errors import AppError
from app.validation import normalize_filename, validate_uploaded_audio


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("song.mp3", "song.mp3"),
        ("../../etc/passwd.mp3", "passwd.mp3"),
        ("C:\\Users\\me\\voice note.m4a", "voice note.m4a"),
        ("bad\x00name\x1f.wav", "badname.wav"),
        ("   ...  ", "audio"),
        ("", "audio"),
        (None, "audio"),
    ],
)
def test_normalize_filename_removes_paths_and_control_chars(raw, expected):
    assert normalize_filename(raw) == expected


def test_normalize_filename_bounds_length_and_keeps_extension():
    name = normalize_filename("a" * 400 + ".mp3")
    assert len(name) <= 180
    assert name.endswith(".mp3")


def test_valid_mp3_wav_and_m4a_are_accepted(make_settings, make_audio):
    settings = make_settings()
    for ext, kind in (("mp3", "mp3"), ("wav", "wav"), ("m4a", "m4a")):
        path = make_audio(f"tone.{ext}", kind=kind, duration=2.0)
        info = validate_uploaded_audio(path, f"tone.{ext}", settings)
        assert abs(info.duration_seconds - 2.0) < 0.15
        assert info.sample_rate == 44100
        assert info.channels >= 1


def test_uppercase_extension_is_accepted(make_settings, make_audio):
    settings = make_settings()
    path = make_audio("TONE.MP3", kind="mp3", duration=2.0)
    info = validate_uploaded_audio(path, "TONE.MP3", settings)
    assert info.duration_seconds > 1.5


def test_unsupported_extension_is_rejected(make_settings, make_audio):
    settings = make_settings()
    path = make_audio("track.ogg", kind="wav")
    with pytest.raises(AppError) as exc_info:
        validate_uploaded_audio(path, "track.ogg", settings)
    assert exc_info.value.code == "UNSUPPORTED_FORMAT"


def test_content_must_match_extension(make_settings, make_audio):
    settings = make_settings()
    wav = make_audio("real.wav", kind="wav")
    disguised = wav.with_name("disguised.mp3")
    shutil.copyfile(wav, disguised)
    with pytest.raises(AppError) as exc_info:
        validate_uploaded_audio(disguised, disguised.name, settings)
    assert exc_info.value.code == "UNSUPPORTED_FORMAT"


def test_random_bytes_are_reported_as_corrupt(make_settings, tmp_path):
    settings = make_settings()
    path = tmp_path / "broken.mp3"
    path.write_bytes(b"this is definitely not audio" * 100)
    with pytest.raises(AppError) as exc_info:
        validate_uploaded_audio(path, path.name, settings)
    assert exc_info.value.code == "CORRUPT_AUDIO"


def test_container_without_audio_is_rejected(make_settings, tmp_path, ffmpeg_binaries):
    settings = make_settings()
    path = tmp_path / "silent-video.m4a"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x64:d=1",
            "-c:v",
            "mpeg4",
            "-an",
            str(path),
        ],
        check=True,
    )
    with pytest.raises(AppError) as exc_info:
        validate_uploaded_audio(path, path.name, settings)
    assert exc_info.value.code == "UNSUPPORTED_FORMAT"


def test_short_audio_is_rejected(make_settings, make_audio):
    settings = make_settings(min_duration_seconds=1.0)
    path = make_audio("short.wav", duration=0.3)
    with pytest.raises(AppError) as exc_info:
        validate_uploaded_audio(path, path.name, settings)
    assert exc_info.value.code == "DURATION_TOO_SHORT"


def test_long_audio_is_rejected(make_settings, make_audio):
    settings = make_settings(max_duration_seconds=2)
    path = make_audio("long.wav", duration=3.5)
    with pytest.raises(AppError) as exc_info:
        validate_uploaded_audio(path, path.name, settings)
    assert exc_info.value.code == "DURATION_TOO_LONG"


def test_settings_reject_invalid_default_bitrate(tmp_path):
    with pytest.raises(ValueError):
        Settings(data_dir=tmp_path, mp3_bitrate_default=999)
