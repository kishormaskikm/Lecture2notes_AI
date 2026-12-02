"""Schemas for deterministic Phase 9.1 AI-ready evidence artifacts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AITranscriptSegment(BaseModel):
    start: str
    end: str
    text: str


class AIImageReference(BaseModel):
    available: bool
    relative_path: str | None = None


class AIVisualEvidence(BaseModel):
    frame_id: str
    timestamp: str
    ocr_text: str = ""
    image: AIImageReference


class AIInputChunk(BaseModel):
    video_id: str
    chunk_id: str
    time_range: str
    transcript: list[AITranscriptSegment] = Field(default_factory=list)
    visual_evidence: list[AIVisualEvidence] = Field(default_factory=list)


class AIImageManifestEntry(BaseModel):
    frame_id: str
    timestamp: str
    relative_path: str
    available: bool


class AIImageManifest(BaseModel):
    video_id: str
    images: list[AIImageManifestEntry] = Field(default_factory=list)


class AIInputStatus(BaseModel):
    video_id: str
    status: Literal["processing", "completed", "failed", "partial"]
    total_chunks: int = 0
    artifact_paths: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    started_at: datetime
    completed_at: datetime | None = None
    error: str | None = None
