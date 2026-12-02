"""Versioned Phase 10 input validation and chunk-analysis contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Phase10TranscriptSegment(BaseModel):
    """Timestamped transcript segment from a Phase 9.1 AI input chunk."""

    start: str
    end: str
    text: str


class Phase10ImageReference(BaseModel):
    """Safe local image reference from the Phase 9.1 image manifest."""

    available: bool
    relative_path: str | None = None


class Phase10VisualEvidence(BaseModel):
    """One visual evidence entry in a Phase 9.1 AI input chunk."""

    frame_id: str
    timestamp: str
    ocr_text: str = ""
    image: Phase10ImageReference


class Phase10InputChunk(BaseModel):
    """Validated Phase 9.1 input chunk for future Phase 10 processing."""

    video_id: str
    chunk_id: str
    time_range: str
    transcript: list[Phase10TranscriptSegment] = Field(default_factory=list)
    visual_evidence: list[Phase10VisualEvidence] = Field(default_factory=list)


class Phase10ImageManifestEntry(BaseModel):
    """One entry in the Phase 9.1 image manifest."""

    frame_id: str
    timestamp: str
    relative_path: str
    available: bool


class Phase10ImageManifest(BaseModel):
    """Validated Phase 9.1 image manifest."""

    video_id: str
    images: list[Phase10ImageManifestEntry] = Field(default_factory=list)


class Phase10InputValidation(BaseModel):
    """Result of validating one Phase 9.1 package for Phase 10."""

    schema_version: Literal["10.1"] = "10.1"
    video_id: str
    chunk_count: int = Field(ge=0)
    total_frames: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
    chunks: list[Phase10InputChunk] = Field(default_factory=list)
    manifest: Phase10ImageManifest


class Phase10SourceTimestamp(BaseModel):
    """Source traceability reference for one model finding."""

    transcript_segment_ids: list[str] = Field(default_factory=list)
    frame_ids: list[str] = Field(default_factory=list)
    timestamp_range: str | None = None


class Phase10Concept(BaseModel):
    """Structured concept entry that is compatible with strict JSON output."""

    model_config = {"extra": "allow"}

    name: str
    definition: str
    technical_details: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)


class Phase10LectureEvidence(BaseModel):
    """One traceable claim grounded in lecture evidence."""

    model_config = {"extra": "allow"}

    claim: str
    frame_ids: list[str] = Field(default_factory=list)
    transcript_segment_ids: list[str] = Field(default_factory=list)
    timestamp_range: str | None = None


class Phase10SupplementaryExplanation(BaseModel):
    """Model-added explanation, explicitly separate from lecture evidence."""

    model_config = {"extra": "allow"}

    topic: str
    explanation: str
    relevance: str = ""


class Phase10VisualAnalysis(BaseModel):
    """Description of one visual source frame."""

    model_config = {"extra": "allow"}

    frame_id: str
    observation: str
    timestamp: str | None = None
    diagram_elements: list[str] = Field(default_factory=list)


class Phase10Relationship(BaseModel):
    """A relationship between lecture concepts."""

    model_config = {"extra": "allow"}

    source_concept: str
    target_concept: str
    relationship: str
    timestamp_range: str | None = None


class Phase10ChunkAnalysis(BaseModel):
    """Versioned logical chunk-analysis result."""

    schema_version: Literal["10.5"] = "10.5"
    video_id: str
    chunk_id: str
    time_range: str
    topics: list[str] = Field(default_factory=list)
    concepts: list[Phase10Concept] = Field(default_factory=list)
    lecture_evidence: list[Phase10LectureEvidence] = Field(default_factory=list)
    supplementary_explanation: list[Phase10SupplementaryExplanation] = Field(default_factory=list)
    technical_explanations: list[str] = Field(default_factory=list)
    examples_and_code: list[str] = Field(default_factory=list)
    visual_analysis: list[Phase10VisualAnalysis] = Field(default_factory=list)
    relationships: list[Phase10Relationship] = Field(default_factory=list)
    tradeoffs_and_best_practices: list[str] = Field(default_factory=list)
    timestamps_and_sources: list[Phase10SourceTimestamp] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    revision_questions: list[str] = Field(default_factory=list)


class Phase10ResolvedImage(BaseModel):
    """Resolved local image metadata for one chunk frame."""

    video_id: str
    chunk_id: str
    frame_id: str
    frame_timestamp: str
    resolved_local_path: str | None = None
    relative_path: str | None = None
    image_format: str | None = None
    file_size_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    validation_status: Literal["resolved", "missing", "unsafe", "unsupported", "corrupted", "empty", "read_error"]
    warning_code: str | None = None
    warning_message: str | None = None


class Phase10ChunkResolvedImages(BaseModel):
    """Resolved image set for one validated Phase 10 chunk."""

    video_id: str
    chunk_id: str
    time_range: str
    images: list[Phase10ResolvedImage] = Field(default_factory=list)


class Phase10ResolvedImageManifest(BaseModel):
    """All resolved image outcomes for a video, grouped by chunk."""

    schema_version: Literal["10.3"] = "10.3"
    video_id: str
    successfully_resolved: int = Field(ge=0)
    missing: int = Field(ge=0)
    invalid: int = Field(ge=0)
    chunks: list[Phase10ChunkResolvedImages] = Field(default_factory=list)


class Phase10RequestMetadata(BaseModel):
    """Metadata for one prepared Phase 10.4 multimodal request batch."""

    video_id: str
    chunk_id: str
    batch_index: int = Field(ge=1)
    model: str
    transcript_time_range: str
    frame_ids: list[str] = Field(default_factory=list)
    frame_timestamps: list[str] = Field(default_factory=list)
    image_count: int = Field(ge=0)
    image_detail: Literal["auto", "low", "high", "original"]
    prompt_template_version: str


class Phase10PreparedRequest(BaseModel):
    """Serializable metadata plus SDK-compatible in-memory request input."""

    metadata: Phase10RequestMetadata
    input_items: list[dict] = Field(default_factory=list, exclude=True)


class Phase10RequestPreview(BaseModel):
    """Dry-run view that never exposes base64 image payloads."""

    video_id: str
    chunk_id: str
    batch_index: int
    model: str
    transcript_time_range: str
    frame_ids: list[str] = Field(default_factory=list)
    frame_timestamps: list[str] = Field(default_factory=list)
    image_count: int
    image_detail: str
    prompt_template_version: str
    transcript_segment_count: int
    ocr_frame_count: int


class Phase10BatchStatus(BaseModel):
    """Persisted status for one prepared multimodal request batch."""

    batch_index: int = Field(ge=1)
    status: Literal["pending", "processing", "completed", "failed"]
    frame_ids: list[str] = Field(default_factory=list)
    retry_count: int = Field(default=0, ge=0)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    last_attempt_at: datetime | None = None
    error_category: str | None = None
    error_message: str | None = None


class Phase10ChunkStatus(BaseModel):
    """Persisted status for one chunk and its request batches."""

    chunk_id: str
    status: Literal["pending", "processing", "completed", "partially_completed", "failed"]
    total_batches: int = Field(default=0, ge=0)
    successful_batches: int = Field(default=0, ge=0)
    failed_batches: int = Field(default=0, ge=0)
    retry_count: int = Field(default=0, ge=0)
    batches: list[Phase10BatchStatus] = Field(default_factory=list)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    last_attempt_at: datetime | None = None
    error_category: str | None = None
    error_message: str | None = None


class Phase10AnalysisStatus(BaseModel):
    """Overall Phase 10.5/10.6 processing status."""

    video_id: str
    status: Literal["pending", "processing", "completed", "partially_completed", "failed"]
    total_chunks: int = Field(default=0, ge=0)
    completed_chunks: int = Field(default=0, ge=0)
    partially_completed_chunks: int = Field(default=0, ge=0)
    failed_chunks: int = Field(default=0, ge=0)
    pending_chunks: int = Field(default=0, ge=0)
    total_batches: int = Field(default=0, ge=0)
    successful_batches: int = Field(default=0, ge=0)
    failed_batches: int = Field(default=0, ge=0)
    total_api_requests: int = Field(default=0, ge=0)
    chunks: list[Phase10ChunkStatus] = Field(default_factory=list)
    usage: dict = Field(default_factory=dict)
    started_at: datetime | None = None
    completed_at: datetime | None = None


class OpenAIUsageMetadata(BaseModel):
    """SDK-returned usage values without invented cost or estimates."""

    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    input_cached_tokens: int | None = None
    output_reasoning_tokens: int | None = None
    duration_seconds: float | None = None
    request_id: str | None = None
    raw_usage: dict | None = None
