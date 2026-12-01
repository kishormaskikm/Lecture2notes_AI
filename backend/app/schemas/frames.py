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


class SelectedFrame(BaseModel):
    """A representative frame that references an untouched Phase 6 image."""

    video_id: str
    frame_id: str
    frame_index: int = Field(ge=1)
    timestamp_seconds: float = Field(ge=0)
    timestamp_formatted: str
    file_path: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    selection_reason: str
    similarity_score: float | None = Field(default=None, ge=0, le=1)


class SelectedFrameIndex(BaseModel):
    """Structured metadata artifact for deduplicated selected frames."""

    video_id: str
    total_extracted_frames: int = Field(ge=0)
    total_selected_frames: int = Field(ge=0)
    total_skipped_frames: int = Field(ge=0)
    deduplication_method: str
    similarity_threshold: int = Field(ge=0, le=64)
    processing_timestamp: datetime
    frames: list[SelectedFrame] = Field(default_factory=list)


class FrameSelectionStatus(BaseModel):
    """Persisted status and summary for Phase 7 frame selection."""

    video_id: str
    status: Literal["pending", "processing", "completed", "failed"]
    total_extracted_frames: int = 0
    total_selected_frames: int = 0
    total_skipped_frames: int = 0
    deduplication_method: str
    similarity_threshold: int = Field(ge=0, le=64)
    max_selected_frames: int = Field(default=0, ge=0)
    selected_metadata_path: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error: str | None = None


class OCRTextRegion(BaseModel):
    """One detected OCR text region with optional confidence and bounding box."""

    region_id: str
    text: str
    confidence: float | None = Field(default=None, ge=0, le=100)
    bounding_box: dict[str, int]


class FrameOCRResult(BaseModel):
    """OCR result for one representative selected frame."""

    video_id: str
    frame_id: str
    frame_index: int = Field(ge=1)
    timestamp_seconds: float = Field(ge=0)
    timestamp_formatted: str
    image_path: str
    detected_text: str
    text_regions: list[OCRTextRegion] = Field(default_factory=list)
    error: str | None = None


class OCRResult(BaseModel):
    """Consolidated OCR artifact for all selected frames."""

    video_id: str
    status: Literal["processing", "completed", "failed", "partial"]
    ocr_engine: str
    total_frames_processed: int = 0
    total_frames_with_text: int = 0
    total_text_regions: int = 0
    started_at: datetime
    completed_at: datetime | None = None
    frames: list[FrameOCRResult] = Field(default_factory=list)
    error: str | None = None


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
