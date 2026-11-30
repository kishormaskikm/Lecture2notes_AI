"""Schemas for timestamped transcription output and status."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class TranscriptSegment(BaseModel):
    """One timestamped transcript segment."""

    segment_id: str
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    text: str
    confidence: float | None = Field(default=None, ge=0, le=1)


class TranscriptMetadata(BaseModel):
    """Persisted result of a faster-whisper transcription run."""

    video_id: str
    language: str
    model: str
    device: str
    compute_type: str
    status: Literal["completed", "failed"]
    segment_count: int = 0
    transcript_path: str | None = None
    srt_path: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    error: str | None = None
