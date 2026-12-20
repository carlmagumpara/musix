"""Application configuration, loaded from MUSIX_* environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MUSIX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = Path("/data")

    # Optional built-frontend directory for single-container deployments such
    # as Render.com, where FastAPI serves the SPA on the same origin as /api.
    # Local Docker Compose leaves this unset and uses the Nginx frontend image.
    static_dir: Path | None = None

    # Upload and validation limits
    max_file_size_mb: int = Field(default=50, ge=1, le=2048)
    min_duration_seconds: float = Field(default=1.0, gt=0)
    max_duration_seconds: int = Field(default=600, ge=2)
    max_queue_size: int = Field(default=8, ge=1, le=100)

    # Worker behaviour
    processing_timeout_seconds: int = Field(default=1800, ge=10, le=86400)
    retention_minutes: int = Field(default=60, ge=1, le=10080)
    upload_ttl_minutes: int = Field(default=60, ge=5, le=1440)
    sweeper_interval_seconds: int = Field(default=30, ge=1)
    worker_poll_interval_seconds: float = Field(default=1.0, gt=0, le=60)
    min_free_disk_mb: int = Field(default=512, ge=64)

    # Audio output
    mp3_bitrate_default: int = 192
    allowed_bitrates: Annotated[tuple[int, ...], NoDecode] = (128, 192, 256, 320)

    # Optional linear loudness normalisation (off by default)
    normalize_target_lufs: float = Field(default=-16.0, le=-5.0, ge=-40.0)
    normalize_peak_db: float = Field(default=-1.0, le=0.0, ge=-10.0)
    normalize_max_gain_db: float = Field(default=12.0, ge=0.0, le=40.0)
    normalize_silence_threshold_lufs: float = Field(default=-60.0, le=-20.0, ge=-90.0)

    # Separation model
    demucs_model: str = Field(default="htdemucs", pattern=r"^[a-zA-Z0-9_]+$")
    demucs_device: str = Field(default="auto", pattern=r"^(auto|cpu|cuda|mps)$")

    # Binaries (override for tests or unusual installs)
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    @field_validator("allowed_bitrates", mode="before")
    @classmethod
    def _parse_bitrates(cls, value: object) -> object:
        if isinstance(value, str):
            raw = value.strip()
            if raw.startswith("["):
                import json

                return tuple(int(item) for item in json.loads(raw))
            return tuple(int(item.strip()) for item in raw.split(",") if item.strip())
        return value

    @field_validator("allowed_bitrates")
    @classmethod
    def _validate_bitrates(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        allowed = {64, 96, 128, 160, 192, 224, 256, 320}
        cleaned = tuple(dict.fromkeys(int(item) for item in value))
        if not cleaned or any(item not in allowed for item in cleaned):
            raise ValueError("allowed_bitrates must be a subset of 64, 96, 128, 160, 192, 224, 256, 320")
        return cleaned

    @model_validator(mode="after")
    def _validate_consistency(self) -> "Settings":
        if self.max_duration_seconds <= self.min_duration_seconds:
            raise ValueError("max_duration_seconds must be greater than min_duration_seconds")
        if self.mp3_bitrate_default not in self.allowed_bitrates:
            raise ValueError("mp3_bitrate_default must be one of allowed_bitrates")
        return self

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def outputs_dir(self) -> Path:
        return self.data_dir / "outputs"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "musix.sqlite3"

    def ensure_dirs(self) -> None:
        for directory in (self.data_dir, self.uploads_dir, self.work_dir, self.outputs_dir, self.tmp_dir):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
