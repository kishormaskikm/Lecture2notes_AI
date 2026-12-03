"""Gather, validate, synthesize, and persist Phase 11 lecture artifacts."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings
from app.domain.exceptions import (
    ConflictError,
    DomainException,
    EvidenceAlignmentError,
    NotFoundError,
    OpenAIAuthenticationError,
    ValidationError,
)
from app.integrations.openai.client import OpenAIService
from app.schemas.evidence import EvidenceChunkArtifact
from app.schemas.openai_phase10 import (
    Phase10AnalysisStatus,
    Phase10ChunkAnalysis,
    Phase10InputChunk,
    OpenAIUsageMetadata,
)
from app.schemas.phase11 import (
    Phase11PreflightResponse,
    Phase11SourceIndexEntry,
    Phase11SynthesisArtifact,
    Phase11SynthesisContent,
    Phase11SynthesisStatus,
    Phase11SourceReference,
    Phase11Uncertainty,
    Phase11Usage,
)
from app.services.openai_input import Phase10InputValidator
from app.services.openai_schema import normalize_strict_json_schema

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "11.0"
_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_FRAME_ID_RE = re.compile(r"^F-[0-9]{6}$")
_TIMESTAMP_RE = re.compile(r"^\d{2,}:[0-5]\d:[0-5]\d(?:\.\d+)?$")

_INSTRUCTIONS = """
Create a detailed, coherent lecture-level study synthesis from the supplied
Phase 10 chunk analyses. Consolidate repeated explanations caused by overlap,
but retain every unique technical detail, example, command, caveat, and
instructor explanation. Organize a logical topic hierarchy and explain concept
dependencies and chronology where supported. Do not merely concatenate inputs.

Use only the supplied evidence for claims about what the instructor said or
showed. Keep any additional teaching explanation clearly marked as
supplementary AI explanation. Preserve contradictions, uncertainty, and
incomplete explanations; do not resolve them by guessing. Cite important
claims with source chunk IDs and available timestamps/frame IDs. Do not invent
timestamps, frame IDs, diagram labels, or visual relationships.

Put instructor-provided diagrams only in original_instructor_diagrams and
preserve their observed labels, components, relationships, and flow. Put
additional educational diagrams only in recommended_improved_diagrams and
clearly classify them as AI-recommended improvements. Recommend only diagrams
with genuine educational value.

Include technical internals, examples/code/commands, architecture/data flows,
use cases, trade-offs, limitations, best practices, takeaways, supplementary
interview Q&A, revision questions, a source index, and uncertainty/evidence
gaps wherever the evidence supports them. A question or explanation created
for study should be marked supplementary. Keep detail rather than shortening
the lecture into a superficial summary.

For intermediate stages, consolidate only the supplied group while preserving
all source references and details that can be represented in the output
schema. The final stage will combine those intermediate syntheses.
""".strip()


@dataclass
class _GatheredInput:
    video_id: str
    expected_chunks: list[Phase10InputChunk] = field(default_factory=list)
    analyses: list[Phase10ChunkAnalysis] = field(default_factory=list)
    missing_chunk_ids: list[str] = field(default_factory=list)
    failed_chunk_ids: list[str] = field(default_factory=list)
    incomplete_chunk_ids: list[str] = field(default_factory=list)
    invalid_chunk_ids: list[str] = field(default_factory=list)
    source_reference_errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    frames_by_chunk: dict[str, set[str]] = field(default_factory=dict)
    time_ranges_by_chunk: dict[str, str] = field(default_factory=dict)
    transcript_segments_by_chunk: dict[str, list[tuple[str, float, float]]] = field(
        default_factory=dict
    )
    phase9_available: bool = False
    phase9_complete: bool = False
    phase91_available: bool = False
    phase10_status: Phase10AnalysisStatus | None = None

    @property
    def expected_ids(self) -> list[str]:
        return [chunk.chunk_id for chunk in self.expected_chunks]

    @property
    def usable_ids(self) -> list[str]:
        return [analysis.chunk_id for analysis in self.analyses]

    @property
    def evidence_completeness(self) -> str:
        if not self.phase9_available or not self.phase91_available or not self.expected_chunks:
            return "unavailable"
        if (
            not self.phase9_complete
            or self.missing_chunk_ids
            or self.failed_chunk_ids
            or self.incomplete_chunk_ids
            or self.invalid_chunk_ids
            or self.source_reference_errors
            or self.usable_ids != self.expected_ids
        ):
            return "partial"
        return "complete"

    def can_synthesize(self, allow_partial: bool) -> bool:
        if not self.analyses:
            return False
        return self.evidence_completeness == "complete" or allow_partial


class Phase11SynthesisService:
    """Build Phase 11 synthesis without modifying source or Phase 10 artifacts."""

    def __init__(
        self,
        settings: Settings,
        openai_service: OpenAIService | None = None,
        validator: Phase10InputValidator | None = None,
    ) -> None:
        self._settings = settings
        self._openai = openai_service
        self._validator = validator or Phase10InputValidator(settings)

    def synthesis_directory(self, video_id: str) -> Path:
        self._validate_video_id(video_id)
        return self._validator.video_directory(video_id) / "phase11_synthesis"

    async def preflight(
        self,
        video_id: str,
        allow_partial: bool = False,
    ) -> Phase11PreflightResponse:
        """Validate all persisted evidence without making an OpenAI request."""
        gathered = await self._gather(video_id)
        estimate = self._estimate_items(self._analysis_items(gathered), "final")
        ready = gathered.can_synthesize(allow_partial)
        existing_status = self.load_status(video_id)
        artifact_available = self.load_artifact(video_id) is not None
        strategy = (
            "blocked"
            if not ready
            else "single_request"
            if estimate <= self._settings.openai_synthesis_input_token_budget
            else "hierarchical"
        )
        return Phase11PreflightResponse(
            video_id=video_id,
            ready=ready,
            allow_partial=allow_partial,
            phase9_available=gathered.phase9_available,
            phase91_available=gathered.phase91_available,
            evidence_completeness=gathered.evidence_completeness,
            expected_chunks=len(gathered.expected_chunks),
            usable_chunks=len(gathered.analyses),
            missing_chunk_ids=gathered.missing_chunk_ids,
            failed_chunk_ids=gathered.failed_chunk_ids,
            incomplete_chunk_ids=gathered.incomplete_chunk_ids,
            invalid_chunk_ids=gathered.invalid_chunk_ids,
            source_reference_errors=gathered.source_reference_errors,
            warnings=gathered.warnings,
            estimated_input_tokens=estimate,
            input_token_budget=self._settings.openai_synthesis_input_token_budget,
            planned_strategy=strategy,
            existing_synthesis_status=existing_status.status if existing_status else None,
            existing_synthesis_available=artifact_available,
        )

    def begin(
        self,
        video_id: str,
        preflight: Phase11PreflightResponse,
        allow_partial: bool,
        regenerate: bool = False,
    ) -> Phase11SynthesisStatus:
        """Persist a running status and acquire a cross-process per-video lock."""
        self._validate_video_id(video_id)
        if not self._settings.openai_api_key.strip():
            raise OpenAIAuthenticationError("OPENAI_API_KEY is not configured.")
        if not preflight.ready:
            raise ValidationError(
                "Phase 11 preflight is not ready. Resolve the reported evidence gaps "
                "or explicitly request partial synthesis."
            )
        if preflight.video_id != video_id or preflight.allow_partial != allow_partial:
            raise ValidationError("The Phase 11 preflight does not match this request.")

        previous_artifact = self.load_artifact(video_id)
        if previous_artifact is not None and not regenerate:
            raise ConflictError("A valid synthesis already exists; use regeneration.")

        directory = self.synthesis_directory(video_id)
        directory.mkdir(parents=True, exist_ok=True)
        job_id = f"phase11:{video_id}:{uuid4().hex}"
        lock_path = self._lock_path(video_id)
        self._acquire_lock(lock_path, job_id)

        generation = (previous_artifact.generation + 1) if previous_artifact else 1
        now = self._now()
        status = Phase11SynthesisStatus(
            job_id=job_id,
            video_id=video_id,
            status="processing",
            allow_partial=allow_partial,
            current_stage="validating_sources",
            source_chunk_ids=[],
            incomplete_chunk_ids=[],
            model=self._settings.openai_model,
            generation=generation,
            artifact_available=previous_artifact is not None,
            last_successful_generation_at=(
                previous_artifact.generated_at if previous_artifact else None
            ),
            started_at=now,
            updated_at=now,
        )
        try:
            self._write_json(directory / "synthesis_status.json", status.model_dump(mode="json"))
        except Exception:
            self._release_lock(lock_path, job_id)
            raise
        return status

    def release_begin(self, status: Phase11SynthesisStatus) -> None:
        """Release a newly acquired job lock if background scheduling fails."""
        status.status = "failed"
        status.current_stage = None
        status.completed_at = self._now()
        status.updated_at = status.completed_at
        status.last_error = "The background synthesis job could not be scheduled."
        self._save_status(status)
        self._release_lock(self._lock_path(status.video_id), status.job_id)

    async def run(self, video_id: str, allow_partial: bool) -> Phase11SynthesisStatus:
        """Run synthesis in the background and persist success or sanitized failure."""
        self._validate_video_id(video_id)
        status = self.load_status(video_id)
        if status is None or status.status != "processing":
            raise ConflictError("No active Phase 11 synthesis job is available.")
        lock_path = self._lock_path(video_id)
        try:
            gathered = await self._gather(video_id)
            if not gathered.can_synthesize(allow_partial):
                raise ValidationError(
                    "Phase 11 evidence became incomplete after preflight; synthesis was not run."
                )
            status.source_chunk_ids = gathered.usable_ids
            status.incomplete_chunk_ids = self._incomplete_ids(gathered)
            status.warnings = self._public_warnings(gathered)
            status.estimated_input_tokens = self._estimate_items(
                self._analysis_items(gathered), "final"
            )
            status.current_stage = "synthesizing"
            self._save_status(status)

            if self._openai is None:
                self._openai = OpenAIService(self._settings)
            started = time.perf_counter()
            content, usage_entries, request_estimates = await self._synthesize(
                gathered,
                status,
            )
            status.estimated_input_tokens = sum(request_estimates)
            duration = time.perf_counter() - started

            self._validate_content_sources(content, gathered)
            content.source_index = self._build_source_index(gathered)
            self._add_incomplete_evidence_notice(content, gathered)
            self._validate_content_sources(content, gathered)

            now = self._now()
            usage = self._usage_summary(usage_entries, request_estimates, duration)
            artifact = Phase11SynthesisArtifact(
                video_id=video_id,
                generation=status.generation,
                generated_at=now,
                status="partial" if gathered.evidence_completeness != "complete" else "completed",
                evidence_completeness=(
                    "partial" if gathered.evidence_completeness != "complete" else "complete"
                ),
                source_chunk_ids=gathered.usable_ids,
                incomplete_chunk_ids=self._incomplete_ids(gathered),
                warnings=self._public_warnings(gathered),
                usage=usage,
                content=content,
            )
            # Validate the exact object that is about to become canonical.
            artifact = Phase11SynthesisArtifact.model_validate(artifact.model_dump(mode="python"))
            directory = self.synthesis_directory(video_id)
            self._write_json(directory / "lecture_synthesis.json", artifact.model_dump(mode="json"))
            self._write_json(
                directory / "synthesis_manifest.json",
                {
                    "schema_version": SCHEMA_VERSION,
                    "video_id": video_id,
                    "generation": artifact.generation,
                    "status": artifact.status,
                    "evidence_completeness": artifact.evidence_completeness,
                    "source_chunk_ids": artifact.source_chunk_ids,
                    "incomplete_chunk_ids": artifact.incomplete_chunk_ids,
                    "generated_at": artifact.generated_at.isoformat(),
                    "model": usage.model,
                    "usage": usage.model_dump(mode="json"),
                    "synthesis_artifact": "lecture_synthesis.json",
                },
            )
            status.status = "partial" if artifact.status == "partial" else "completed"
            status.current_stage = None
            status.total_stages = max(status.completed_stages, 1)
            status.completed_stages = status.total_stages
            status.api_requests = usage.api_requests
            status.artifact_available = True
            status.completed_at = now
            status.updated_at = now
            status.last_successful_generation_at = now
            status.last_error = None
            self._save_status(status)
            return status
        except asyncio.CancelledError:
            status.status = "failed"
            status.current_stage = None
            status.last_error = "Synthesis was interrupted before completion."
            status.updated_at = self._now()
            status.completed_at = status.updated_at
            try:
                self._save_status(status)
            except OSError:
                logger.exception(
                    "Could not persist interrupted Phase 11 status for video %s",
                    video_id,
                )
            raise
        except DomainException as exc:
            status.status = "failed"
            status.current_stage = None
            status.last_error = str(exc)
            status.updated_at = self._now()
            status.completed_at = status.updated_at
            status.artifact_available = self.load_artifact(video_id) is not None
            self._save_status(status)
            return status
        except Exception:
            logger.exception("Phase 11 synthesis failed for video %s", video_id)
            status.status = "failed"
            status.current_stage = None
            status.last_error = "Synthesis failed. Check the server logs for details."
            status.updated_at = self._now()
            status.completed_at = status.updated_at
            status.artifact_available = self.load_artifact(video_id) is not None
            self._save_status(status)
            return status
        finally:
            self._release_lock(lock_path, status.job_id)

    def load_status(self, video_id: str) -> Phase11SynthesisStatus | None:
        path = self.synthesis_directory(video_id) / "synthesis_status.json"
        payload = self._load_json(path)
        if payload is None:
            return None
        try:
            status = Phase11SynthesisStatus.model_validate(payload)
        except PydanticValidationError:
            return None
        if status.status != "processing":
            return status

        lock_path = self._lock_path(video_id)
        lock_payload = self._load_json(lock_path)
        pid = lock_payload.get("pid") if lock_payload else None
        if isinstance(pid, int) and self._process_is_running(pid):
            return status

        status.status = "failed"
        status.current_stage = None
        status.updated_at = self._now()
        status.last_error = "Synthesis was interrupted before completion."
        status.artifact_available = self.load_artifact(video_id) is not None
        if lock_path.is_file():
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
        self._save_status(status)
        return status

    def load_artifact(self, video_id: str) -> Phase11SynthesisArtifact | None:
        path = self.synthesis_directory(video_id) / "lecture_synthesis.json"
        payload = self._load_json(path)
        if payload is None or payload.get("schema_version") != SCHEMA_VERSION:
            return None
        try:
            artifact = Phase11SynthesisArtifact.model_validate(payload)
        except PydanticValidationError:
            return None
        if artifact.video_id != video_id or artifact.schema_version != SCHEMA_VERSION:
            return None
        return artifact

    async def _gather(self, video_id: str) -> _GatheredInput:
        self._validate_video_id(video_id)
        result = _GatheredInput(video_id=video_id)
        video_directory = self._validator.video_directory(video_id)
        if not video_directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        evidence_payload = self._load_json(video_directory / "evidence_chunks.json")
        try:
            evidence = EvidenceChunkArtifact.model_validate(evidence_payload)
        except (PydanticValidationError, TypeError):
            result.warnings.append("Required Phase 9 evidence is missing or invalid.")
            return result
        if evidence.video_id != video_id:
            result.warnings.append("Phase 9 evidence video identity does not match.")
            return result
        result.phase9_available = True
        result.phase9_complete = (
            evidence.status == "completed"
            and evidence.total_chunks == len(evidence.chunks)
        )
        if not result.phase9_complete:
            result.warnings.append(
                f"Phase 9 evidence is not complete (status: {evidence.status})."
            )

        try:
            validated = await self._validator.validate(video_id)
        except EvidenceAlignmentError as exc:
            result.warnings.append(f"Phase 9.1 inputs are unavailable: {str(exc)}")
            return result
        result.expected_chunks = sorted(
            validated.chunks,
            key=lambda chunk: (self._range_start(chunk.time_range), chunk.chunk_id),
        )
        result.phase91_available = bool(result.expected_chunks)
        if not result.phase91_available:
            result.warnings.append("Phase 9.1 contains no usable chunks.")
            return result

        source_chunks = {chunk.chunk_id: chunk for chunk in evidence.chunks}
        source_ids = [chunk.chunk_id for chunk in evidence.chunks]
        if (
            len(source_ids) != len(set(source_ids))
            or set(source_chunks) != {chunk.chunk_id for chunk in result.expected_chunks}
        ):
            result.source_reference_errors.append(
                "Phase 9 source chunk set does not match the Phase 9.1 source set."
            )
        for expected in result.expected_chunks:
            source = source_chunks.get(expected.chunk_id)
            if source is None:
                result.invalid_chunk_ids.append(expected.chunk_id)
                result.source_reference_errors.append(
                    f"{expected.chunk_id}: source chunk is missing from Phase 9."
                )
                continue
            if source.video_id != video_id:
                result.invalid_chunk_ids.append(expected.chunk_id)
                result.source_reference_errors.append(
                    f"{expected.chunk_id}: source chunk video identity is inconsistent."
                )
                continue
            expected_bounds = self._parse_time_range(expected.time_range)
            source_bounds = (source.start_seconds, source.end_seconds)
            if (
                expected_bounds is None
                or abs(expected_bounds[0] - source_bounds[0]) > 0.01
                or abs(expected_bounds[1] - source_bounds[1]) > 0.01
            ):
                result.invalid_chunk_ids.append(expected.chunk_id)
                result.source_reference_errors.append(
                    f"{expected.chunk_id}: Phase 9 and Phase 9.1 time ranges disagree."
                )
                continue
            result.time_ranges_by_chunk[expected.chunk_id] = expected.time_range
            source_frame_ids = {frame.frame_id for frame in source.frames}
            ai_frame_ids = {item.frame_id for item in expected.visual_evidence}
            if (
                any(not _FRAME_ID_RE.fullmatch(frame_id) for frame_id in ai_frame_ids)
                or not ai_frame_ids.issubset(source_frame_ids)
            ):
                result.invalid_chunk_ids.append(expected.chunk_id)
                result.source_reference_errors.append(
                    f"{expected.chunk_id}: Phase 9.1 references an unavailable source frame."
                )
                continue
            result.frames_by_chunk[expected.chunk_id] = ai_frame_ids
            result.transcript_segments_by_chunk[expected.chunk_id] = [
                (segment.segment_id, segment.start_seconds, segment.end_seconds)
                for segment in source.transcript_segments
            ]

        phase10_directory = video_directory / "openai_analysis"
        status_payload = self._load_json(phase10_directory / "processing_status.json")
        manifest_payload = self._load_json(phase10_directory / "analysis_manifest.json")
        if status_payload is None or manifest_payload is None:
            result.missing_chunk_ids.extend(
                chunk_id for chunk_id in result.expected_ids if chunk_id not in result.invalid_chunk_ids
            )
            result.warnings.append(
                "Phase 10 processing status or analysis manifest is missing or invalid."
            )
            return result
        try:
            phase10_status = Phase10AnalysisStatus.model_validate(status_payload)
        except PydanticValidationError:
            result.missing_chunk_ids.extend(
                chunk_id for chunk_id in result.expected_ids if chunk_id not in result.invalid_chunk_ids
            )
            result.warnings.append("Phase 10 processing status is invalid.")
            return result
        if phase10_status.video_id != video_id:
            result.warnings.append("Phase 10 processing status video identity does not match.")
            return result
        result.phase10_status = phase10_status

        if (
            manifest_payload.get("video_id") != video_id
            or manifest_payload.get("schema_version") != "10.6"
        ):
            result.warnings.append("Phase 10 analysis manifest identity or version is invalid.")
            return result
        allowed_manifest_statuses = {
            "pending",
            "processing",
            "completed",
            "partially_completed",
            "failed",
        }
        manifest_status = manifest_payload.get("analysis_status")
        if manifest_status not in allowed_manifest_statuses:
            result.source_reference_errors.append("Phase 10 analysis manifest status is invalid.")
        if manifest_status != phase10_status.status:
            result.source_reference_errors.append(
                "Phase 10 overall status and analysis manifest disagree."
            )
        manifest_chunks = {
            entry.get("chunk_id"): entry
            for entry in manifest_payload.get("chunk_analyses", [])
            if isinstance(entry, dict) and isinstance(entry.get("chunk_id"), str)
        }
        status_chunks = {chunk.chunk_id: chunk for chunk in phase10_status.chunks}
        if phase10_status.total_chunks != len(result.expected_chunks):
            result.warnings.append("Phase 10 chunk count does not match Phase 9.1.")
            result.source_reference_errors.append(
                "Phase 10 chunk count does not match the Phase 9.1 source set."
            )
        if (
            set(manifest_chunks) != set(result.expected_ids)
            or set(status_chunks) != set(result.expected_ids)
        ):
            result.source_reference_errors.append(
                "Phase 10 chunk set does not match the Phase 9.1 source set."
            )

        for expected in result.expected_chunks:
            chunk_id = expected.chunk_id
            if chunk_id in result.invalid_chunk_ids:
                continue
            status_chunk = status_chunks.get(chunk_id)
            manifest_entry = manifest_chunks.get(chunk_id)
            if status_chunk is None or manifest_entry is None:
                result.missing_chunk_ids.append(chunk_id)
                continue
            if manifest_entry.get("status") != status_chunk.status:
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.append(
                    f"{chunk_id}: Phase 10 status and manifest disagree."
                )
                continue
            if manifest_entry.get("artifact_path") != f"chunk_analyses/{chunk_id}.json":
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.append(
                    f"{chunk_id}: Phase 10 manifest artifact reference is inconsistent."
                )
                continue
            if status_chunk.status == "failed":
                result.failed_chunk_ids.append(chunk_id)
                continue
            if status_chunk.status in {"pending", "processing"}:
                result.missing_chunk_ids.append(chunk_id)
                continue
            if status_chunk.status == "partially_completed":
                result.incomplete_chunk_ids.append(chunk_id)
            elif status_chunk.status != "completed":
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.append(
                    f"{chunk_id}: unsupported Phase 10 processing status."
                )
                continue

            path = phase10_directory / "chunk_analyses" / f"{chunk_id}.json"
            if not path.is_file():
                result.missing_chunk_ids.append(chunk_id)
                continue
            payload = self._load_json(path)
            if payload is None or payload.get("schema_version") != "10.5":
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.append(
                    f"{chunk_id}: analysis artifact schema version is missing or invalid."
                )
                continue
            try:
                analysis = Phase10ChunkAnalysis.model_validate(payload)
            except (PydanticValidationError, TypeError):
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.append(
                    f"{chunk_id}: analysis artifact is missing or invalid."
                )
                continue
            if (
                analysis.video_id != video_id
                or analysis.chunk_id != chunk_id
                or analysis.schema_version != "10.5"
                or analysis.time_range != expected.time_range
            ):
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.append(
                    f"{chunk_id}: analysis identity, schema version, or time range is inconsistent."
                )
                continue
            reference_errors = self._validate_phase10_references(analysis, result)
            if reference_errors:
                result.invalid_chunk_ids.append(chunk_id)
                result.source_reference_errors.extend(reference_errors)
                continue
            result.analyses.append(analysis)

        result.analyses.sort(
            key=lambda analysis: (
                self._range_start(analysis.time_range),
                analysis.chunk_id,
            )
        )
        result.missing_chunk_ids = self._unique(result.missing_chunk_ids)
        result.failed_chunk_ids = self._unique(result.failed_chunk_ids)
        result.incomplete_chunk_ids = self._unique(result.incomplete_chunk_ids)
        result.invalid_chunk_ids = self._unique(result.invalid_chunk_ids)
        result.source_reference_errors = self._unique(result.source_reference_errors)
        result.warnings = self._unique(result.warnings)
        return result

    @staticmethod
    def _validate_phase10_references(
        analysis: Phase10ChunkAnalysis,
        gathered: _GatheredInput,
    ) -> list[str]:
        errors: list[str] = []
        chunk_id = analysis.chunk_id
        available_frames = gathered.frames_by_chunk.get(chunk_id, set())
        transcript_segments = gathered.transcript_segments_by_chunk.get(chunk_id, [])
        chunk_range = gathered.time_ranges_by_chunk.get(chunk_id, "")

        def verify_frames(frame_ids: list[str]) -> None:
            for frame_id in frame_ids:
                if not _FRAME_ID_RE.fullmatch(frame_id) or frame_id not in available_frames:
                    errors.append(f"{chunk_id}: analysis references an unavailable frame.")

        def verify_transcript_refs(values: list[str]) -> None:
            for value in values:
                if any(value == segment_id for segment_id, _, _ in transcript_segments):
                    continue
                parsed = Phase11SynthesisService._parse_time_range(value)
                if parsed is None:
                    errors.append(f"{chunk_id}: analysis contains an invalid transcript time reference.")
                    continue
                if not any(start <= parsed[1] and end >= parsed[0] for _, start, end in transcript_segments):
                    errors.append(f"{chunk_id}: transcript time reference is not present in Phase 9.")

        for item in analysis.lecture_evidence:
            verify_frames(item.frame_ids)
            verify_transcript_refs(item.transcript_segment_ids)
            if item.timestamp_range and not Phase11SynthesisService._range_overlaps(
                item.timestamp_range, chunk_range
            ):
                errors.append(f"{chunk_id}: lecture evidence timestamp is outside its source chunk.")

        for item in analysis.timestamps_and_sources:
            verify_frames(item.frame_ids)
            verify_transcript_refs(item.transcript_segment_ids)
            if item.timestamp_range and not Phase11SynthesisService._range_overlaps(
                item.timestamp_range, chunk_range
            ):
                errors.append(f"{chunk_id}: source timestamp is outside its source chunk.")

        for item in analysis.relationships:
            if item.timestamp_range and not Phase11SynthesisService._range_overlaps(
                item.timestamp_range, chunk_range
            ):
                errors.append(f"{chunk_id}: relationship timestamp is outside its source chunk.")

        for item in analysis.visual_analysis:
            verify_frames([item.frame_id])
            if item.timestamp:
                parsed = Phase11SynthesisService._parse_time_range(item.timestamp)
                bounds = Phase11SynthesisService._parse_time_range(chunk_range)
                if parsed is None or bounds is None or not (
                    bounds[0] <= parsed[0] <= bounds[1]
                ):
                    errors.append(f"{chunk_id}: visual timestamp is outside its source chunk.")

        return Phase11SynthesisService._unique(errors)

    async def _synthesize(
        self,
        gathered: _GatheredInput,
        status: Phase11SynthesisStatus,
    ) -> tuple[Phase11SynthesisContent, list[OpenAIUsageMetadata], list[int]]:
        items = self._analysis_items(gathered)
        items = self._fragment_oversized_analyses(items)
        usage_entries: list[OpenAIUsageMetadata] = []
        estimates: list[int] = []
        budget = self._settings.openai_synthesis_input_token_budget
        level = 0

        while self._estimate_items(items, "final") > budget:
            groups = self._pack_items(items, budget, "intermediate")
            if len(groups) < 2 and len(items) > 1:
                middle = len(items) // 2
                groups = [items[:middle], items[middle:]]
            if len(groups) < 2:
                raise ValidationError(
                    "Synthesis input exceeds the configured request budget and cannot "
                    "be safely reduced without truncation."
                )
            next_items: list[dict[str, Any]] = []
            total_groups = len(groups)
            status.total_stages = status.completed_stages + total_groups + 1
            for index, group in enumerate(groups, start=1):
                status.current_stage = f"intermediate_{level + 1}_{index}_of_{total_groups}"
                self._save_status(status)
                allowed_ids = self._item_source_ids(group)
                result, usage, estimate = await self._request_content(
                    group,
                    "intermediate",
                    allowed_ids,
                    gathered,
                    status,
                )
                usage_entries.append(usage)
                estimates.append(estimate)
                next_items.append(
                    {
                        "source_chunk_ids": sorted(allowed_ids),
                        "intermediate_synthesis": result.model_dump(mode="json"),
                    }
                )
                status.completed_stages += 1
                self._save_status(status)
            if self._estimate_items(next_items, "final") >= self._estimate_items(items, "final"):
                raise ValidationError(
                    "Hierarchical synthesis did not reduce the input safely."
                )
            items = next_items
            level += 1
            if level > 8:
                raise ValidationError("Synthesis requires too many hierarchy levels.")

        status.current_stage = "final_synthesis"
        status.total_stages = max(status.completed_stages + 1, 1)
        self._save_status(status)
        allowed_ids = self._item_source_ids(items)
        result, usage, estimate = await self._request_content(
            items,
            "final",
            allowed_ids,
            gathered,
            status,
        )
        usage_entries.append(usage)
        estimates.append(estimate)
        status.completed_stages += 1
        self._save_status(status)
        return result, usage_entries, estimates

    async def _request_content(
        self,
        items: list[dict[str, Any]],
        stage: str,
        allowed_ids: set[str],
        gathered: _GatheredInput,
        status: Phase11SynthesisStatus,
    ) -> tuple[Phase11SynthesisContent, OpenAIUsageMetadata, int]:
        if self._openai is None:
            raise OpenAIAuthenticationError("OPENAI_API_KEY is not configured.")
        payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
        estimate = self._estimate_request_tokens(payload, stage)
        if estimate > self._settings.openai_synthesis_input_token_budget:
            raise ValidationError(
                "Synthesis request exceeds the configured input budget; no content was truncated."
            )
        schema = normalize_strict_json_schema(
            Phase11SynthesisContent.model_json_schema()
        )
        request = await self._openai.create_multimodal_response_async(
            input_items=[
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": payload}],
                }
            ],
            text_format={
                "type": "json_schema",
                "name": "phase11_lecture_synthesis",
                "strict": True,
                "schema": schema,
            },
            instructions=_INSTRUCTIONS,
            model=self._settings.openai_model,
        )
        status.api_requests += 1
        self._save_status(status)
        try:
            content = Phase11SynthesisContent.model_validate_json(request.text)
        except (PydanticValidationError, ValueError) as exc:
            raise ValidationError("OpenAI returned an invalid Phase 11 synthesis schema.") from exc
        self._validate_content_sources(content, gathered, allowed_ids)
        return content, request.usage, estimate

    def _fragment_oversized_analyses(
        self,
        items: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        budget = self._settings.openai_synthesis_input_token_budget
        fragmented: list[dict[str, Any]] = []
        for item in items:
            if max(
                self._estimate_items([item], "intermediate"),
                self._estimate_items([item], "final"),
            ) <= budget:
                fragmented.append(item)
                continue
            analysis = item["chunk_analysis"]
            metadata = {
                key: analysis[key]
                for key in ("schema_version", "video_id", "chunk_id", "time_range")
            }
            units: list[dict[str, Any]] = []
            for key, value in analysis.items():
                if key in metadata:
                    continue
                if isinstance(value, list):
                    units.extend({"field": key, "value": entry} for entry in value)
                elif value not in (None, ""):
                    units.append({"field": key, "value": value})
            fragments: list[dict[str, Any]] = []
            current: list[dict[str, Any]] = []
            for unit in units:
                candidate = {
                    "source_chunk_ids": item["source_chunk_ids"],
                    "chunk_analysis_fragment": {**metadata, "sections": current + [unit]},
                }
                if self._estimate_items([candidate], "intermediate") > budget:
                    if not current:
                        raise ValidationError(
                            "A single source detail exceeds the configured request budget; "
                            "no content was truncated."
                        )
                    fragments.append(
                        {
                            "source_chunk_ids": item["source_chunk_ids"],
                            "chunk_analysis_fragment": {**metadata, "sections": current},
                        }
                    )
                    current = [unit]
                    single = {
                        "source_chunk_ids": item["source_chunk_ids"],
                        "chunk_analysis_fragment": {**metadata, "sections": current},
                    }
                    if self._estimate_items([single], "intermediate") > budget:
                        raise ValidationError(
                            "A single source detail exceeds the configured request budget; "
                            "no content was truncated."
                        )
                else:
                    current.append(unit)
            if current or not fragments:
                fragments.append(
                    {
                        "source_chunk_ids": item["source_chunk_ids"],
                        "chunk_analysis_fragment": {**metadata, "sections": current},
                    }
                )
            fragmented.extend(fragments)
        return fragmented

    def _pack_items(
        self,
        items: list[dict[str, Any]],
        budget: int,
        stage: str,
    ) -> list[list[dict[str, Any]]]:
        groups: list[list[dict[str, Any]]] = []
        current: list[dict[str, Any]] = []
        for item in items:
            if self._estimate_items([item], stage) > budget:
                raise ValidationError(
                    "A synthesis input detail exceeds the configured request budget; "
                    "no content was truncated."
                )
            candidate = current + [item]
            if current and self._estimate_items(candidate, stage) > budget:
                groups.append(current)
                current = [item]
            else:
                current = candidate
        if current:
            groups.append(current)
        return groups

    @staticmethod
    def _analysis_items(gathered: _GatheredInput) -> list[dict[str, Any]]:
        return [
            {
                "source_chunk_ids": [analysis.chunk_id],
                "chunk_analysis": analysis.model_dump(mode="json"),
            }
            for analysis in gathered.analyses
        ]

    @staticmethod
    def _item_source_ids(items: list[dict[str, Any]]) -> set[str]:
        return {
            chunk_id
            for item in items
            for chunk_id in item.get("source_chunk_ids", [])
            if isinstance(chunk_id, str)
        }

    def _estimate_items(self, items: list[dict[str, Any]], stage: str) -> int:
        payload = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
        return self._estimate_request_tokens(payload, stage)

    @staticmethod
    def _estimate_request_tokens(payload: str, stage: str) -> int:
        schema_chars = len(
            json.dumps(
                normalize_strict_json_schema(
                    Phase11SynthesisContent.model_json_schema()
                ),
                separators=(",", ":"),
            )
        )
        prompt_chars = len(_INSTRUCTIONS) + (1200 if stage == "final" else 600)
        return max(1, math.ceil((len(payload) + schema_chars + prompt_chars) / 4))

    def _validate_content_sources(
        self,
        content: Phase11SynthesisContent,
        gathered: _GatheredInput,
        allowed_ids: set[str] | None = None,
    ) -> None:
        known_ids = set(gathered.usable_ids)
        permitted_ids = allowed_ids if allowed_ids is not None else known_ids
        for topic in content.topic_hierarchy:
            if not set(topic.source_chunk_ids).issubset(permitted_ids):
                raise ValidationError("Synthesis contains an unknown topic source reference.")

        references: list[Phase11SourceReference] = []
        for concept in content.concepts:
            references.extend(concept.source_refs)
            references.extend(concept.instructor_evidence)
            for explanation in concept.supplementary_explanations:
                references.extend(explanation.source_refs)
        for item in content.relationships:
            references.extend(item.source_refs)
        for item in content.architecture_and_data_flows:
            references.extend(item.source_refs)
        for item in content.original_instructor_diagrams:
            references.extend(item.source_refs)
        for item in content.recommended_improved_diagrams:
            references.extend(item.based_on_sources)
        for item in content.practical_use_cases:
            references.extend(item.source_refs)
        for item in content.tradeoffs_and_limitations:
            references.extend(item.source_refs)
        for item in content.best_practices:
            references.extend(item.source_refs)
        for item in content.interview_questions_and_answers:
            references.extend(item.source_refs)
        for item in content.uncertainties_and_evidence_gaps:
            references.extend(item.source_refs)
        for item in content.supplementary_explanations:
            references.extend(item.source_refs)

        for reference in references:
            chunk_id = reference.chunk_id
            if chunk_id not in permitted_ids or chunk_id not in known_ids:
                raise ValidationError("Synthesis contains an unknown source chunk reference.")
            if not set(reference.frame_ids).issubset(gathered.frames_by_chunk.get(chunk_id, set())):
                raise ValidationError("Synthesis contains an unavailable source frame reference.")
            bounds = self._parse_time_range(gathered.time_ranges_by_chunk.get(chunk_id, ""))
            for timestamp in reference.timestamps:
                source_range = self._parse_time_range(timestamp)
                if bounds is None or source_range is None or not self._range_overlaps(
                    gathered.time_ranges_by_chunk[chunk_id], timestamp
                ):
                    raise ValidationError("Synthesis contains an invalid source timestamp reference.")

        for entry in content.source_index:
            if entry.chunk_id not in permitted_ids or entry.chunk_id not in known_ids:
                raise ValidationError("Synthesis source index contains an unknown chunk.")
            if not set(entry.frame_ids).issubset(
                gathered.frames_by_chunk.get(entry.chunk_id, set())
            ):
                raise ValidationError("Synthesis source index contains an unavailable frame.")

    @staticmethod
    def _build_source_index(
        gathered: _GatheredInput,
    ) -> list[Phase11SourceIndexEntry]:
        analyses = {analysis.chunk_id: analysis for analysis in gathered.analyses}
        return [
            Phase11SourceIndexEntry(
                chunk_id=chunk_id,
                time_range=gathered.time_ranges_by_chunk[chunk_id],
                topics=analyses[chunk_id].topics,
                frame_ids=sorted(gathered.frames_by_chunk.get(chunk_id, set())),
            )
            for chunk_id in gathered.usable_ids
        ]

    def _add_incomplete_evidence_notice(
        self,
        content: Phase11SynthesisContent,
        gathered: _GatheredInput,
    ) -> None:
        incomplete = self._incomplete_ids(gathered)
        if incomplete:
            content.uncertainties_and_evidence_gaps.append(
                Phase11Uncertainty(
                    category="evidence_gap",
                    description=(
                        "Partial synthesis: Phase 10 evidence is unavailable or incomplete "
                        f"for {', '.join(incomplete)}. Conclusions may omit those portions."
                    ),
                    source_refs=[],
                )
            )

    @staticmethod
    def _incomplete_ids(gathered: _GatheredInput) -> list[str]:
        missing = (
            gathered.missing_chunk_ids
            + gathered.failed_chunk_ids
            + gathered.incomplete_chunk_ids
            + gathered.invalid_chunk_ids
        )
        referenced_chunk_ids = {
            chunk_id
            for error in gathered.source_reference_errors
            for chunk_id in re.findall(r"CHUNK-[0-9]{6}", error)
        }
        missing.extend(referenced_chunk_ids)
        if gathered.source_reference_errors and not referenced_chunk_ids:
            missing.extend(gathered.expected_ids)
        if not gathered.phase9_available or not gathered.phase9_complete or not gathered.phase91_available:
            missing.extend(gathered.expected_ids)
        return Phase11SynthesisService._unique(missing)

    @staticmethod
    def _public_warnings(gathered: _GatheredInput) -> list[str]:
        return Phase11SynthesisService._unique(
            gathered.warnings + gathered.source_reference_errors
        )

    @staticmethod
    def _usage_summary(
        entries: list[OpenAIUsageMetadata],
        estimates: list[int],
        duration: float,
    ) -> Phase11Usage:
        def sum_if_complete(attribute: str) -> int | None:
            values = [getattr(entry, attribute) for entry in entries]
            if not values or any(value is None for value in values):
                return None
            return sum(values)

        input_tokens = sum_if_complete("input_tokens")
        output_tokens = sum_if_complete("output_tokens")
        total_tokens = sum_if_complete("total_tokens")
        return Phase11Usage(
            model=entries[-1].model if entries else "",
            api_requests=len(entries),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            estimated_input_tokens=sum(estimates),
            duration_seconds=duration,
        )

    def _save_status(self, status: Phase11SynthesisStatus) -> None:
        status.updated_at = self._now()
        self._write_json(
            self.synthesis_directory(status.video_id) / "synthesis_status.json",
            status.model_dump(mode="json"),
        )

    def _lock_path(self, video_id: str) -> Path:
        return self.synthesis_directory(video_id) / ".active.lock"

    @staticmethod
    def _acquire_lock(path: Path, job_id: str) -> None:
        for _ in range(3):
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(descriptor, "w", encoding="utf-8") as lock_file:
                    lock_file.write(
                        json.dumps(
                            {
                                "job_id": job_id,
                                "pid": os.getpid(),
                                "created_at": Phase11SynthesisService._now().isoformat(),
                            }
                        )
                    )
                return
            except FileExistsError:
                lock_payload = Phase11SynthesisService._load_json(path)
                pid = lock_payload.get("pid") if lock_payload else None
                if isinstance(pid, int) and Phase11SynthesisService._process_is_running(pid):
                    raise ConflictError("Phase 11 synthesis is already active for this video.")
                try:
                    path.unlink()
                except FileNotFoundError:
                    continue
        raise ConflictError("Could not acquire the Phase 11 synthesis job lock.")

    @staticmethod
    def _process_is_running(pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    @staticmethod
    def _release_lock(path: Path, job_id: str) -> None:
        payload = Phase11SynthesisService._load_json(path)
        if payload and payload.get("job_id") == job_id:
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            for attempt in range(5):
                try:
                    temp_path.replace(path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05 * (2**attempt))
        finally:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any] | None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _validate_video_id(video_id: str) -> None:
        if not _VIDEO_ID_RE.fullmatch(video_id):
            raise EvidenceAlignmentError(f"Video '{video_id}' not found.")

    @staticmethod
    def _parse_time_range(value: str) -> tuple[float, float] | None:
        text = value.strip()
        pieces = re.split(r"\s*(?:-|–|to)\s*", text, maxsplit=1)
        if len(pieces) not in {1, 2} or any(not _TIMESTAMP_RE.fullmatch(item) for item in pieces):
            return None

        def to_seconds(timestamp: str) -> float:
            hours, minutes, seconds = timestamp.split(":")
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

        start = to_seconds(pieces[0])
        end = to_seconds(pieces[1]) if len(pieces) == 2 else start
        if end < start:
            return None
        return start, end

    @classmethod
    def _range_start(cls, value: str) -> float:
        parsed = cls._parse_time_range(value)
        return parsed[0] if parsed else float("inf")

    @classmethod
    def _range_overlaps(cls, left: str, right: str) -> bool:
        left_range = cls._parse_time_range(left)
        right_range = cls._parse_time_range(right)
        return bool(
            left_range
            and right_range
            and left_range[0] <= right_range[1]
            and left_range[1] >= right_range[0]
        )

    @staticmethod
    def _unique(values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)
