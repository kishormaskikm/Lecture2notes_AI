"""Versioned contracts for lecture-level Phase 11 synthesis."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Phase11SynthesisRequest(BaseModel):
    allow_partial: bool = False


class Phase11SourceReference(BaseModel):
    chunk_id: str
    timestamps: list[str] = Field(default_factory=list)
    frame_ids: list[str] = Field(default_factory=list)


class Phase11SupplementaryExplanation(BaseModel):
    topic: str
    explanation: str
    relevance: str
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11Topic(BaseModel):
    title: str
    summary: str
    order: int
    parent_topic: str | None = None
    source_chunk_ids: list[str] = Field(default_factory=list)


class Phase11Concept(BaseModel):
    name: str
    definition: str
    detailed_explanation: str
    technical_internals: list[str] = Field(default_factory=list)
    examples_and_code: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    tradeoffs_and_limitations: list[str] = Field(default_factory=list)
    best_practices: list[str] = Field(default_factory=list)
    related_concepts: list[str] = Field(default_factory=list)
    instructor_evidence: list[Phase11SourceReference] = Field(default_factory=list)
    supplementary_explanations: list[Phase11SupplementaryExplanation] = Field(default_factory=list)
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11Relationship(BaseModel):
    source_concept: str
    target_concept: str
    relationship: str
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11ArchitectureFlow(BaseModel):
    title: str
    description: str
    steps: list[str] = Field(default_factory=list)
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11InstructorDiagram(BaseModel):
    title: str
    description: str
    components: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)
    flow_direction: str = ""
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11RecommendedDiagram(BaseModel):
    classification: Literal["ai_recommended_improvement"] = "ai_recommended_improvement"
    title: str
    purpose: str
    description: str
    rationale: str
    components: list[str] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)
    based_on_sources: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11UseCase(BaseModel):
    title: str
    description: str
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11Tradeoff(BaseModel):
    topic: str
    advantages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11BestPractice(BaseModel):
    practice: str
    rationale: str
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11QuestionAnswer(BaseModel):
    question: str
    answer: str
    supplementary: bool
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11SourceIndexEntry(BaseModel):
    chunk_id: str
    time_range: str
    topics: list[str] = Field(default_factory=list)
    frame_ids: list[str] = Field(default_factory=list)


class Phase11Uncertainty(BaseModel):
    category: Literal["uncertainty", "contradiction", "evidence_gap"]
    description: str
    source_refs: list[Phase11SourceReference] = Field(default_factory=list)


class Phase11SynthesisContent(BaseModel):
    """Structured content produced by OpenAI and validated locally."""

    overview: str
    topic_hierarchy: list[Phase11Topic] = Field(default_factory=list)
    ordered_outline: list[str] = Field(default_factory=list)
    concepts: list[Phase11Concept] = Field(default_factory=list)
    architecture_and_data_flows: list[Phase11ArchitectureFlow] = Field(default_factory=list)
    relationships: list[Phase11Relationship] = Field(default_factory=list)
    original_instructor_diagrams: list[Phase11InstructorDiagram] = Field(default_factory=list)
    recommended_improved_diagrams: list[Phase11RecommendedDiagram] = Field(default_factory=list)
    practical_use_cases: list[Phase11UseCase] = Field(default_factory=list)
    tradeoffs_and_limitations: list[Phase11Tradeoff] = Field(default_factory=list)
    best_practices: list[Phase11BestPractice] = Field(default_factory=list)
    key_takeaways: list[str] = Field(default_factory=list)
    interview_questions_and_answers: list[Phase11QuestionAnswer] = Field(default_factory=list)
    revision_questions: list[str] = Field(default_factory=list)
    source_index: list[Phase11SourceIndexEntry] = Field(default_factory=list)
    uncertainties_and_evidence_gaps: list[Phase11Uncertainty] = Field(default_factory=list)
    supplementary_explanations: list[Phase11SupplementaryExplanation] = Field(default_factory=list)


class Phase11Usage(BaseModel):
    model: str
    api_requests: int = Field(ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_input_tokens: int = Field(ge=0)
    duration_seconds: float | None = None


class Phase11SynthesisArtifact(BaseModel):
    schema_version: Literal["11.0"] = "11.0"
    video_id: str
    generation: int = Field(ge=1)
    generated_at: datetime
    status: Literal["completed", "partial"]
    evidence_completeness: Literal["complete", "partial"]
    source_chunk_ids: list[str] = Field(default_factory=list)
    incomplete_chunk_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    usage: Phase11Usage
    content: Phase11SynthesisContent


class Phase11PreflightResponse(BaseModel):
    video_id: str
    ready: bool
    allow_partial: bool
    phase9_available: bool
    phase91_available: bool
    evidence_completeness: Literal["complete", "partial", "unavailable"]
    expected_chunks: int = Field(ge=0)
    usable_chunks: int = Field(ge=0)
    missing_chunk_ids: list[str] = Field(default_factory=list)
    failed_chunk_ids: list[str] = Field(default_factory=list)
    incomplete_chunk_ids: list[str] = Field(default_factory=list)
    invalid_chunk_ids: list[str] = Field(default_factory=list)
    source_reference_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    estimated_input_tokens: int = Field(ge=0)
    input_token_budget: int = Field(gt=0)
    planned_strategy: Literal["single_request", "hierarchical", "blocked"]
    existing_synthesis_status: str | None = None
    existing_synthesis_available: bool


class Phase11SynthesisStatus(BaseModel):
    job_id: str
    video_id: str
    status: Literal["pending", "processing", "completed", "partial", "failed"]
    allow_partial: bool
    current_stage: str | None = None
    completed_stages: int = Field(default=0, ge=0)
    total_stages: int | None = Field(default=None, ge=0)
    source_chunk_ids: list[str] = Field(default_factory=list)
    incomplete_chunk_ids: list[str] = Field(default_factory=list)
    model: str
    estimated_input_tokens: int = Field(default=0, ge=0)
    api_requests: int = Field(default=0, ge=0)
    artifact_available: bool = False
    generation: int = Field(default=0, ge=0)
    started_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    last_successful_generation_at: datetime | None = None
    last_error: str | None = None
    warnings: list[str] = Field(default_factory=list)
