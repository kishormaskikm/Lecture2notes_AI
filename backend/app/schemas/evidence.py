"""Schemas for timestamp-aligned evidence chunks."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class EvidenceTranscriptSegment(BaseModel):
    segment_id: str
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    text: str


class EvidenceFrame(BaseModel):
    frame_id: str
    frame_index: int = Field(ge=1)
    timestamp_seconds: float = Field(ge=0)
    timestamp_formatted: str
    file_path: str
    selection_reason: str | None = None


class EvidenceOCRRegion(BaseModel):
    region_id: str
    text: str
    confidence: float | None = None
    bounding_box: dict[str, int]


class EvidenceOCREntry(BaseModel):
    frame_id: str
    timestamp_seconds: float = Field(ge=0)
    timestamp_formatted: str
    detected_text: str
    text_regions: list[EvidenceOCRRegion] = Field(default_factory=list)


class EvidenceSummary(BaseModel):
    transcript_segment_count: int = 0
    frame_count: int = 0
    ocr_frame_count: int = 0
    ocr_region_count: int = 0


class EvidenceChunk(BaseModel):
    video_id: str
    chunk_id: str
    chunk_index: int = Field(ge=1)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(ge=0)
    start_timestamp: str
    end_timestamp: str
    transcript_segments: list[EvidenceTranscriptSegment] = Field(default_factory=list)
    transcript_text: str = ""
    frames: list[EvidenceFrame] = Field(default_factory=list)
    ocr_evidence: list[EvidenceOCREntry] = Field(default_factory=list)
    evidence_summary: EvidenceSummary


class EvidenceChunkConfiguration(BaseModel):
    chunk_duration_seconds: float = Field(gt=0)
    chunk_overlap_seconds: float = Field(ge=0)


class EvidenceChunkArtifact(BaseModel):
    video_id: str
    status: Literal["pending", "processing", "completed", "failed", "partial"]
    chunking_configuration: EvidenceChunkConfiguration
    total_chunks: int = 0
    total_transcript_segments: int = 0
    total_selected_frames: int = 0
    total_ocr_frames: int = 0
    missing_sources: list[str] = Field(default_factory=list)
    started_at: datetime
    completed_at: datetime | None = None
    chunks: list[EvidenceChunk] = Field(default_factory=list)
    error: str | None = None
