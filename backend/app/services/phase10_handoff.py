"""Analyze Phase 9.1 evidence once and persist a Claude-ready handoff."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import uuid4

from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings
from app.domain.exceptions import (
    ConflictError,
    EvidenceAlignmentError,
    ImageResolverError,
    NotFoundError,
    OpenAIAuthenticationError,
    ValidationError,
)
from app.integrations.openai.client import OpenAIService, OpenAITextResult
from app.integrations.openai.prompts import (
    LECTURE_HANDOFF_PROMPT_VERSION,
    lecture_handoff_instructions,
)
from app.schemas.openai_phase10 import (
    Phase10InputValidation,
    Phase10ResolvedImage,
)
from app.schemas.phase10_handoff import (
    Phase10ContextMetrics,
    Phase10EvidenceMetrics,
    Phase10HandoffPreflight,
    Phase10HandoffStatus,
    Phase10InstructorVisual,
    Phase10LectureAnalysis,
    Phase10LectureConcept,
    Phase10LectureTopic,
    Phase10HandoffUsage,
    Phase10OptimizationMetrics,
    Phase10TraceableNote,
    Phase10VisualMetrics,
)
from app.services.image_resolver import Phase10ImageResolver
from app.services.openai_input import Phase10InputValidator
from app.services.openai_request_builder import (
    OpenAIMultimodalRequestBuilder,
    PreparedLectureInput,
)
from app.services.openai_schema import normalize_strict_json_schema

logger = logging.getLogger(__name__)
_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_FRAME_ID_RE = re.compile(r"^F-[0-9]{6}$")
_TIMESTAMP_RE = re.compile(r"^[0-9]{2,}:[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?$")
_STATUS_VERSION: Literal["10.1-optimized"] = "10.1-optimized"
_SUPPORTED_STATUS_VERSIONS = {"10.0-simplified", _STATUS_VERSION}
_INTERNAL_ERROR = "Lecture handoff generation failed; previous valid files were retained."


@dataclass(frozen=True)
class _HandoffInstall:
    backup_path: Path | None
    backup_is_legacy: bool


class MultimodalOpenAIClient(Protocol):
    async def create_multimodal_response_async(
        self,
        input_items: list[dict[str, Any]],
        text_format: dict[str, Any] | None = None,
        instructions: str | None = None,
        model: str | None = None,
    ) -> OpenAITextResult: ...


class Phase10HandoffService:
    """Run one complete Phase 9.1 multimodal analysis and save two Markdown files."""

    def __init__(
        self,
        settings: Settings,
        openai_service: MultimodalOpenAIClient | None = None,
        validator: Phase10InputValidator | None = None,
        resolver: Phase10ImageResolver | None = None,
        request_builder: OpenAIMultimodalRequestBuilder | None = None,
    ) -> None:
        self._settings = settings
        self._openai = openai_service
        self._validator = validator or Phase10InputValidator(settings)
        self._resolver = resolver or Phase10ImageResolver(settings)
        self._builder = request_builder or OpenAIMultimodalRequestBuilder(settings)

    def video_directory(self, video_id: str) -> Path:
        self._validate_video_id(video_id)
        return self._validator.video_directory(video_id)

    def handoff_directory(self, video_id: str) -> Path:
        return self.video_directory(video_id) / "claude_handoff"

    def status_path(self, video_id: str) -> Path:
        return self.handoff_directory(video_id) / "handoff_status.json"

    def _fallback_status_path(self, video_id: str) -> Path:
        return self.video_directory(video_id) / ".claude_handoff_status.json"

    def _legacy_status_path(self, video_id: str) -> Path:
        return self.video_directory(video_id) / "claude_handoff_status.json"

    def load_status(self, video_id: str) -> Phase10HandoffStatus:
        self._validate_video_id(video_id)
        if not self.video_directory(video_id).is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")
        payload = self._load_status_payload(video_id)
        if payload is None:
            return Phase10HandoffStatus(
                video_id=video_id,
                status="not_generated",
                model=self._settings.openai_model,
            )
        try:
            status = Phase10HandoffStatus.model_validate(payload)
        except PydanticValidationError:
            logger.exception("Invalid Phase 10 handoff status for video %s", video_id)
            return Phase10HandoffStatus(
                video_id=video_id,
                status="failed",
                model=self._settings.openai_model,
                last_error="Persisted handoff status is invalid.",
                artifact_available=self._handoff_files_valid(video_id, payload),
            )
        if (
            status.video_id != video_id
            or status.schema_version not in _SUPPORTED_STATUS_VERSIONS
        ):
            logger.error("Mismatched Phase 10 handoff status for video %s", video_id)
            return Phase10HandoffStatus(
                video_id=video_id,
                status="failed",
                model=self._settings.openai_model,
                last_error="Persisted handoff status does not match this video.",
            )
        if status.status == "processing" and not self._lock_is_active(video_id):
            status.status = "failed"
            status.last_error = "Handoff generation was interrupted before completion."
            status.updated_at = self._now()
            status.artifact_available = self._handoff_files_valid(
                video_id,
                status.model_dump(mode="json"),
            )
            self._save_status(status)
        else:
            status.artifact_available = self._handoff_files_valid(
                video_id,
                status.model_dump(mode="json"),
            )
        return status

    async def preflight(self, video_id: str) -> Phase10HandoffPreflight:
        self._validate_video_id(video_id)
        inspection = await self._inspect(video_id)
        blockers = list(inspection["blockers"])
        if not self._settings.openai_api_key.strip():
            blockers.append("OPENAI_API_KEY is not configured.")
        if inspection["estimated_input_tokens"] > self._settings.openai_lecture_input_token_budget:
            blockers.append(
                "The complete lecture exceeds OPENAI_LECTURE_INPUT_TOKEN_BUDGET; "
                "no evidence will be truncated or split."
            )

        return Phase10HandoffPreflight(
            video_id=video_id,
            ready=not blockers,
            source_status=inspection["source_status"],
            chunk_count=inspection["validated"].chunk_count,
            transcript_segment_count=inspection["transcript_segment_count"],
            transcript_character_count=inspection["transcript_character_count"],
            ocr_character_count=inspection["ocr_character_count"],
            unique_frame_count=len(inspection["frame_metadata"]),
            source_image_count=len(inspection["frame_metadata"]),
            resolved_image_count=len(inspection["prepared"].resolved_images),
            missing_image_count=inspection["missing_image_count"],
            invalid_image_count=inspection["invalid_image_count"],
            model=self._settings.openai_model,
            image_detail=self._settings.openai_image_detail,
            estimated_input_tokens=inspection["estimated_input_tokens"],
            input_token_budget=self._settings.openai_lecture_input_token_budget,
            previous_context_word_count=self._previous_context_metric(
                video_id,
                "word_count",
            ),
            previous_context_claude_tokens=self._previous_context_metric(
                video_id,
                "estimated_claude_text_tokens",
            ),
            api_key_configured=bool(self._settings.openai_api_key.strip()),
            existing_handoff_available=self._current_handoff_available(video_id),
            blockers=blockers,
            warnings=inspection["warnings"],
        )

    async def generate(
        self,
        video_id: str,
        regenerate: bool = False,
    ) -> Phase10HandoffStatus:
        self._validate_video_id(video_id)
        inspection = await self._inspect(video_id)
        blockers = list(inspection["blockers"])
        if inspection["estimated_input_tokens"] > self._settings.openai_lecture_input_token_budget:
            blockers.append(
                "The complete lecture exceeds OPENAI_LECTURE_INPUT_TOKEN_BUDGET; "
                "no evidence was truncated or split."
            )
        if blockers:
            raise ValidationError("Lecture handoff preflight failed: " + " ".join(blockers))
        if not self._settings.openai_api_key.strip():
            raise OpenAIAuthenticationError("OPENAI_API_KEY is not configured.")
        if self._openai is None:
            self._openai = OpenAIService(self._settings)

        job_id = f"phase10-handoff:{video_id}:{uuid4().hex}"
        self._acquire_lock(video_id, job_id)
        previous = self.load_status(video_id)
        if (
            not regenerate
            and previous.last_successful_generation > 0
            and self._current_handoff_available(video_id)
        ):
            self._release_lock(video_id, job_id)
            raise ConflictError(
                "A valid Claude handoff already exists. Use POST /regenerate to replace it."
            )

        generation = previous.last_successful_generation + 1
        previous_artifact_available = self._handoff_files_valid(
            video_id,
            previous.model_dump(mode="json"),
        )
        status = Phase10HandoffStatus(
            schema_version=(
                previous.schema_version
                if previous_artifact_available
                else _STATUS_VERSION
            ),
            video_id=video_id,
            status="processing",
            job_id=job_id,
            generation=generation,
            last_successful_generation=previous.last_successful_generation,
            model=self._settings.openai_model,
            prompt_template_version=LECTURE_HANDOFF_PROMPT_VERSION,
            estimated_input_tokens=inspection["estimated_input_tokens"],
            source_chunk_ids=(
                previous.source_chunk_ids
                if previous_artifact_available
                else [chunk.chunk_id for chunk in inspection["validated"].chunks]
            ),
            frame_ids=(
                previous.frame_ids
                if previous_artifact_available
                else sorted(inspection["frame_metadata"])
            ),
            image_count=previous.image_count if previous_artifact_available else 0,
            usage=previous.usage if previous_artifact_available else None,
            input_tokens=previous.input_tokens if previous_artifact_available else None,
            output_tokens=previous.output_tokens if previous_artifact_available else None,
            context_metrics=(
                previous.context_metrics
                if previous_artifact_available
                else Phase10ContextMetrics()
            ),
            visual_metrics=(
                previous.visual_metrics
                if previous_artifact_available
                else Phase10VisualMetrics()
            ),
            evidence_metrics=(
                previous.evidence_metrics
                if previous_artifact_available
                else Phase10EvidenceMetrics()
            ),
            optimization=(
                previous.optimization
                if previous_artifact_available
                else Phase10OptimizationMetrics()
            ),
            started_at=self._now(),
            updated_at=self._now(),
            last_successful_generation_at=previous.last_successful_generation_at,
            artifact_available=previous_artifact_available,
            warnings=inspection["warnings"],
        )
        installation: _HandoffInstall | None = None
        try:
            self._save_status(status)
            prepared = self._builder.build_lecture(
                inspection["validated"],
                inspection["resolved"],
                include_image_payloads=True,
            )
            if len(prepared.resolved_images) != len(inspection["frame_metadata"]):
                raise ImageResolverError(
                    "The complete selected image set could not be included in the request."
                )
            response = await self._openai.create_multimodal_response_async(
                input_items=prepared.input_items,
                text_format=self._text_format(),
                instructions=lecture_handoff_instructions(),
                model=self._settings.openai_model,
            )
            status.api_requests = 1
            analysis_warnings: list[str] = []
            analysis_metrics: dict[str, int] = {}
            analysis = self._validate_analysis(
                response.text,
                inspection["validated"],
                {image.frame_id for image in prepared.resolved_images},
                analysis_warnings,
                analysis_metrics,
            )
            status.warnings = list(
                dict.fromkeys([*status.warnings, *analysis_warnings])
            )
            context, prompt = self._render_markdown(
                video_id,
                analysis,
                inspection["validated"],
                analysis_warnings,
                analysis_metrics,
            )
            word_count = len(context.split())
            character_count = len(context)
            status.context_metrics = Phase10ContextMetrics(
                word_count=word_count,
                character_count=character_count,
                estimated_claude_text_tokens=math.ceil(character_count / 4),
            )
            status.visual_metrics = Phase10VisualMetrics(
                source_image_count=len(inspection["frame_metadata"]),
                images_analyzed=len(prepared.resolved_images),
                visual_descriptions_generated=analysis_metrics.get(
                    "visual_descriptions_generated",
                    0,
                ),
                visual_descriptions_retained=len(analysis.instructor_visuals),
                duplicate_visuals_consolidated=analysis_metrics.get(
                    "duplicate_visuals_consolidated",
                    0,
                ),
                images_attached_to_claude=0,
            )
            status.evidence_metrics = Phase10EvidenceMetrics(
                explained_topics=sum(
                    topic.evidence_classification == "explained"
                    for topic in analysis.topics
                ),
                mentioned_topics=sum(
                    topic.evidence_classification == "mentioned"
                    for topic in analysis.topics
                ),
                supplementary_topics=sum(
                    topic.evidence_classification == "supplementary"
                    for topic in analysis.topics
                ),
            )
            status.optimization = Phase10OptimizationMetrics(
                redundancy_removed=analysis_metrics.get("redundancy_removed", 0) > 0,
                text_only_handoff=True,
                word_target_met=2000 <= word_count <= 3500,
            )
            now = self._now()
            status.schema_version = _STATUS_VERSION
            status.status = "completed"
            status.last_successful_generation = generation
            status.completed_at = now
            status.updated_at = now
            status.last_successful_generation_at = now
            status.usage = Phase10HandoffUsage(
                model=response.usage.model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                total_tokens=response.usage.total_tokens,
                input_cached_tokens=response.usage.input_cached_tokens,
                output_reasoning_tokens=response.usage.output_reasoning_tokens,
                duration_seconds=response.usage.duration_seconds,
                request_id=response.usage.request_id,
            )
            status.input_tokens = response.usage.input_tokens
            status.output_tokens = response.usage.output_tokens
            status.image_count = 0
            status.source_chunk_ids = [
                chunk.chunk_id for chunk in inspection["validated"].chunks
            ]
            status.frame_ids = sorted(inspection["frame_metadata"])
            status.artifact_available = True
            status.last_error = None
            installation = self._stage_and_install(
                video_id,
                context,
                prompt,
                job_id,
                status,
                previous_artifact_available,
            )
            self._save_status(status)
            self._remove_fallback_status(video_id)
            self._finalize_install(installation)
            installation = None
            return status
        except Exception:
            logger.exception("Phase 10 Claude handoff failed for video %s", video_id)
            if installation is not None:
                self._rollback_install(video_id, installation)
            status.status = "failed"
            status.last_successful_generation = previous.last_successful_generation
            status.last_successful_generation_at = previous.last_successful_generation_at
            status.completed_at = None
            if previous_artifact_available:
                status.schema_version = previous.schema_version
                status.source_chunk_ids = previous.source_chunk_ids
                status.frame_ids = previous.frame_ids
                status.image_count = previous.image_count
                status.usage = previous.usage
                status.input_tokens = previous.input_tokens
                status.output_tokens = previous.output_tokens
                status.context_metrics = previous.context_metrics
                status.visual_metrics = previous.visual_metrics
                status.evidence_metrics = previous.evidence_metrics
                status.optimization = previous.optimization
            status.updated_at = self._now()
            status.artifact_available = (
                previous_artifact_available
                or self._handoff_files_valid(video_id, status.model_dump(mode="json"))
            )
            status.last_error = _INTERNAL_ERROR
            try:
                self._save_status(status)
            except OSError:
                logger.exception("Could not save failed handoff status for video %s", video_id)
            raise
        finally:
            self._release_lock(video_id, job_id)

    def load_file(self, video_id: str, file_name: str) -> str:
        self._validate_video_id(video_id)
        if file_name not in {"lecture_context.md", "claude_prompt.md"}:
            raise NotFoundError("The requested handoff file is not available.")
        if not self._current_handoff_available(video_id):
            raise NotFoundError("A completed simplified Claude handoff is not available.")
        try:
            content = (self.handoff_directory(video_id) / file_name).read_text(
                encoding="utf-8"
            )
        except OSError as exc:
            raise NotFoundError("The requested handoff file is not available.") from exc
        if not content.strip():
            raise NotFoundError("The requested handoff file is not available.")
        return content

    def _estimate_input_tokens(
        self,
        prepared: PreparedLectureInput,
        image_count: int,
    ) -> int:
        schema = self._text_format()["schema"]
        text_characters = (
            len(prepared.evidence_text)
            + len(lecture_handoff_instructions())
            + len(json.dumps(schema, ensure_ascii=False, separators=(",", ":")))
        )
        text_tokens = math.ceil(text_characters / 4)
        image_tokens = 0
        for image in prepared.resolved_images[:image_count]:
            if self._settings.openai_image_detail == "low":
                image_tokens += 85
            else:
                width = image.width or 0
                height = image.height or 0
                if width <= 0 or height <= 0:
                    image_tokens += 1536
                else:
                    patches = math.ceil(width / 32) * math.ceil(height / 32)
                    image_tokens += min(1536, patches)
        return math.ceil((text_tokens + image_tokens) * 1.1)

    @staticmethod
    def _text_format() -> dict[str, Any]:
        return {
            "type": "json_schema",
            "name": "phase10_lecture_analysis",
            "strict": True,
            "schema": normalize_strict_json_schema(
                Phase10LectureAnalysis.model_json_schema()
            ),
        }

    def _validate_analysis(
        self,
        response_text: str,
        validated: Phase10InputValidation,
        included_frame_ids: set[str],
        normalization_warnings: list[str],
        analysis_metrics: dict[str, int],
    ) -> Phase10LectureAnalysis:
        try:
            analysis = Phase10LectureAnalysis.model_validate_json(response_text)
        except (PydanticValidationError, ValueError) as exc:
            raise ValidationError(
                "OpenAI returned an invalid lecture analysis response."
            ) from exc

        allowed_chunk_ids = {chunk.chunk_id for chunk in validated.chunks}
        frame_timestamps = {
            frame_evidence.frame_id: frame_evidence.timestamp
            for chunk in validated.chunks
            for frame_evidence in chunk.visual_evidence
        }
        frame_chunk_ids: dict[str, set[str]] = {}
        for chunk in validated.chunks:
            for frame_evidence in chunk.visual_evidence:
                frame_chunk_ids.setdefault(frame_evidence.frame_id, set()).add(
                    chunk.chunk_id
                )
        chunk_ranges = {
            chunk.chunk_id: self._timestamp_range_bounds(chunk.time_range)
            for chunk in validated.chunks
        }
        valid_overview_sources = list(dict.fromkeys(
            chunk_id
            for chunk_id in analysis.overview_source_chunk_ids
            if chunk_id in allowed_chunk_ids
        ))
        if len(valid_overview_sources) != len(set(analysis.overview_source_chunk_ids)):
            normalization_warnings.append(
                "Unknown overview source IDs were removed."
            )
        if not valid_overview_sources:
            valid_overview_sources = [
                chunk.chunk_id for chunk in validated.chunks
            ]
            normalization_warnings.append(
                "Overview source IDs were aligned to the complete Phase 9.1 lecture."
            )
        analysis.overview_source_chunk_ids = valid_overview_sources

        traceable_groups: list[tuple[str, list[Any]]] = [
            ("topics", analysis.topics),
            ("concepts", analysis.concepts),
            ("architecture_and_data_flows", analysis.architecture_and_data_flows),
            ("examples_and_commands", analysis.examples_and_commands),
            ("relationships", analysis.relationships),
            ("supplementary_explanations", analysis.supplementary_explanations),
            ("uncertainties", analysis.uncertainties),
        ]
        for group_name, items in traceable_groups:
            normalized_items: list[Any] = []
            for index, item in enumerate(items, start=1):
                source_chunk_ids = list(dict.fromkeys(
                    chunk_id
                    for chunk_id in item.source_chunk_ids
                    if chunk_id in allowed_chunk_ids
                ))
                if len(source_chunk_ids) != len(set(item.source_chunk_ids)):
                    normalization_warnings.append(
                        f"Unknown source chunk IDs were removed from {group_name} item {index}."
                    )

                frame_ids = list(dict.fromkeys(
                    frame_id
                    for frame_id in item.frame_ids
                    if frame_id in included_frame_ids
                ))
                if len(frame_ids) != len(set(item.frame_ids)):
                    normalization_warnings.append(
                        f"Unknown frame IDs were removed from {group_name} item {index}."
                    )

                timestamp_range = getattr(item, "timestamp_range", None)
                if timestamp_range is not None:
                    try:
                        timestamp_range = self._normalize_timestamp_range(
                            timestamp_range
                        )
                    except ValueError:
                        timestamp_range = None
                        normalization_warnings.append(
                            f"An invalid timestamp range was omitted from {group_name} item {index}."
                        )

                frame_sources = sorted({
                    source_chunk_id
                    for frame_id in frame_ids
                    for source_chunk_id in frame_chunk_ids.get(frame_id, set())
                })
                missing_frame_sources = [
                    source_id
                    for source_id in frame_sources
                    if source_id not in source_chunk_ids
                ]
                if missing_frame_sources:
                    source_chunk_ids.extend(missing_frame_sources)
                    normalization_warnings.append(
                        f"Source chunks were aligned from frame IDs in {group_name} item {index}."
                    )

                if not source_chunk_ids and timestamp_range is not None:
                    range_start, range_end = self._timestamp_range_bounds(
                        timestamp_range
                    )
                    source_chunk_ids = [
                        chunk_id
                        for chunk_id, (chunk_start, chunk_end) in chunk_ranges.items()
                        if range_start <= chunk_end and range_end >= chunk_start
                    ]
                    if source_chunk_ids:
                        normalization_warnings.append(
                            f"Source chunks were aligned from the timestamp range in {group_name} item {index}."
                        )

                if not source_chunk_ids:
                    normalization_warnings.append(
                        f"{group_name} item {index} was omitted because it could not be tied to Phase 9.1 evidence."
                    )
                    continue

                if timestamp_range is not None:
                    evidence_start, evidence_end = self._timestamp_range_bounds(
                        timestamp_range
                    )
                    cited_ranges = [
                        chunk_ranges[chunk_id]
                        for chunk_id in source_chunk_ids
                    ]
                    if not any(
                        evidence_start <= chunk_end and evidence_end >= chunk_start
                        for chunk_start, chunk_end in cited_ranges
                    ):
                        timestamp_range = None
                        normalization_warnings.append(
                            f"An out-of-source timestamp range was omitted from {group_name} item {index}."
                        )
                item.source_chunk_ids = source_chunk_ids
                item.frame_ids = frame_ids
                if hasattr(item, "timestamp_range"):
                    item.timestamp_range = timestamp_range

                if isinstance(item, Phase10LectureConcept):
                    if (
                        item.evidence_classification == "mentioned"
                        and len(item.summary) > 500
                    ):
                        item.summary = "Mentioned or shown without a detailed explanation."
                        normalization_warnings.append(
                            f"An overlong mention summary was reduced for concept {item.name}."
                        )
                    if item.evidence_classification == "mentioned" and (
                        item.explanation.strip()
                        or item.technical_details
                        or item.examples_and_commands
                    ):
                        normalization_warnings.append(
                            f"Unsubstantiated detail was removed from mentioned concept {item.name}."
                        )
                        item.explanation = ""
                        item.technical_details = []
                        item.examples_and_commands = []
                    elif item.evidence_classification == "supplementary":
                        if (
                            item.technical_details
                            or item.examples_and_commands
                            or len(item.explanation) > 500
                        ):
                            normalization_warnings.append(
                                f"Extended detail was removed from supplementary concept {item.name}."
                            )
                        item.technical_details = []
                        item.examples_and_commands = []
                        if len(item.explanation) > 500:
                            item.explanation = ""
                if (
                    isinstance(item, Phase10LectureTopic)
                    and item.evidence_classification == "mentioned"
                    and len(item.summary) > 500
                ):
                    item.summary = "Mentioned or shown without a detailed explanation."
                    normalization_warnings.append(
                        f"An overlong mention summary was reduced for topic {item.title}."
                    )
                if (
                    isinstance(item, Phase10TraceableNote)
                    and group_name == "supplementary_explanations"
                    and len(item.details) > 500
                ):
                    normalization_warnings.append(
                        f"An overlong supplementary note was omitted: {item.title}."
                    )
                    continue
                normalized_items.append(item)
            setattr(analysis, group_name, normalized_items)

        analysis_metrics["visual_descriptions_generated"] = len(
            analysis.instructor_visuals
        )
        normalized_visuals: list[Phase10InstructorVisual] = []
        for index, instructor_visual in enumerate(analysis.instructor_visuals, start=1):
            source_chunk_ids = list(dict.fromkeys(
                chunk_id
                for chunk_id in instructor_visual.source_chunk_ids
                if chunk_id in allowed_chunk_ids
            ))
            if len(source_chunk_ids) != len(set(instructor_visual.source_chunk_ids)):
                normalization_warnings.append(
                    f"Unknown source chunk IDs were removed from instructor visual item {index}."
                )
            frame_ids = list(dict.fromkeys(
                frame_id
                for frame_id in instructor_visual.frame_ids
                if frame_id in included_frame_ids
            ))
            if len(frame_ids) != len(set(instructor_visual.frame_ids)):
                normalization_warnings.append(
                    f"Unknown frame IDs were removed from instructor visual item {index}."
                )
            if not frame_ids:
                normalization_warnings.append(
                    f"Instructor visual item {index} was omitted because it had no attached frame."
                )
                continue
            frame_sources = sorted({
                source_chunk_id
                for frame_id in frame_ids
                for source_chunk_id in frame_chunk_ids.get(frame_id, set())
            })
            missing_frame_sources = [
                source_id for source_id in frame_sources
                if source_id not in source_chunk_ids
            ]
            if missing_frame_sources:
                source_chunk_ids.extend(missing_frame_sources)
                normalization_warnings.append(
                    f"Source chunks were aligned from frame IDs in instructor visual item {index}."
                )
            if not source_chunk_ids:
                normalization_warnings.append(
                    f"Instructor visual item {index} was omitted because it could not be tied to a source chunk."
                )
                continue
            duplicate_of = instructor_visual.duplicate_of
            if duplicate_of is not None and (
                duplicate_of not in included_frame_ids or duplicate_of in frame_ids
            ):
                duplicate_of = None
                normalization_warnings.append(
                    f"Invalid duplicate frame reference was removed from instructor visual item {index}."
                )
            instructor_visual.source_chunk_ids = source_chunk_ids
            instructor_visual.frame_ids = frame_ids
            instructor_visual.duplicate_of = duplicate_of
            authoritative_timestamps = [
                frame_timestamps[frame_id]
                for frame_id in frame_ids
            ]
            if instructor_visual.timestamps != authoritative_timestamps:
                normalization_warnings.append(
                    f"Instructor visual item {index} timestamps were aligned from Phase 9.1 frame IDs."
                )
            instructor_visual.timestamps = authoritative_timestamps
            if (
                instructor_visual.evidence_classification == "uncertain"
                and not instructor_visual.uncertainty
            ):
                instructor_visual.uncertainty = (
                    "The visual interpretation is uncertain based on the supplied evidence."
                )
            normalized_visuals.append(instructor_visual)

        described_frame_ids = {
            frame_id
            for visual in normalized_visuals
            for frame_id in visual.frame_ids
        }
        for visual in normalized_visuals:
            if (
                visual.duplicate_of is not None
                and visual.duplicate_of not in described_frame_ids
            ):
                visual.duplicate_of = None
                normalization_warnings.append(
                    "A duplicate visual target without a description was ignored."
                )
        analysis.instructor_visuals = normalized_visuals
        for group_name in (
            "topics",
            "concepts",
            "architecture_and_data_flows",
            "examples_and_commands",
            "relationships",
            "supplementary_explanations",
            "uncertainties",
        ):
            items = getattr(analysis, group_name)
            deduplicated, removed_count = self._deduplicate_traceable_items(items)
            setattr(analysis, group_name, deduplicated)
            analysis_metrics["redundancy_removed"] = (
                analysis_metrics.get("redundancy_removed", 0) + removed_count
            )
            if removed_count:
                normalization_warnings.append(
                    f"{removed_count} repeated item(s) were consolidated from {group_name}."
                )
        combined_flows, repeated_flows = self._deduplicate_traceable_items(
            [
                *analysis.architecture_and_data_flows,
                *analysis.relationships,
            ]
        )
        analysis.architecture_and_data_flows = []
        analysis.relationships = combined_flows
        analysis_metrics["redundancy_removed"] = (
            analysis_metrics.get("redundancy_removed", 0) + repeated_flows
        )
        if repeated_flows:
            normalization_warnings.append(
                f"{repeated_flows} repeated item(s) were consolidated from concept relationships."
            )
        analysis.instructor_visuals, duplicate_count = self._consolidate_visuals(
            analysis.instructor_visuals,
            frame_timestamps,
        )
        analysis_metrics["duplicate_visuals_consolidated"] = duplicate_count
        analysis_metrics["visual_descriptions_retained"] = len(
            analysis.instructor_visuals
        )
        analysis_metrics["redundancy_removed"] = (
            analysis_metrics.get("redundancy_removed", 0) + duplicate_count
        )
        if duplicate_count:
            normalization_warnings.append(
                f"{duplicate_count} duplicate visual description(s) were consolidated."
            )
        normalization_warnings[:] = list(dict.fromkeys(normalization_warnings))
        return analysis

    @staticmethod
    def _deduplicate_traceable_items(items: list[Any]) -> tuple[list[Any], int]:
        retained: list[Any] = []
        seen: dict[str, Any] = {}
        removed = 0
        for item in items:
            content = item.model_dump(
                mode="json",
                exclude={"source_chunk_ids", "frame_ids"},
            )
            key = json.dumps(content, ensure_ascii=False, sort_keys=True)
            existing = seen.get(key)
            if existing is None:
                seen[key] = item
                retained.append(item)
                continue
            existing.source_chunk_ids = list(dict.fromkeys(
                [*existing.source_chunk_ids, *item.source_chunk_ids]
            ))
            existing.frame_ids = list(dict.fromkeys(
                [*existing.frame_ids, *item.frame_ids]
            ))
            removed += 1
        return retained, removed

    def _consolidate_visuals(
        self,
        visuals: list[Phase10InstructorVisual],
        frame_timestamps: dict[str, str],
    ) -> tuple[list[Phase10InstructorVisual], int]:
        owner_by_frame: dict[str, Phase10InstructorVisual] = {}
        for visual in visuals:
            for frame_id in visual.frame_ids:
                owner_by_frame.setdefault(frame_id, visual)

        retained: list[Phase10InstructorVisual] = []
        by_signature: dict[str, Phase10InstructorVisual] = {}
        removed = 0
        for visual in visuals:
            signature_data = visual.model_dump(
                mode="json",
                exclude={
                    "frame_ids",
                    "timestamps",
                    "source_chunk_ids",
                    "duplicate_of",
                },
            )
            signature = json.dumps(signature_data, ensure_ascii=False, sort_keys=True)
            target = (
                owner_by_frame.get(visual.duplicate_of)
                if visual.duplicate_of is not None
                else None
            )
            target = target or by_signature.get(signature)
            if target is None or target is visual:
                visual.duplicate_of = None
                retained.append(visual)
                by_signature.setdefault(signature, visual)
                continue

            if target.title != visual.title:
                visual_title = f"Additional visible title: {visual.title}"
                target.visible_content = self._merge_unique_text(
                    target.visible_content,
                    [visual_title],
                )
            target.visible_content = self._merge_unique_text(
                target.visible_content,
                visual.visible_content,
            )
            target.relationships = self._merge_unique_text(
                target.relationships,
                visual.relationships,
            )
            target.frame_ids = list(dict.fromkeys(
                [*target.frame_ids, *visual.frame_ids]
            ))
            target.frame_ids.sort(
                key=lambda frame_id: (
                    self._timestamp_seconds(frame_timestamps[frame_id]),
                    frame_id,
                )
            )
            target.timestamps = [
                frame_timestamps[frame_id] for frame_id in target.frame_ids
            ]
            target.source_chunk_ids = list(dict.fromkeys(
                [*target.source_chunk_ids, *visual.source_chunk_ids]
            ))
            target.layout_description = self._merge_text_values(
                target.layout_description,
                visual.layout_description,
            )
            target.instructional_value = self._merge_text_values(
                target.instructional_value,
                visual.instructional_value,
            )
            target.uncertainty = self._merge_optional_text(
                target.uncertainty,
                visual.uncertainty,
            )
            classifications = {
                target.evidence_classification,
                visual.evidence_classification,
            }
            if "explained" in classifications:
                target.evidence_classification = "explained"
            elif "uncertain" in classifications:
                target.evidence_classification = "uncertain"
            else:
                target.evidence_classification = "mentioned"
            if target.visual_type != visual.visual_type:
                target.visible_content = self._merge_unique_text(
                    target.visible_content,
                    [f"Additional view type: {visual.visual_type}"],
                )
            for frame_id in visual.frame_ids:
                owner_by_frame[frame_id] = target
            removed += 1

        retained.sort(
            key=lambda visual: min(
                self._timestamp_seconds(timestamp)
                for timestamp in visual.timestamps
            )
        )
        return retained, removed

    @staticmethod
    def _merge_unique_text(existing: list[str], additions: list[str]) -> list[str]:
        merged = list(existing)
        seen = {
            re.sub(r"\W+", " ", item.casefold()).strip()
            for item in existing
        }
        for item in additions:
            key = re.sub(r"\W+", " ", item.casefold()).strip()
            if key and key not in seen:
                merged.append(item)
                seen.add(key)
        return merged

    @classmethod
    def _merge_text_values(cls, first: str, second: str) -> str:
        values = cls._merge_unique_text([], [first, second])
        return "; ".join(values)

    @classmethod
    def _merge_optional_text(cls, first: str | None, second: str | None) -> str | None:
        values = cls._merge_unique_text(
            [],
            [value for value in (first, second) if value],
        )
        return "; ".join(values) or None

    def _render_markdown(
        self,
        video_id: str,
        analysis: Phase10LectureAnalysis,
        validated: Phase10InputValidation,
        normalization_warnings: list[str],
        analysis_metrics: dict[str, int],
    ) -> tuple[str, str]:
        frame_timestamps = {
            visual.frame_id: visual.timestamp
            for chunk in validated.chunks
            for visual in chunk.visual_evidence
        }
        final_chunk = max(
            validated.chunks,
            key=lambda chunk: self._timestamp_range_bounds(chunk.time_range)[1],
        )
        duration = final_chunk.time_range.split(" - ", 1)[1]
        context_sections = [
            "# Lecture Context",
            "## 1. Lecture Overview\n\n"
            + f"**Title / subject:** {analysis.main_subject}\n\n"
            + f"**Duration:** {duration}\n\n"
            + f"**Purpose:** {analysis.purpose}\n\n"
            + analysis.overview
            + self._source_citations(
                analysis.overview_source_chunk_ids,
                None,
                [],
                frame_timestamps,
            ),
        ]
        sections = [
            (
                "## 2. Chronological Topics",
                self._render_topics(
                    analysis.topics,
                    analysis.concepts,
                    frame_timestamps,
                ),
            ),
            (
                "## 3. Concepts Actually Explained",
                self._render_concepts(analysis.concepts, frame_timestamps),
            ),
            (
                "## 4. Topics Mentioned",
                self._render_mentioned(analysis.topics, analysis.concepts, frame_timestamps),
            ),
            (
                "## 5. Visual Understanding",
                self._render_visuals(
                    analysis.instructor_visuals,
                    analysis_metrics,
                ),
            ),
            (
                "## 6. Examples and Demonstrations",
                self._render_examples(
                    analysis.concepts,
                    analysis.examples_and_commands,
                    frame_timestamps,
                    analysis_metrics,
                )
            ),
            (
                "## 7. Important Concept Relationships",
                self._render_notes(
                    [
                        *analysis.architecture_and_data_flows,
                        *analysis.relationships,
                    ],
                    frame_timestamps,
                    analysis_metrics,
                ),
            ),
            (
                "## 8. Minimal Supplementary Notes",
                self._render_supplementary(
                    analysis.topics,
                    analysis.concepts,
                    analysis.supplementary_explanations,
                    frame_timestamps,
                ),
            ),
            (
                "## 9. Uncertainties and Missing Evidence",
                self._render_uncertainties(
                    analysis.uncertainties,
                    analysis.instructor_visuals,
                    normalization_warnings,
                    frame_timestamps,
                ),
            ),
            (
                "## 10. Source References",
                self._render_source_index(validated),
            ),
        ]
        context_sections.extend(
            f"{heading}\n\n{body}"
            for heading, body in sections
            if body.strip()
        )
        context = "\n\n".join(context_sections).rstrip() + "\n"
        topics = "; ".join(topic.title for topic in self._chronological(analysis.topics))
        topic_instruction = (
            f"Lecture-specific focus: {topics}."
            if topics
            else "Use the lecture-specific topics and terminology in the context."
        )
        prompt = f"""# Claude Prompt

Read `lecture_context.md` completely and understand the lecture before writing. This is a text-only handoff; use its visual descriptions and source references rather than expecting image attachments. {topic_instruction}

Create comprehensive technical study notes from the evidence. Prioritize `explained` topics, preserve lecture order, and keep `mentioned` topics concise without inventing instruction. Treat supplementary notes as AI-generated context. Use the textual visual descriptions to faithfully recreate important instructor diagrams as editable Excalidraw diagrams; add improved diagrams only when they clarify an explained concept. Preserve labels, relationships, timestamps, and source references.

Do not invent unsupported content, repeat explanations, or add decorative diagrams. Keep uncertain evidence explicit.
"""
        context = self._remove_internal_paths(context, video_id)
        prompt = self._remove_internal_paths(prompt, video_id)
        if not context.strip() or not prompt.strip():
            raise ValidationError("Generated handoff Markdown must not be empty.")
        return context, prompt

    def _render_topics(
        self,
        items: list[Phase10LectureTopic],
        concepts: list[Phase10LectureConcept],
        frame_timestamps: dict[str, str],
    ) -> str:
        if not items:
            return ""
        explained_concepts = {
            re.sub(r"\W+", " ", concept.name.casefold()).strip()
            for concept in concepts
            if concept.evidence_classification == "explained"
        }
        lines = []
        for item in self._chronological(items):
            line = f"- **{item.title}** — `{item.evidence_classification}`"
            title_key = re.sub(r"\W+", " ", item.title.casefold()).strip()
            if (
                item.evidence_classification == "explained"
                and title_key not in explained_concepts
            ):
                line += f": {item.summary}"
            line += self._source_citations(
                item.source_chunk_ids,
                item.timestamp_range,
                item.frame_ids,
                frame_timestamps,
            )
            lines.append(line)
        return "\n".join(lines)

    def _render_concepts(
        self,
        items: list[Phase10LectureConcept],
        frame_timestamps: dict[str, str],
    ) -> str:
        sections = []
        for item in items:
            if item.evidence_classification != "explained":
                continue
            parts = [f"### {item.name}", item.explanation]
            if item.technical_details:
                parts.append(
                    "**Technical details:**\n\n"
                    + self._bullet_list(item.technical_details)
                )
            parts.append(
                self._source_citations(
                    item.source_chunk_ids,
                    item.timestamp_range,
                    item.frame_ids,
                    frame_timestamps,
                ).strip()
            )
            sections.append("\n\n".join(parts))
        return "\n\n".join(sections)

    def _render_mentioned(
        self,
        topics: list[Phase10LectureTopic],
        concepts: list[Phase10LectureConcept],
        frame_timestamps: dict[str, str],
    ) -> str:
        records: dict[tuple[str, str | None], dict[str, Any]] = {}
        for title, summary, time_range, chunk_ids, frame_ids in [
            *(
                (
                    topic.title,
                    topic.summary,
                    topic.timestamp_range,
                    topic.source_chunk_ids,
                    topic.frame_ids,
                )
                for topic in topics
                if topic.evidence_classification == "mentioned"
            ),
            *(
                (
                    concept.name,
                    concept.summary,
                    concept.timestamp_range,
                    concept.source_chunk_ids,
                    concept.frame_ids,
                )
                for concept in concepts
                if concept.evidence_classification == "mentioned"
            ),
        ]:
            title_key = re.sub(r"\W+", " ", title.casefold()).strip()
            record = records.setdefault(
                (title_key, time_range),
                {
                    "title": title,
                    "summaries": [],
                    "chunk_ids": [],
                    "frame_ids": [],
                },
            )
            record["summaries"] = self._merge_unique_text(
                record["summaries"],
                [summary],
            )
            record["chunk_ids"] = list(dict.fromkeys(
                [*record["chunk_ids"], *chunk_ids]
            ))
            record["frame_ids"] = list(dict.fromkeys(
                [*record["frame_ids"], *frame_ids]
            ))
        if not records:
            return ""
        rendered: list[str] = []
        for (_, time_range), record in records.items():
            summary = "; ".join(record["summaries"])
            rendered.append(
                f"- **{record['title']}:** {summary}"
                + self._source_citations(
                    record["chunk_ids"],
                    time_range,
                    record["frame_ids"],
                    frame_timestamps,
                )
            )
        return "\n".join(rendered)

    def _render_notes(
        self,
        items: list[Phase10TraceableNote],
        frame_timestamps: dict[str, str],
        analysis_metrics: dict[str, int] | None = None,
    ) -> str:
        if not items:
            return ""
        sections = []
        seen_details: set[str] = set()
        for item in items:
            detail_key = re.sub(r"\W+", " ", item.details.casefold()).strip()
            if detail_key in seen_details:
                if analysis_metrics is not None:
                    analysis_metrics["redundancy_removed"] = (
                        analysis_metrics.get("redundancy_removed", 0) + 1
                    )
                continue
            seen_details.add(detail_key)
            sections.append(
                f"- **{item.title}:** {item.details}"
                + self._source_citations(
                    item.source_chunk_ids,
                    item.timestamp_range,
                    item.frame_ids,
                    frame_timestamps,
                )
            )
        return "\n\n".join(sections)

    def _render_examples(
        self,
        concepts: list[Phase10LectureConcept],
        notes: list[Phase10TraceableNote],
        frame_timestamps: dict[str, str],
        analysis_metrics: dict[str, int],
    ) -> str:
        lines: list[str] = []
        seen: set[str] = set()
        for concept in concepts:
            if concept.evidence_classification != "explained":
                continue
            for example in concept.examples_and_commands:
                key = re.sub(r"\W+", " ", example.casefold()).strip()
                if key and key not in seen:
                    lines.append(f"- **{concept.name}:** {example}")
                    seen.add(key)
                elif key:
                    analysis_metrics["redundancy_removed"] = (
                        analysis_metrics.get("redundancy_removed", 0) + 1
                    )
        for note in notes:
            key = re.sub(r"\W+", " ", note.details.casefold()).strip()
            if key and key not in seen:
                lines.append(
                    f"- **{note.title}:** {note.details}"
                    + self._source_citations(
                        note.source_chunk_ids,
                        note.timestamp_range,
                        note.frame_ids,
                        frame_timestamps,
                    )
                )
                seen.add(key)
            elif key:
                analysis_metrics["redundancy_removed"] = (
                    analysis_metrics.get("redundancy_removed", 0) + 1
                )
        return "\n".join(lines)

    def _render_supplementary(
        self,
        topics: list[Phase10LectureTopic],
        concepts: list[Phase10LectureConcept],
        notes: list[Phase10TraceableNote],
        frame_timestamps: dict[str, str],
    ) -> str:
        lines = [
            f"- **AI-generated supplementary topic — {topic.title}:** {topic.summary}"
            + self._source_citations(
                topic.source_chunk_ids,
                topic.timestamp_range,
                topic.frame_ids,
                frame_timestamps,
            )
            for topic in topics
            if topic.evidence_classification == "supplementary"
        ]
        lines.extend(
            f"- **AI-generated clarification — {concept.name}:** "
            f"{concept.explanation or concept.summary}"
            + self._source_citations(
                concept.source_chunk_ids,
                concept.timestamp_range,
                concept.frame_ids,
                frame_timestamps,
            )
            for concept in concepts
            if concept.evidence_classification == "supplementary"
        )
        lines.extend(
            f"- **AI-generated clarification — {note.title}:** {note.details}"
            + self._source_citations(
                note.source_chunk_ids,
                note.timestamp_range,
                note.frame_ids,
                frame_timestamps,
            )
            for note in notes
        )
        return "\n\n".join(lines)

    def _render_visuals(
        self,
        items: list[Phase10InstructorVisual],
        analysis_metrics: dict[str, int],
    ) -> str:
        if not items:
            return ""
        sections = []
        seen_visible_content: set[str] = set()
        seen_relationships: set[str] = set()
        for item in items:
            parts = [
                f"### {item.title} — {item.visual_type}; "
                f"`{item.evidence_classification}`"
            ]
            visible_content = []
            for value in item.visible_content:
                key = re.sub(r"\W+", " ", value.casefold()).strip()
                if key and key not in seen_visible_content:
                    visible_content.append(value)
                    seen_visible_content.add(key)
                elif key:
                    analysis_metrics["redundancy_removed"] = (
                        analysis_metrics.get("redundancy_removed", 0) + 1
                    )
            if visible_content:
                parts.append("**Visible content:** " + "; ".join(visible_content))
            relationships = []
            for value in item.relationships:
                key = re.sub(r"\W+", " ", value.casefold()).strip()
                if key and key not in seen_relationships:
                    relationships.append(value)
                    seen_relationships.add(key)
                elif key:
                    analysis_metrics["redundancy_removed"] = (
                        analysis_metrics.get("redundancy_removed", 0) + 1
                    )
            if relationships:
                parts.append("**Relationships / flow:** " + "; ".join(relationships))
            if item.layout_description:
                parts.append("**Layout:** " + item.layout_description)
            if item.instructional_value:
                parts.append("**Instructional value:** " + item.instructional_value)
            if item.uncertainty:
                parts.append("**Uncertainty:** " + item.uncertainty)
            refs = ", ".join(
                f"`{frame_id}` at {timestamp}"
                for frame_id, timestamp in zip(item.frame_ids, item.timestamps)
            )
            parts.append(
                f"**Sources:** chunks {', '.join(f'`{chunk_id}`' for chunk_id in item.source_chunk_ids)}; "
                f"frames {refs}"
            )
            sections.append("\n\n".join(part for part in parts if part))
        return "\n\n".join(sections)

    def _render_uncertainties(
        self,
        notes: list[Phase10TraceableNote],
        visuals: list[Phase10InstructorVisual],
        normalization_warnings: list[str],
        frame_timestamps: dict[str, str],
    ) -> str:
        lines = [
            self._render_notes(notes, frame_timestamps)
        ] if notes else []
        lines.extend(
            f"- Visual interpretation for {', '.join(visual.frame_ids)} is uncertain: "
            f"{visual.uncertainty}"
            for visual in visuals
            if visual.evidence_classification == "uncertain" and visual.uncertainty
        )
        lines.extend(f"- {warning}" for warning in normalization_warnings)
        return "\n\n".join(line for line in lines if line)

    @staticmethod
    def _render_source_index(validated: Phase10InputValidation) -> str:
        lines = [
            f"- Chunk `{chunk.chunk_id}` — {chunk.time_range}"
            for chunk in validated.chunks
        ]
        frame_records: dict[str, tuple[str, set[str]]] = {}
        for chunk in validated.chunks:
            for visual in chunk.visual_evidence:
                entry = frame_records.setdefault(
                    visual.frame_id,
                    (visual.timestamp, set()),
                )
                entry[1].add(chunk.chunk_id)
        lines.extend(
            f"- Frame `{frame_id}` at {timestamp} — chunks "
            f"{', '.join(f'`{chunk_id}`' for chunk_id in sorted(chunk_ids))}"
            for frame_id, (timestamp, chunk_ids) in sorted(
                frame_records.items(),
                key=lambda pair: (
                    Phase10HandoffService._timestamp_seconds(pair[1][0]),
                    pair[0],
                ),
            )
        )
        return "\n".join(lines)

    def _source_citations(
        self,
        chunk_ids: list[str],
        timestamp_range: str | None,
        frame_ids: list[str],
        frame_timestamps: dict[str, str],
    ) -> str:
        parts = []
        if chunk_ids:
            parts.append("chunks " + ", ".join(f"`{item}`" for item in chunk_ids))
        if timestamp_range:
            parts.append(f"time {timestamp_range}")
        if frame_ids:
            parts.append("frames " + ", ".join(
                f"`{item}` at {frame_timestamps[item]}"
                if item in frame_timestamps
                else f"`{item}`"
                for item in frame_ids
            ))
        return "\n\n**Sources:** " + "; ".join(parts) if parts else ""

    @staticmethod
    def _bullet_list(items: list[str]) -> str:
        return "\n".join(f"- {item}" for item in items)

    def _chronological(self, items: list[Phase10LectureTopic]) -> list[Phase10LectureTopic]:
        return sorted(
            items,
            key=lambda item: (
                self._timestamp_seconds(
                    (item.timestamp_range or "").split(" - ", 1)[0]
                )
                if item.timestamp_range
                else float("inf"),
                item.title,
            ),
        )

    def _stage_and_install(
        self,
        video_id: str,
        context: str,
        prompt: str,
        job_id: str,
        status: Phase10HandoffStatus,
        preserve_existing_simplified: bool,
    ) -> _HandoffInstall:
        video_directory = self.video_directory(video_id)
        target = self.handoff_directory(video_id)
        staging = video_directory / f".claude_handoff.{uuid4().hex}.staging"
        backup = video_directory / f".claude_handoff.{uuid4().hex}.backup"
        staging.mkdir()
        try:
            (staging / "lecture_context.md").write_text(context, encoding="utf-8")
            (staging / "claude_prompt.md").write_text(prompt, encoding="utf-8")
            (staging / "handoff_status.json").write_text(
                status.model_dump_json(indent=2),
                encoding="utf-8",
            )
            if (
                not (staging / "lecture_context.md").read_text(encoding="utf-8").strip()
                or not (staging / "claude_prompt.md").read_text(encoding="utf-8").strip()
            ):
                raise ValidationError("Generated handoff Markdown must not be empty.")
            if (staging / "images").exists():
                raise ValidationError("The optimized handoff must not contain image attachments.")
            install = self._install_staged_directory(
                target,
                staging,
                backup,
                video_id,
                job_id,
                preserve_existing_simplified,
            )
            return install
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    def _install_staged_directory(
        self,
        target: Path,
        staging: Path,
        backup: Path,
        video_id: str,
        job_id: str,
        preserve_existing_simplified: bool,
    ) -> _HandoffInstall:
        moved_existing = False
        archive_legacy = False
        if target.exists():
            archive_legacy = not preserve_existing_simplified
            if archive_legacy:
                legacy_directory = self.video_directory(video_id) / (
                    f"claude_handoff_legacy_phase12_{job_id.rsplit(':', 1)[-1][:8]}"
                )
                backup = legacy_directory
            os.replace(target, backup)
            moved_existing = True
        try:
            os.replace(staging, target)
        except OSError:
            if moved_existing and backup.exists():
                os.replace(backup, target)
            raise
        return _HandoffInstall(
            backup_path=backup if moved_existing else None,
            backup_is_legacy=archive_legacy,
        )

    def _finalize_install(self, installation: _HandoffInstall) -> None:
        if installation.backup_path is not None and not installation.backup_is_legacy:
            try:
                shutil.rmtree(installation.backup_path)
            except OSError:
                logger.warning(
                    "Could not remove the replaced simplified handoff backup.",
                    exc_info=True,
                )

    def _rollback_install(
        self,
        video_id: str,
        installation: _HandoffInstall,
    ) -> None:
        target = self.handoff_directory(video_id)
        if target.exists():
            shutil.rmtree(target)
        if installation.backup_path is not None and installation.backup_path.exists():
            os.replace(installation.backup_path, target)

    async def _inspect(self, video_id: str) -> dict[str, Any]:
        validated = await self._validator.validate(video_id)
        preview_path = (
            self.video_directory(video_id)
            / "ai_input"
            / "ai_input_preview.md"
        )
        blockers: list[str] = []
        try:
            preview = preview_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            preview = ""
            blockers.append(
                "Phase 9.1 ai_input_preview.md is missing, unreadable, or not UTF-8."
            )
        if not preview.strip():
            blockers.append("Phase 9.1 ai_input_preview.md is empty.")
        else:
            expected_preview_title = f"# AI Evidence Preview: {video_id}"
            if preview.splitlines()[0].strip() != expected_preview_title:
                blockers.append(
                    "Phase 9.1 ai_input_preview.md does not match the requested video."
                )
        source_payload = self._read_json(
            self.video_directory(video_id) / "ai_input" / "ai_input_chunks.json"
        )
        if source_payload is None:
            raise EvidenceAlignmentError("Phase 9.1 ai_input_chunks.json could not be read.")
        source_status = source_payload.get("status")

        warnings = list(validated.warnings)
        if source_status != "completed":
            blockers.append(
                "Phase 9.1 ai_input_chunks.json must have completed status."
            )
        if not validated.chunks:
            blockers.append("Phase 9.1 contains no lecture chunks.")
        transcript_segment_count = sum(len(chunk.transcript) for chunk in validated.chunks)
        if transcript_segment_count == 0:
            blockers.append("Phase 9.1 contains no timestamped transcript segments.")
        transcript_character_count = sum(
            len(segment.text)
            for chunk in validated.chunks
            for segment in chunk.transcript
        )

        manifest_by_frame: dict[str, Any] = {}
        for entry in validated.manifest.images:
            if not _FRAME_ID_RE.fullmatch(entry.frame_id):
                blockers.append("Phase 9.1 contains an invalid frame ID.")
                continue
            existing = manifest_by_frame.get(entry.frame_id)
            if existing is not None and (
                existing.timestamp != entry.timestamp
                or existing.relative_path != entry.relative_path
            ):
                blockers.append(
                    f"Image manifest frame '{entry.frame_id}' has conflicting entries."
                )
            manifest_by_frame.setdefault(entry.frame_id, entry)

        frame_metadata: dict[str, dict[str, Any]] = {}
        for chunk in validated.chunks:
            for visual in chunk.visual_evidence:
                if not _FRAME_ID_RE.fullmatch(visual.frame_id):
                    blockers.append("Phase 9.1 contains an invalid frame ID.")
                    continue
                manifest_entry = manifest_by_frame.get(visual.frame_id)
                if manifest_entry is None:
                    blockers.append(
                        f"Frame '{visual.frame_id}' is missing from the Phase 9.1 image manifest."
                    )
                    continue
                if self._timestamp_seconds(manifest_entry.timestamp) != self._timestamp_seconds(
                    visual.timestamp
                ):
                    blockers.append(
                        f"Frame '{visual.frame_id}' has conflicting source timestamps."
                    )
                record = frame_metadata.setdefault(
                    visual.frame_id,
                    {
                        "timestamp": visual.timestamp,
                        "ocr_texts": [],
                        "chunk_ids": set(),
                    },
                )
                if visual.ocr_text and visual.ocr_text not in record["ocr_texts"]:
                    record["ocr_texts"].append(visual.ocr_text)
                record["chunk_ids"].add(chunk.chunk_id)
                if not visual.image.available:
                    warnings.append(
                        f"Selected frame '{visual.frame_id}' is marked unavailable."
                    )

        if not frame_metadata:
            blockers.append("Phase 9.1 contains no selected frame references.")
        resolved = self._resolver.resolve(validated)
        resolved_by_frame: dict[str, Phase10ResolvedImage] = {}
        for resolved_chunk in resolved.chunks:
            for image in resolved_chunk.images:
                previous = resolved_by_frame.get(image.frame_id)
                if previous is None or (
                    image.validation_status == "resolved"
                    and previous.validation_status != "resolved"
                ):
                    resolved_by_frame[image.frame_id] = image
        missing_image_count = sum(
            item.validation_status == "missing"
            for item in resolved_by_frame.values()
        )
        invalid_image_count = sum(
            item.validation_status not in {"resolved", "missing"}
            for item in resolved_by_frame.values()
        )
        for frame_id in frame_metadata:
            outcome = resolved_by_frame.get(frame_id)
            if outcome is None or outcome.validation_status != "resolved":
                blockers.append(
                    f"Selected frame '{frame_id}' is missing or invalid and cannot be attached."
                )
                if outcome is not None and outcome.warning_message:
                    warnings.append(f"Frame {frame_id}: {outcome.warning_message}")

        try:
            prepared = self._builder.build_lecture(
                validated,
                resolved,
                include_image_payloads=False,
            )
        except (OSError, ValueError) as exc:
            blockers.append("Chronological lecture evidence could not be prepared safely.")
            logger.warning(
                "Could not prepare Phase 9.1 evidence for video %s: %s",
                video_id,
                type(exc).__name__,
            )
            prepared = PreparedLectureInput(
                evidence_text="",
                input_items=[],
                resolved_images=[],
            )
        estimated_input_tokens = self._estimate_input_tokens(
            prepared,
            len(prepared.resolved_images),
        )
        ocr_character_count = sum(
            len(ocr_text)
            for record in frame_metadata.values()
            for ocr_text in record["ocr_texts"]
        )
        return {
            "validated": validated,
            "resolved": resolved,
            "prepared": prepared,
            "source_status": source_status if isinstance(source_status, str) else None,
            "frame_metadata": frame_metadata,
            "transcript_segment_count": transcript_segment_count,
            "transcript_character_count": transcript_character_count,
            "ocr_character_count": ocr_character_count,
            "missing_image_count": missing_image_count,
            "invalid_image_count": invalid_image_count,
            "estimated_input_tokens": estimated_input_tokens,
            "blockers": list(dict.fromkeys(blockers)),
            "warnings": list(dict.fromkeys(warnings)),
        }

    @staticmethod
    def _validate_copied_image(path: Path) -> None:
        if not path.is_file() or path.stat().st_size <= 0:
            raise ImageResolverError("A copied selected frame image is empty or missing.")
        try:
            with Image.open(path) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise ImageResolverError(
                        "A copied selected frame image has an unsupported format."
                    )
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
            raise ImageResolverError(
                "A copied selected frame image is unreadable or corrupted."
            ) from exc

    def _remove_internal_paths(self, content: str, video_id: str) -> str:
        paths = {
            self.video_directory(video_id),
            Path(self._settings.upload_directory).expanduser().resolve(),
            Path(self._settings.workspace_root).expanduser().resolve(),
        }
        for path in sorted(paths, key=lambda item: len(str(item)), reverse=True):
            for value in {str(path), path.as_posix(), str(path).replace("/", "\\")}:
                content = re.sub(
                    re.escape(value),
                    "[internal path omitted]",
                    content,
                    flags=re.IGNORECASE,
                )
        return content

    def _current_handoff_available(self, video_id: str) -> bool:
        payload = self._load_status_payload(video_id)
        if (
            payload is None
            or payload.get("schema_version") not in _SUPPORTED_STATUS_VERSIONS
            or payload.get("last_successful_generation", 0) < 1
            or payload.get("artifact_available") is not True
        ):
            return False
        return self._handoff_files_valid(video_id, payload)

    def _previous_context_metric(self, video_id: str, key: str) -> int | None:
        if not self._current_handoff_available(video_id):
            return None
        payload = self._load_status_payload(video_id)
        if payload is None:
            return None
        metrics = payload.get("context_metrics")
        if not isinstance(metrics, dict):
            return None
        value = metrics.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def _load_status_payload(self, video_id: str) -> dict[str, Any] | None:
        payload = self._read_json(self.status_path(video_id))
        if (
            payload is not None
            and payload.get("schema_version") in _SUPPORTED_STATUS_VERSIONS
        ):
            return payload
        fallback = self._read_json(self._fallback_status_path(video_id))
        if (
            fallback is not None
            and fallback.get("schema_version") in _SUPPORTED_STATUS_VERSIONS
        ):
            return fallback
        legacy = self._read_json(self._legacy_status_path(video_id))
        if (
            legacy is not None
            and legacy.get("schema_version") in _SUPPORTED_STATUS_VERSIONS
        ):
            return legacy
        return None

    def _handoff_files_valid(self, video_id: str, payload: dict[str, Any]) -> bool:
        directory = self.handoff_directory(video_id)
        context_path = directory / "lecture_context.md"
        prompt_path = directory / "claude_prompt.md"
        try:
            if not context_path.read_text(encoding="utf-8").strip():
                return False
            if not prompt_path.read_text(encoding="utf-8").strip():
                return False
        except OSError:
            return False
        frame_ids = payload.get("frame_ids", [])
        if not isinstance(frame_ids, list) or not frame_ids:
            return False
        if payload.get("schema_version") == _STATUS_VERSION:
            metrics = payload.get("visual_metrics", {})
            if (
                payload.get("image_count") != 0
                or not isinstance(metrics, dict)
                or metrics.get("images_attached_to_claude") != 0
                or (directory / "images").exists()
            ):
                return False
            return all(
                isinstance(frame_id, str) and _FRAME_ID_RE.fullmatch(frame_id)
                for frame_id in frame_ids
            )
        image_directory = directory / "images"
        for frame_id in frame_ids:
            if not isinstance(frame_id, str) or not _FRAME_ID_RE.fullmatch(frame_id):
                return False
            image_paths = list(image_directory.glob(f"{frame_id}.*"))
            if len(image_paths) != 1:
                return False
            try:
                self._validate_copied_image(image_paths[0])
            except ImageResolverError:
                return False
        return True

    def _save_status(self, status: Phase10HandoffStatus) -> None:
        canonical_path = self.status_path(status.video_id)
        canonical_payload = self._read_json(canonical_path)
        if (
            canonical_payload is not None
            and canonical_payload.get("schema_version") in _SUPPORTED_STATUS_VERSIONS
        ):
            path = canonical_path
        else:
            path = self._fallback_status_path(status.video_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp_path.write_text(status.model_dump_json(indent=2), encoding="utf-8")
            last_error: OSError | None = None
            for attempt in range(3):
                try:
                    os.replace(temp_path, path)
                    return
                except PermissionError as exc:
                    last_error = exc
                    if attempt < 2:
                        time.sleep(0.05 * (attempt + 1))
            if last_error is not None:
                raise last_error
        finally:
            if temp_path.exists():
                temp_path.unlink()

    def _remove_fallback_status(self, video_id: str) -> None:
        for path in (
            self._fallback_status_path(video_id),
            self._legacy_status_path(video_id),
        ):
            try:
                path.unlink()
            except FileNotFoundError:
                continue
            except OSError:
                logger.warning(
                    "Could not remove temporary handoff status for video %s",
                    video_id,
                    exc_info=True,
                )

    def _acquire_lock(self, video_id: str, job_id: str) -> None:
        directory = self.video_directory(video_id)
        directory.mkdir(parents=True, exist_ok=True)
        lock_path = directory / ".claude_handoff.active.lock"
        for _ in range(2):
            try:
                descriptor = os.open(
                    lock_path,
                    os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                    0o600,
                )
            except FileExistsError:
                if self._lock_is_active(video_id):
                    raise ConflictError("Claude handoff generation is already active.")
                try:
                    lock_path.unlink()
                except OSError as exc:
                    raise ConflictError(
                        "A stale Claude handoff lock could not be recovered."
                    ) from exc
                continue
            try:
                os.write(descriptor, f"{os.getpid()}\n{job_id}".encode("utf-8"))
            finally:
                os.close(descriptor)
            return
        raise ConflictError("Claude handoff generation is already active.")

    def _release_lock(self, video_id: str, job_id: str) -> None:
        lock_path = self.video_directory(video_id) / ".claude_handoff.active.lock"
        try:
            contents = lock_path.read_text(encoding="utf-8")
            if job_id in contents:
                lock_path.unlink()
        except FileNotFoundError:
            return
        except OSError:
            logger.exception("Could not release handoff lock for video %s", video_id)

    def _lock_is_active(self, video_id: str) -> bool:
        lock_path = self.video_directory(video_id) / ".claude_handoff.active.lock"
        try:
            contents = lock_path.read_text(encoding="utf-8")
            process_id = int(contents.splitlines()[0])
        except (OSError, ValueError, IndexError):
            return False
        try:
            os.kill(process_id, 0)
        except PermissionError:
            return True
        except OSError:
            return False
        return True

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any] | None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError):
            logger.warning("Could not read internal JSON artifact %s", path.name)
            return None
        return payload if isinstance(payload, dict) else None

    @classmethod
    def _normalize_timestamp_range(cls, value: str) -> str | None:
        cleaned = value.strip().strip("`[]() ")
        if not cleaned:
            return None
        parts = re.split(r"\s*(?:-|–|—|to)\s*", cleaned, maxsplit=1, flags=re.IGNORECASE)
        if len(parts) == 1:
            return cls._normalize_timestamp(parts[0])
        if len(parts) != 2:
            raise ValueError("Invalid timestamp range.")
        start = cls._normalize_timestamp(parts[0])
        end = cls._normalize_timestamp(parts[1])
        if cls._timestamp_seconds(end) < cls._timestamp_seconds(start):
            raise ValueError("Reversed timestamp range.")
        return f"{start} - {end}"

    @staticmethod
    def _normalize_timestamp(value: str) -> str:
        cleaned = value.strip().strip("`[]() ")
        components = cleaned.split(":")
        if len(components) not in {1, 2, 3}:
            raise ValueError("Invalid timestamp.")
        if any(not component for component in components):
            raise ValueError("Invalid timestamp.")
        if not re.fullmatch(r"\d+(?:\.\d+)?", components[-1]):
            raise ValueError("Invalid seconds.")
        if any(not component.isdigit() for component in components[:-1]):
            raise ValueError("Invalid timestamp component.")

        try:
            if len(components) == 3:
                hours = int(components[0])
                minutes = int(components[1])
                seconds = Decimal(components[2])
                if minutes >= 60 or seconds >= 60:
                    raise ValueError("Timestamp component is out of range.")
                total_seconds = Decimal(hours * 3600 + minutes * 60) + seconds
            elif len(components) == 2:
                minutes = int(components[0])
                seconds = Decimal(components[1])
                if seconds >= 60:
                    raise ValueError("Timestamp seconds are out of range.")
                total_seconds = Decimal(minutes * 60) + seconds
            else:
                total_seconds = Decimal(components[0])
        except InvalidOperation as exc:
            raise ValueError("Invalid timestamp value.") from exc

        hours = int(total_seconds // 3600)
        remaining = total_seconds - Decimal(hours * 3600)
        minutes = int(remaining // 60)
        seconds = remaining - Decimal(minutes * 60)
        seconds_text = format(seconds, "f")
        if "." in seconds_text:
            whole_seconds, fractional = seconds_text.split(".", 1)
            seconds_text = f"{int(whole_seconds):02d}.{fractional.rstrip('0')}"
            if seconds_text.endswith("."):
                seconds_text = seconds_text[:-1]
        else:
            seconds_text = f"{int(seconds_text):02d}"
        normalized = f"{hours:02d}:{minutes:02d}:{seconds_text}"
        if not _TIMESTAMP_RE.fullmatch(normalized):
            raise ValueError("Invalid normalized timestamp.")
        return normalized

    @staticmethod
    def _timestamp_range_bounds(value: str) -> tuple[float, float]:
        parts = value.split(" - ", 1)
        if len(parts) == 1:
            timestamp = Phase10HandoffService._timestamp_seconds(parts[0])
            return timestamp, timestamp
        return (
            Phase10HandoffService._timestamp_seconds(parts[0]),
            Phase10HandoffService._timestamp_seconds(parts[1]),
        )

    @staticmethod
    def _timestamp_seconds(timestamp: str) -> float:
        if not _TIMESTAMP_RE.fullmatch(timestamp):
            return 0.0
        hours, minutes, seconds = timestamp.split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    @staticmethod
    def _validate_video_id(video_id: str) -> None:
        if not _VIDEO_ID_RE.fullmatch(video_id):
            raise NotFoundError(f"Video '{video_id}' not found.")

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)
