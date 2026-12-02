"""API response models for Phase 10.7 backend integration."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.openai_phase10 import Phase10ChunkAnalysis


class Phase10PreflightResponse(BaseModel):
    video_id: str
    phase9_1_available: bool
    phase9_1_status: Literal["available", "missing", "invalid"]
    total_chunks: int = Field(ge=0)
    total_available_images: int = Field(ge=0)
    planned_request_batches: int = Field(ge=0)
    configured_model: str
    image_batch_size: int = Field(ge=1)
    image_detail: str
    already_completed_chunks: int = Field(ge=0)
    pending_chunks: int = Field(ge=0)
    failed_chunks: int = Field(ge=0)
    api_key_configured: bool
    existing_job_status: str | None = None


class Phase10JobStatusResponse(BaseModel):
    job_id: str
    video_id: str
    status: Literal["pending", "processing", "completed", "partially_completed", "failed"]
    total_chunks: int = Field(ge=0)
    completed_chunks: int = Field(ge=0)
    partially_completed_chunks: int = Field(ge=0)
    failed_chunks: int = Field(ge=0)
    pending_chunks: int = Field(ge=0)
    total_batches: int = Field(ge=0)
    completed_batches: int = Field(ge=0)
    failed_batches: int = Field(ge=0)
    progress_percentage: float = Field(ge=0, le=100)
    current_processing: dict | None = None
    started_at: datetime | None = None
    last_updated_at: datetime | None = None
    completed_at: datetime | None = None
    latest_error: str | None = None
    latest_warning: str | None = None


class Phase10ChunkStatusResponse(BaseModel):
    chunk_id: str
    time_range: str
    status: Literal["pending", "processing", "completed", "partially_completed", "failed"]
    total_batches: int = Field(ge=0)
    completed_batches: int = Field(ge=0)
    failed_batches: int = Field(ge=0)
    retry_count: int = Field(ge=0)
    last_error: str | None = None
    analysis_artifact_available: bool


class Phase10UsageResponse(BaseModel):
    video_id: str
    model: str | None = None
    total_api_requests: int = Field(ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    image_count: int = Field(ge=0)
    completed_chunks: int = Field(ge=0)
    processing_duration_seconds: float | None = None
    per_chunk_usage: dict[str, dict] = Field(default_factory=dict)


class Phase10ChunkAnalysisResponse(Phase10ChunkAnalysis):
    """Sanitized completed chunk analysis artifact."""
