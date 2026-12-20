from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.cleanup import job_outputs_dir, job_source_dir
from app.pipeline import MUSIC_FILENAME, VOICE_FILENAME


@pytest.fixture
def client(make_settings) -> TestClient:
    app = create_app(make_settings())
    with TestClient(app) as test_client:
        yield test_client


def _upload(client: TestClient, filename: str, payload: bytes, *, content_type: str = "application/octet-stream", **data: Any):
    form = {key: str(value) for key, value in data.items()}
    return client.post("/api/jobs", files={"file": (filename, payload, content_type)}, data=form)


def _audio(client: TestClient, make_audio, name: str = "tone.wav", **kwargs: Any):
    path = make_audio(name, **kwargs)
    return client.post(
        "/api/jobs",
        files={"file": (name, path.read_bytes(), "audio/wav")},
    )


def _complete(app, job_id: str, *, expires_in: float = 3600.0) -> None:
    settings = app.state.settings
    store = app.state.store
    directory = job_outputs_dir(settings, job_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / VOICE_FILENAME).write_bytes(b"VOICE-MP3-BYTES")
    (directory / MUSIC_FILENAME).write_bytes(b"MUSIC-MP3-BYTES")
    now = time.time()
    store.complete_job(job_id, finished_at=now, expires_at=now + expires_in)


def test_config_endpoint_exposes_limits_and_defaults(client):
    response = client.get("/api/config")
    assert response.status_code == 200
    body = response.json()
    assert body["acceptedFormats"] == ["mp3", "wav", "m4a"]
    assert body["defaultBitrateKbps"] == 192
    assert body["bitratesKbps"] == [128, 192, 256, 320]
    assert body["normalizeDefault"] is False
    assert body["maxFileSizeBytes"] == 2 * 1024 * 1024
    assert body["minDurationSeconds"] == 0.5
    assert body["retentionMinutes"] == 60
    assert "error" not in body


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_valid_audio_creates_queued_job(client, make_audio):
    app = client.app
    settings = app.state.settings
    path = make_audio("My Song.wav", duration=2.0)

    response = client.post(
        "/api/jobs",
        files={"file": ("../../My Song.wav", path.read_bytes(), "audio/wav")},
        data={"bitrate_kbps": "256", "normalize": "true"},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["stage"] == "queued"
    assert body["filename"] == "My Song.wav"
    assert body["bitrateKbps"] == 256
    assert body["normalize"] is True
    assert body["outputs"] == []
    assert body["error"] is None
    assert abs(body["durationSeconds"] - 2.0) < 0.15

    job_id = body["id"]
    assert len(job_id) == 32
    assert (job_source_dir(settings, job_id) / "source.wav").is_file()
    assert not (job_source_dir(settings, job_id) / "upload.part").exists()
    assert str(settings.data_dir) not in response.text


def test_upload_defaults_to_192_kbps_and_no_normalization(client, make_audio):
    response = _audio(client, make_audio, "tone.mp3", kind="mp3")
    assert response.status_code == 202
    assert response.json()["bitrateKbps"] == 192
    assert response.json()["normalize"] is False


def test_empty_upload_is_rejected_and_cleaned(client):
    app = client.app
    settings = app.state.settings
    response = _upload(client, "empty.wav", b"", content_type="audio/wav")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "EMPTY_FILE"
    assert response.json()["error"]["retryable"] is False
    assert app.state.store.count_active() == 0
    assert list(settings.uploads_dir.iterdir()) == []


def test_unsupported_extension_is_rejected(client, make_audio):
    path = make_audio("track.ogg", kind="wav")
    response = _upload(client, "track.ogg", path.read_bytes(), content_type="audio/ogg")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FORMAT"


def test_disguised_file_is_rejected_by_actual_content(client, make_audio):
    path = make_audio("real.wav", kind="wav")
    response = _upload(client, "fake.mp3", path.read_bytes(), content_type="audio/mpeg")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FORMAT"


def test_corrupt_file_is_rejected_safely(client):
    response = _upload(client, "broken.mp3", b"not audio" * 500, content_type="audio/mpeg")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "CORRUPT_AUDIO"
    assert "traceback" not in response.text.lower()
    assert "/data" not in response.text


def test_oversized_upload_is_rejected(client, make_settings):
    app = client.app
    payload = b"0" * (app.state.settings.max_file_size_bytes + 1)
    response = _upload(client, "big.wav", payload, content_type="audio/wav")
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert "2 MB" in response.json()["error"]["message"]
    assert app.state.store.count_active() == 0
    assert list(app.state.settings.uploads_dir.iterdir()) == []


def test_duration_limits_return_specific_errors(make_settings, make_audio):
    short_app = create_app(make_settings(min_duration_seconds=1.0))
    with TestClient(short_app) as short_client:
        short_path = make_audio("short.wav", duration=0.3)
        response = _upload(short_client, "short.wav", short_path.read_bytes(), content_type="audio/wav")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "DURATION_TOO_SHORT"

    long_app = create_app(make_settings(max_duration_seconds=2))
    with TestClient(long_app) as long_client:
        long_path = make_audio("long.wav", duration=3.5)
        response = _upload(long_client, "long.wav", long_path.read_bytes(), content_type="audio/wav")
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "DURATION_TOO_LONG"


def test_invalid_options_are_rejected(client, make_audio):
    path = make_audio("tone.wav")
    response = _upload(client, "tone.wav", path.read_bytes(), content_type="audio/wav", bitrate_kbps=999)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "INVALID_OPTIONS"
    assert "128" in error["message"]


def test_missing_file_returns_structured_error(client):
    response = client.post("/api/jobs", data={"bitrate_kbps": "192"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_queue_capacity_returns_503_with_retry_after(make_settings, make_audio):
    app = create_app(make_settings(max_queue_size=1))
    with TestClient(app) as client:
        path = make_audio("tone.wav")
        first = _upload(client, "tone.wav", path.read_bytes(), content_type="audio/wav")
        assert first.status_code == 202
        second = _upload(client, "tone.wav", path.read_bytes(), content_type="audio/wav")
        assert second.status_code == 503
        assert second.headers.get("retry-after") == "5"
        error = second.json()["error"]
        assert error["code"] == "QUEUE_FULL"
        assert error["retryable"] is True
        assert app.state.store.count_active() == 1
        # Rejecting the second job must not leave an upload directory behind.
        assert len(list(app.state.settings.uploads_dir.iterdir())) == 1


def test_unknown_and_malformed_job_ids_are_404(client):
    assert client.get("/api/jobs/" + "0" * 32).json()["error"]["code"] == "JOB_NOT_FOUND"
    assert client.get("/api/jobs/not-valid").status_code == 404
    assert client.get("/api/jobs/../../etc/passwd").status_code == 404


def test_download_before_completion_is_409(client, make_audio):
    job_id = _audio(client, make_audio).json()["id"]
    response = client.get(f"/api/jobs/{job_id}/download/voice")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "JOB_NOT_READY"


def test_completed_job_exposes_exactly_two_outputs_and_downloads(client, make_audio):
    app = client.app
    settings = app.state.settings
    job_id = _audio(client, make_audio).json()["id"]
    _complete(app, job_id)

    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["progress"] == 100
    assert body["error"] is None
    assert [output["kind"] for output in body["outputs"]] == ["voice", "music"]
    assert [output["filename"] for output in body["outputs"]] == [VOICE_FILENAME, MUSIC_FILENAME]
    assert [output["url"] for output in body["outputs"]] == [
        f"/api/jobs/{job_id}/download/voice",
        f"/api/jobs/{job_id}/download/music",
    ]
    assert str(settings.data_dir) not in response.text

    inline_voice = client.get(f"/api/jobs/{job_id}/download/voice")
    assert inline_voice.status_code == 200
    assert inline_voice.content == b"VOICE-MP3-BYTES"
    assert inline_voice.headers["content-type"].startswith("audio/mpeg")
    assert inline_voice.headers["content-disposition"] == 'inline; filename="voice_only.mp3"'
    assert inline_voice.headers["cache-control"].startswith("private")

    attachment = client.get(f"/api/jobs/{job_id}/download/voice?download=true")
    assert attachment.status_code == 200
    assert attachment.headers["content-disposition"] == 'attachment; filename="voice_only.mp3"'

    music = client.get(f"/api/jobs/{job_id}/download/music?download=true")
    assert music.status_code == 200
    assert music.content == b"MUSIC-MP3-BYTES"
    assert music.headers["content-disposition"] == 'attachment; filename="background_music_only.mp3"'
    assert str(settings.data_dir) not in music.headers.get("content-disposition", "")


def test_completed_job_404s_for_unknown_output_kind(client, make_audio):
    app = client.app
    job_id = _audio(client, make_audio).json()["id"]
    _complete(app, job_id)
    response = client.get(f"/api/jobs/{job_id}/download/other")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_expired_job_is_cleaned_on_read_and_download_gone(client, make_audio):
    app = client.app
    settings = app.state.settings
    job_id = _audio(client, make_audio).json()["id"]
    _complete(app, job_id, expires_in=-5)

    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "expired"
    assert body["outputs"] == []
    assert body["error"]["code"] == "JOB_EXPIRED"
    assert body["filename"] == ""
    assert not job_outputs_dir(settings, job_id).exists()

    download = client.get(f"/api/jobs/{job_id}/download/voice")
    assert download.status_code == 410
    assert download.json()["error"]["code"] == "JOB_EXPIRED"


def test_expired_download_triggers_cleanup_without_prior_status_read(client, make_audio):
    app = client.app
    settings = app.state.settings
    job_id = _audio(client, make_audio).json()["id"]
    _complete(app, job_id, expires_in=-1)
    response = client.get(f"/api/jobs/{job_id}/download/voice")
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "JOB_EXPIRED"
    assert not job_outputs_dir(settings, job_id).exists()


def test_failed_job_reports_safe_error_and_has_no_downloads(client, make_audio):
    app = client.app
    job_id = _audio(client, make_audio).json()["id"]
    now = time.time()
    app.state.store.fail_job(
        job_id,
        "SEPARATION_FAILED",
        "We couldn't separate this audio.",
        True,
        finished_at=now,
        expires_at=now + 3600,
    )
    response = client.get(f"/api/jobs/{job_id}")
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"] == {
        "code": "SEPARATION_FAILED",
        "message": "We couldn't separate this audio.",
        "retryable": True,
    }
    assert body["outputs"] == []
    download = client.get(f"/api/jobs/{job_id}/download/voice")
    assert download.status_code == 409
    assert download.json()["error"]["code"] == "JOB_NOT_READY"


def test_missing_output_file_returns_gone_and_marks_expired(client, make_audio):
    app = client.app
    settings = app.state.settings
    job_id = _audio(client, make_audio).json()["id"]
    _complete(app, job_id)
    (job_outputs_dir(settings, job_id) / VOICE_FILENAME).unlink()
    response = client.get(f"/api/jobs/{job_id}/download/voice")
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "JOB_EXPIRED"
    assert app.state.store.get_job(job_id)["status"] == "expired"


def test_delete_completed_job_removes_files(client, make_audio):
    app = client.app
    settings = app.state.settings
    job_id = _audio(client, make_audio).json()["id"]
    _complete(app, job_id)
    response = client.delete(f"/api/jobs/{job_id}")
    assert response.status_code == 204
    assert not job_outputs_dir(settings, job_id).exists()
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "expired"


def test_cannot_delete_running_job(client, make_audio):
    job_id = _audio(client, make_audio).json()["id"]
    response = client.delete(f"/api/jobs/{job_id}")
    assert response.status_code == 409


def test_http_errors_are_structured(client):
    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"

    wrong_method = client.put("/api/config")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "METHOD_NOT_ALLOWED"

    # No framework fingerprints or filesystem paths leak in errors.
    for response in (missing, wrong_method):
        assert "traceback" not in response.text.lower()
        assert "starlette" not in response.text.lower()
        assert "fastapi" not in response.text.lower()
