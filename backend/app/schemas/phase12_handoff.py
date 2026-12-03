"""API contracts for the Phase 12 Claude handoff."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class Phase12FileMetadata(BaseModel):
    file_name: Literal["lecture_context.md", "claude_prompt.md"]
    character_count: int = Field(ge=0)
    approximate_token_count: int = Field(ge=0)
    byte_count: int = Field(ge=0)


class Phase12SizeSummary(BaseModel):
    lecture_context: Phase12FileMetadata
    claude_prompt: Phase12FileMetadata
    combined_character_count: int = Field(ge=0)
    combined_approximate_token_count: int = Field(ge=0)
    token_estimation_method: Literal["characters_divided_by_four"] = (
        "characters_divided_by_four"
    )


class Phase12PreflightResponse(BaseModel):
    video_id: str
    ready: bool
    synthesis_available: bool
    synthesis_schema_version: str | None = None
    synthesis_generation: int | None = None
    existing_handoff_available: bool
    existing_generation: int | None = None
    warning: str | None = None


class Phase12HandoffStatus(BaseModel):
    video_id: str
    status: Literal["not_generated", "generating", "completed", "failed"]
    job_id: str | None = None
    generation: int = Field(default=0, ge=0)
    last_successful_generation: int = Field(default=0, ge=0)
    source_synthesis_generation: int | None = None
    files: dict[str, Phase12FileMetadata] = Field(default_factory=dict)
    size_summary: Phase12SizeSummary | None = None
    generated_at: datetime | None = None
    updated_at: datetime | None = None
    last_error: str | None = None
