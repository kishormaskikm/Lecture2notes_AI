"""Pydantic schemas for Phase 6 frame extraction."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ExtractedFrame(BaseModel):
    """Metadata for one locally extracted frame."""

    video_id: str
    frame_id: str
    frame_index: int = Field(ge=1)
    timestamp_seconds: float = Field(ge=0)
    timestamp_formatted: str
    file_path: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class FrameIndex(BaseModel):
    """Structured frame metadata artifact."""

    video_id: str
    interval_seconds: float
    output_format: str
    frames: list[ExtractedFrame] = Field(default_factory=list)


class FrameExtractionStatus(BaseModel):
    """Persisted processing status for frame extraction."""

    video_id: str
    status: Literal["pending", "processing", "completed", "failed"]
    interval_seconds: float
    output_format: str
    total_frames: int = 0
    frame_metadata_path: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: str | None = None
