"""Stable, user-safe error definitions.

Internal details (paths, stderr, tracebacks) are logged by the server and must
never be placed in these messages: they are returned to the browser verbatim.
"""

from __future__ import annotations

from typing import Any

# code: (default message, HTTP status, retryable)
ERROR_DEFINITIONS: dict[str, tuple[str, int, bool]] = {
    "INVALID_REQUEST": ("That request wasn't valid. Please try again.", 400, False),
    "INVALID_UPLOAD": ("The upload didn't arrive correctly. Please try sending the file again.", 400, False),
    "EMPTY_FILE": ("That file is empty. Choose an audio file that contains sound.", 400, False),
    "UNSUPPORTED_FORMAT": ("That file isn't a supported MP3, WAV, or M4A audio file.", 415, False),
    "FILE_TOO_LARGE": ("That file is too large. Choose a smaller file.", 413, False),
    "DURATION_TOO_SHORT": ("That recording is too short to separate.", 422, False),
    "DURATION_TOO_LONG": ("That recording is too long to separate. Trim it and try again.", 422, False),
    "CORRUPT_AUDIO": ("We couldn't read that audio file. It may be damaged or incomplete.", 422, False),
    "INVALID_OPTIONS": ("One of the selected options isn't supported. Refresh the page and try again.", 422, False),
    "JOB_NOT_FOUND": ("We couldn't find that job. It may have been removed.", 404, False),
    "JOB_NOT_READY": ("Those files aren't ready yet. Check the job status and try again.", 409, False),
    "JOB_EXPIRED": ("Those files are no longer available. They're deleted automatically after a short time.", 410, True),
    "QUEUE_FULL": ("The separator is busy with other files right now. Please try again in a moment.", 503, True),
    "INSUFFICIENT_RESOURCES": (
        "The server doesn't have enough resources to process this file right now. Try a shorter file or try again later.",
        503,
        True,
    ),
    "PROCESSING_TIMEOUT": (
        "Processing took too long and was stopped. Try a shorter file or try again.",
        504,
        True,
    ),
    "SEPARATION_FAILED": (
        "We couldn't separate this audio. The file may be unusual, or the separator hit a problem.",
        500,
        True,
    ),
    "ENCODING_FAILED": ("We separated the audio but couldn't create the MP3 files. Please try again.", 500, True),
    "OUTPUT_VALIDATION_FAILED": (
        "The finished MP3 files didn't pass our checks, so they weren't saved. Please try again.",
        500,
        True,
    ),
    "WORKER_INTERRUPTED": (
        "Processing was interrupted by a server restart. Please try again.",
        500,
        True,
    ),
    "INTERNAL_ERROR": ("Something went wrong on our side. Please try again.", 500, True),
    "NOT_FOUND": ("That address doesn't exist.", 404, False),
    "METHOD_NOT_ALLOWED": ("That action isn't allowed here.", 405, False),
}

# Frontend-only error code (never emitted by the server).
CLIENT_ERROR_CODES = {"NETWORK_ERROR"}


class AppError(Exception):
    """An expected failure with a code that is safe to show to the user."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        http_status: int | None = None,
        retryable: bool | None = None,
    ) -> None:
        if code not in ERROR_DEFINITIONS:
            raise ValueError(f"Unknown error code: {code}")
        default_message, default_status, default_retryable = ERROR_DEFINITIONS[code]
        self.code = code
        self.message = message or default_message
        self.http_status = http_status if http_status is not None else default_status
        self.retryable = default_retryable if retryable is None else retryable
        super().__init__(self.message)

    def error_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}

    def body(self) -> dict[str, Any]:
        return {"error": self.error_dict()}
