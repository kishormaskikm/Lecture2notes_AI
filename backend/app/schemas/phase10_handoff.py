"""Contracts for direct Phase 9.1-to-Claude handoff generation."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Phase10LectureTopic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    evidence_classification: Literal["explained", "mentioned", "supplementary"]
    summary: str = Field(min_length=1)
    timestamp_range: str | None
    source_chunk_ids: list[str]
    frame_ids: list[str]


class Phase10LectureConcept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    evidence_classification: Literal["explained", "mentioned", "supplementary"]
    summary: str = Field(min_length=1)
    explanation: str
    technical_details: list[str]
    examples_and_commands: list[str]
    timestamp_range: str | None
    source_chunk_ids: list[str]
    frame_ids: list[str]


class Phase10TraceableNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    details: str = Field(min_length=1)
    timestamp_range: str | None
    source_chunk_ids: list[str]
    frame_ids: list[str]


class Phase10InstructorVisual(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visual_type: Literal[
        "slide",
        "architecture_diagram",
        "flowchart",
        "code_editor",
        "terminal",
        "whiteboard",
        "table",
        "ui",
        "other",
    ]
    evidence_classification: Literal["explained", "mentioned", "uncertain"]
    title: str = Field(min_length=1)
    visible_content: list[str]
    relationships: list[str]
    layout_description: str
    instructional_value: str
    uncertainty: str | None
    duplicate_of: str | None
    timestamps: list[str]
    frame_ids: list[str]
    source_chunk_ids: list[str]


class Phase10LectureAnalysis(BaseModel):
    """Structured, source-traceable result for one complete lecture request."""

    model_config = ConfigDict(extra="forbid")

    main_subject: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    overview: str = Field(min_length=1)
    overview_source_chunk_ids: list[str]
    topics: list[Phase10LectureTopic]
    concepts: list[Phase10LectureConcept]
    architecture_and_data_flows: list[Phase10TraceableNote]
    examples_and_commands: list[Phase10TraceableNote]
    relationships: list[Phase10TraceableNote]
    instructor_visuals: list[Phase10InstructorVisual]
    supplementary_explanations: list[Phase10TraceableNote]
    uncertainties: list[Phase10TraceableNote]


class Phase10ContextMetrics(BaseModel):
    word_count: int = Field(default=0, ge=0)
    character_count: int = Field(default=0, ge=0)
    estimated_claude_text_tokens: int = Field(default=0, ge=0)
    token_estimate_method: Literal["characters_divided_by_four"] = (
        "characters_divided_by_four"
    )
    target_minimum_words: int = Field(default=2000, ge=0)
    target_preferred_maximum_words: int = Field(default=3500, ge=0)


class Phase10VisualMetrics(BaseModel):
    source_image_count: int = Field(default=0, ge=0)
    images_analyzed: int = Field(default=0, ge=0)
    visual_descriptions_generated: int = Field(default=0, ge=0)
    visual_descriptions_retained: int = Field(default=0, ge=0)
    duplicate_visuals_consolidated: int = Field(default=0, ge=0)
    images_attached_to_claude: int = Field(default=0, ge=0)


class Phase10EvidenceMetrics(BaseModel):
    explained_topics: int = Field(default=0, ge=0)
    mentioned_topics: int = Field(default=0, ge=0)
    supplementary_topics: int = Field(default=0, ge=0)


class Phase10OptimizationMetrics(BaseModel):
    redundancy_removed: bool = False
    text_only_handoff: bool = False
    word_target_met: bool = False


class Phase10HandoffPreflight(BaseModel):
    video_id: str
    ready: bool
    source_status: str | None = None
    chunk_count: int = Field(default=0, ge=0)
    transcript_segment_count: int = Field(default=0, ge=0)
    transcript_character_count: int = Field(default=0, ge=0)
    ocr_character_count: int = Field(default=0, ge=0)
    unique_frame_count: int = Field(default=0, ge=0)
    source_image_count: int = Field(default=0, ge=0)
    resolved_image_count: int = Field(default=0, ge=0)
    missing_image_count: int = Field(default=0, ge=0)
    invalid_image_count: int = Field(default=0, ge=0)
    model: str
    image_detail: str
    estimated_input_tokens: int = Field(default=0, ge=0)
    input_token_budget: int = Field(gt=0)
    previous_context_word_count: int | None = Field(default=None, ge=0)
    previous_context_claude_tokens: int | None = Field(default=None, ge=0)
    planned_strategy: Literal["single_request"] = "single_request"
    api_key_configured: bool
    existing_handoff_available: bool
    blockers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Phase10HandoffUsage(BaseModel):
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    input_cached_tokens: int | None = None
    output_reasoning_tokens: int | None = None
    duration_seconds: float | None = None
    request_id: str | None = None


class Phase10HandoffStatus(BaseModel):
    schema_version: Literal["10.0-simplified", "10.1-optimized"] = (
        "10.1-optimized"
    )
    video_id: str
    status: Literal["not_generated", "processing", "completed", "failed"]
    job_id: str | None = None
    generation: int = Field(default=0, ge=0)
    last_successful_generation: int = Field(default=0, ge=0)
    model: str | None = None
    prompt_template_version: str | None = None
    estimated_input_tokens: int = Field(default=0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    api_requests: int = Field(default=0, ge=0)
    image_count: int = Field(default=0, ge=0)
    source_chunk_ids: list[str] = Field(default_factory=list)
    frame_ids: list[str] = Field(default_factory=list)
    usage: Phase10HandoffUsage | None = None
    context_metrics: Phase10ContextMetrics = Field(
        default_factory=Phase10ContextMetrics
    )
    visual_metrics: Phase10VisualMetrics = Field(
        default_factory=Phase10VisualMetrics
    )
    evidence_metrics: Phase10EvidenceMetrics = Field(
        default_factory=Phase10EvidenceMetrics
    )
    optimization: Phase10OptimizationMetrics = Field(
        default_factory=Phase10OptimizationMetrics
    )
    artifact_available: bool = False
    started_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    last_successful_generation_at: datetime | None = None
    last_error: str | None = None
    warnings: list[str] = Field(default_factory=list)
