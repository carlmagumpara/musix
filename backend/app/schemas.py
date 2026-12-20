"""Pydantic response models (serialised as camelCase for the frontend)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class PublicConfig(ApiModel):
    accepted_formats: list[str]
    max_file_size_bytes: int
    max_file_size_mb: int
    min_duration_seconds: float
    max_duration_seconds: int
    bitrates_kbps: list[int]
    default_bitrate_kbps: int
    normalize_default: bool = False
    retention_minutes: int
    max_queue_size: int


class JobError(ApiModel):
    code: str
    message: str
    retryable: bool


class JobOutput(ApiModel):
    kind: Literal["voice", "music"]
    filename: str
    url: str
    duration_seconds: float


class JobResponse(ApiModel):
    id: str
    status: Literal["queued", "processing", "completed", "failed", "expired"]
    stage: str
    progress: float | None
    filename: str
    duration_seconds: float
    sample_rate: int
    bitrate_kbps: int
    normalize: bool
    created_at: datetime
    completed_at: datetime | None = None
    expires_at: datetime | None = None
    error: JobError | None = None
    outputs: list[JobOutput] = []
