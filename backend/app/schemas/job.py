"""Job and uploaded video API response schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class VideoUploadResponse(BaseModel):
    """Metadata returned after a video is safely staged on local storage."""

    video_id: str
    filename: str
    file_size: int
    status: Literal["uploaded"]

    # Phase 3: summary fields populated when FFprobe metadata extraction
    # succeeds during upload.  These are intentionally optional so the
    # upload response remains backward-compatible even when FFprobe is
    # unavailable or the video cannot be probed.
    duration_seconds: float | None = Field(
        default=None,
        description="Video duration in seconds (from FFprobe).",
    )
    width: int | None = Field(
        default=None,
        description="Primary video stream width in pixels.",
    )
    height: int | None = Field(
        default=None,
        description="Primary video stream height in pixels.",
    )
    has_audio: bool | None = Field(
        default=None,
        description="Whether the video contains an audio stream.",
    )
