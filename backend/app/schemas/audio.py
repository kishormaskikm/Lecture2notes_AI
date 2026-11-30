"""Pydantic schemas for Phase 4 audio extraction metadata."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AudioExtractionMetadata(BaseModel):
    """Persisted status and properties for an extracted audio artifact."""

    video_id: str
    audio_path: str
    format: Literal["wav"] = "wav"
    sample_rate: int = Field(description="Audio sample rate in Hz.")
    channels: int = Field(description="Number of audio channels.")
    file_size_bytes: int
    status: Literal["extracted"] = "extracted"
    extracted_at: datetime
