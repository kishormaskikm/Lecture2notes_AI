"""Generate and safely persist the two-file Phase 12 Claude handoff."""

from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import ValidationError as PydanticValidationError

from app.core.config import Settings
from app.domain.exceptions import ConflictError, NotFoundError
from app.schemas.phase11 import (
    Phase11SynthesisArtifact,
    Phase11SourceReference,
    Phase11SupplementaryExplanation,
)
from app.schemas.phase12_handoff import (
    Phase12FileMetadata,
    Phase12HandoffStatus,
    Phase12PreflightResponse,
    Phase12SizeSummary,
)
from app.services.phase11_synthesis import Phase11SynthesisService

logger = logging.getLogger(__name__)
_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_STATUS_VERSION = "12.0"


class Phase12HandoffService:
    """Render a validated Phase 11 artifact as two downloadable Markdown files."""

    def __init__(
        self,
        settings: Settings,
        synthesis_service: Phase11SynthesisService | None = None,
    ) -> None:
        self._settings = settings
        self._synthesis = synthesis_service or Phase11SynthesisService(settings)

    def handoff_directory(self, video_id: str) -> Path:
        self._validate_video_id(video_id)
        return self._synthesis.synthesis_directory(video_id).parent / "claude_handoff"

    def preflight(self, video_id: str) -> Phase12PreflightResponse:
        self._validate_video_id(video_id)
        artifact = self._synthesis.load_artifact(video_id)
        status = self.load_status(video_id)
        available = self._has_complete_handoff(video_id)
        return Phase12PreflightResponse(
            video_id=video_id,
            ready=artifact is not None,
            synthesis_available=artifact is not None,
            synthesis_schema_version=artifact.schema_version if artifact else None,
            synthesis_generation=artifact.generation if artifact else None,
            existing_handoff_available=available,
            existing_generation=status.last_successful_generation if available else None,
            warning=(
                None
                if artifact is not None
                else "A valid Phase 11 synthesis is unavailable. Complete Phase 11 first."
            ),
        )

    def load_status(self, video_id: str) -> Phase12HandoffStatus:
        self._validate_video_id(video_id)
        payload = self._read_json(self.handoff_directory(video_id) / "handoff_status.json")
        if payload is None:
            return Phase12HandoffStatus(
                video_id=video_id,
                status="not_generated",
            )
        if payload.get("schema_version") != _STATUS_VERSION:
            logger.warning("Ignoring unsupported Phase 12 handoff status for video %s", video_id)
            return Phase12HandoffStatus(
                video_id=video_id,
                status="not_generated",
            )
        try:
            status = Phase12HandoffStatus.model_validate(payload)
        except PydanticValidationError:
            logger.warning("Ignoring invalid Phase 12 handoff status for video %s", video_id)
            return Phase12HandoffStatus(
                video_id=video_id,
                status="not_generated",
            )
        if status.video_id != video_id:
            logger.warning("Ignoring mismatched Phase 12 handoff status for video %s", video_id)
            return Phase12HandoffStatus(video_id=video_id, status="not_generated")
        if status.status == "generating" and not self._lock_is_active(
            video_id, status.job_id
        ):
            status.status = "failed"
            status.last_error = "Handoff generation was interrupted before completion."
            status.updated_at = self._now()
            self._save_status(status)
        return status

    def generate(self, video_id: str) -> Phase12HandoffStatus:
        """Generate both files from Phase 11 only; never rerun earlier phases."""
        self._validate_video_id(video_id)
        artifact = self._synthesis.load_artifact(video_id)
        if artifact is None:
            raise NotFoundError(
                "A valid Phase 11 synthesis is unavailable. Complete Phase 11 before "
                "generating the Claude handoff."
            )

        directory = self.handoff_directory(video_id)
        directory.mkdir(parents=True, exist_ok=True)
        job_id = f"phase12:{video_id}:{uuid4().hex}"
        self._acquire_lock(video_id, job_id)

        previous = self.load_status(video_id)
        attempted_generation = previous.last_successful_generation + 1
        status = Phase12HandoffStatus(
            video_id=video_id,
            status="generating",
            job_id=job_id,
            generation=attempted_generation,
            last_successful_generation=previous.last_successful_generation,
            source_synthesis_generation=artifact.generation,
            files=previous.files,
            size_summary=previous.size_summary,
            generated_at=previous.generated_at,
            updated_at=self._now(),
        )
        try:
            self._save_status(status)
            context = self._render_context(artifact)
            prompt = self._render_prompt(artifact)
            if not context.strip() or not prompt.strip():
                raise ValueError("Rendered handoff files must not be empty.")
            metrics = self._size_summary(context, prompt)
            self._replace_handoff_pair(
                {
                    directory / "lecture_context.md": context,
                    directory / "claude_prompt.md": prompt,
                }
            )
            now = self._now()
            status.status = "completed"
            status.last_successful_generation = attempted_generation
            status.files = {
                metrics.lecture_context.file_name: metrics.lecture_context,
                metrics.claude_prompt.file_name: metrics.claude_prompt,
            }
            status.size_summary = metrics
            status.generated_at = now
            status.updated_at = now
            status.last_error = None
            self._save_status(status)
            return status
        except Exception:
            logger.exception("Phase 12 handoff generation failed for video %s", video_id)
            status.status = "failed"
            status.updated_at = self._now()
            status.last_error = (
                "Handoff generation failed. Previously generated files were retained."
            )
            try:
                self._save_status(status)
            except OSError:
                logger.exception("Could not persist failed Phase 12 status for video %s", video_id)
            raise
        finally:
            self._release_lock(video_id, job_id)

    def load_file(self, video_id: str, file_name: str) -> str:
        self._validate_video_id(video_id)
        if file_name not in {"lecture_context.md", "claude_prompt.md"}:
            raise NotFoundError("The requested handoff file is not available.")
        path = self.handoff_directory(video_id) / file_name
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise NotFoundError("The requested handoff file is not available.") from exc
        if not content.strip():
            raise NotFoundError("The requested handoff file is not available.")
        return content

    def _render_context(self, artifact: Phase11SynthesisArtifact) -> str:
        content = artifact.content
        sections = [
            f"# Lecture Context\n\n"
            f"- Video ID: `{artifact.video_id}`\n"
            f"- Synthesis schema: `{artifact.schema_version}`\n"
            f"- Synthesis generation: {artifact.generation}\n"
            f"- Synthesis status: **{artifact.status}**\n"
            f"- Generated: {artifact.generated_at.isoformat()}\n"
            f"- Evidence completeness: **{artifact.evidence_completeness}**\n"
            f"- Source chunks: {self._inline_code_list(artifact.source_chunk_ids)}\n"
        ]
        if artifact.incomplete_chunk_ids:
            sections.append(
                "## Incomplete Evidence\n\n"
                "This synthesis is partial. These chunk analyses were missing, failed, "
                "incomplete, or invalid:\n\n"
                f"{self._bullet_list(artifact.incomplete_chunk_ids)}"
            )
        if artifact.warnings:
            sections.append(
                "### Source warnings\n\n" + self._bullet_list(artifact.warnings)
            )

        sections.extend(
            [
                "## Lecture Overview\n\n" + content.overview,
                "## Synthesis Model and Usage Metadata\n\n"
                + self._render_usage(artifact),
                "## Topic Hierarchy\n\n" + self._render_topics(content.topic_hierarchy),
                "## Ordered Outline\n\n" + self._numbered_list(content.ordered_outline),
                "## Detailed Concepts\n\n" + self._render_concepts(content.concepts),
                "## Architecture and Data Flows\n\n"
                + self._render_architecture(content.architecture_and_data_flows),
                "## Concept Relationships\n\n"
                + self._render_relationships(content.relationships),
                "## Original Instructor Diagrams\n\n"
                + self._render_instructor_diagrams(content.original_instructor_diagrams),
                "## AI-Recommended Diagram Improvements\n\n"
                + self._render_recommended_diagrams(content.recommended_improved_diagrams),
                "## Practical Use Cases\n\n" + self._render_use_cases(content.practical_use_cases),
                "## Trade-offs and Limitations\n\n"
                + self._render_tradeoffs(content.tradeoffs_and_limitations),
                "## Best Practices\n\n" + self._render_best_practices(content.best_practices),
                "## Key Takeaways\n\n" + self._bullet_list(content.key_takeaways),
                "## Interview Questions and Answers\n\n"
                + self._render_interview_questions(content.interview_questions_and_answers),
                "## Revision Questions\n\n" + self._numbered_list(content.revision_questions),
                "## Source Index\n\n" + self._render_source_index(content.source_index),
                "## Supplementary AI Explanations\n\n"
                + self._render_supplementary_explanations(
                    content.supplementary_explanations
                ),
                "## Uncertainties, Contradictions, and Evidence Gaps\n\n"
                + self._render_uncertainties(content.uncertainties_and_evidence_gaps),
            ]
        )
        return "\n\n".join(sections).rstrip() + "\n"

    def _render_prompt(self, artifact: Phase11SynthesisArtifact) -> str:
        content = artifact.content
        topics = [
            topic.title
            for topic in sorted(content.topic_hierarchy, key=lambda item: item.order)
        ]
        if not topics:
            topics = content.ordered_outline
        topic_section = self._bullet_list(topics)
        concepts = self._bullet_list([concept.name for concept in content.concepts])
        instructor_diagrams = self._prompt_diagram_list(
            [
                (diagram.title, diagram.description, diagram.source_refs)
                for diagram in content.original_instructor_diagrams
            ]
        )
        improved_diagrams = self._prompt_diagram_list(
            [
                (diagram.title, diagram.purpose, diagram.based_on_sources)
                for diagram in content.recommended_improved_diagrams
            ]
        )
        evidence_note = (
            "The synthesis reports incomplete evidence for "
            + ", ".join(f"`{chunk_id}`" for chunk_id in artifact.incomplete_chunk_ids)
            + ". Keep those gaps visible; do not infer missing lecture content."
            if artifact.incomplete_chunk_ids
            else "The synthesis marks its source evidence as complete; still avoid "
            "claims not supported by the context."
        )
        return f"""# Claude Instructions for This Lecture

## Source and evidence

Read `lecture_context.md` completely before generating notes. Treat it as the primary source of lecture knowledge. Preserve the instructor's explanations, terminology, examples, commands, and technical details. Do not invent lecture content. Clearly distinguish instructor-provided material from supplementary explanations and AI-recommended diagram ideas.

{evidence_note}

## Lecture-specific topic map

The synthesis identifies these lecture topics:

{topic_section}

Important concepts covered:

{concepts}

## Lecture-specific diagram inventory

### Instructor diagrams to recreate faithfully

{instructor_diagrams}

Recreate these diagrams with editable Excalidraw elements. Use their source timestamps and frame IDs in `lecture_context.md` to understand the original. Preserve labels, components, relationships, sequence, and data flow. Do not redesign instructor diagrams unnecessarily.

### AI-recommended improvements (not instructor-provided)

{improved_diagrams}

Create these only if they genuinely improve understanding. Label each as an AI-recommended improvement and never present it as an instructor diagram.

## Deliverables and diagram workflow

Produce comprehensive, technically detailed study notes—not a shallow summary. Explain concepts, internals, mechanisms, examples, code, commands, architecture, data flows, and concept dependencies. Organize topics logically and remove unnecessary repetition without dropping unique details.

Use the Excalidraw connector to create editable diagrams. Place each diagram near the explanation it supports. Include source timestamps and frame references where useful. Avoid decorative or redundant diagrams. If the connector is unavailable, state that clearly rather than claiming diagrams were created.

Retain uncertainty, contradictions, and evidence gaps. Do not resolve them by guessing. Preserve the distinction between source-backed lecture content and supplementary study explanations throughout the notes.
"""

    def _render_topics(self, topics: list[Any]) -> str:
        if not topics:
            return "_No topic hierarchy was recorded._"
        rendered: list[str] = []
        for topic in sorted(topics, key=lambda item: item.order):
            parent = f" (under **{topic.parent_topic}**)" if topic.parent_topic else ""
            sources = self._chunk_citations(topic.source_chunk_ids)
            rendered.append(
                f"{'#' * min(self._topic_depth(topic, topics), 6)} {topic.title}{parent}\n\n"
                f"{topic.summary}{sources}"
            )
        return "\n\n".join(rendered)

    @staticmethod
    def _topic_depth(topic: Any, topics: list[Any]) -> int:
        by_title = {item.title: item for item in topics}
        depth = 2
        parent = topic.parent_topic
        visited: set[str] = set()
        while parent and parent in by_title and parent not in visited:
            visited.add(parent)
            depth += 1
            parent = by_title[parent].parent_topic
        return depth

    def _render_concepts(self, concepts: list[Any]) -> str:
        if not concepts:
            return "_No detailed concepts were recorded._"
        sections: list[str] = []
        for concept in concepts:
            parts = [f"### {concept.name}", concept.definition, concept.detailed_explanation]
            parts.extend(
                self._named_list(
                    "Technical internals and mechanisms",
                    concept.technical_internals,
                )
            )
            parts.extend(
                self._named_code_list(
                    "Examples, code, and commands",
                    concept.examples_and_code,
                )
            )
            parts.extend(self._named_list("Use cases", concept.use_cases))
            parts.extend(
                self._named_list(
                    "Trade-offs and limitations",
                    concept.tradeoffs_and_limitations,
                )
            )
            parts.extend(self._named_list("Best practices", concept.best_practices))
            parts.extend(self._named_list("Related concepts", concept.related_concepts))
            if concept.instructor_evidence:
                parts.append(
                    "**Instructor evidence:**\n\n"
                    + self._reference_list(concept.instructor_evidence)
                )
            if concept.source_refs:
                parts.append(
                    "**Source references:** "
                    + self._format_references(concept.source_refs)
                )
            for explanation in concept.supplementary_explanations:
                parts.append(self._render_supplementary(explanation))
            sections.append("\n\n".join(part for part in parts if part))
        return "\n\n".join(sections)

    def _render_architecture(self, items: list[Any]) -> str:
        if not items:
            return "_No architecture or data-flow explanation was recorded._"
        return "\n\n".join(
            "\n\n".join(
                part
                for part in [
                    f"### {item.title}",
                    item.description,
                    self._numbered_list(item.steps),
                    self._format_references(item.source_refs),
                ]
                if part
            )
            for item in items
        )

    def _render_relationships(self, items: list[Any]) -> str:
        if not items:
            return "_No explicit concept relationships were recorded._"
        return "\n".join(
            f"- **{item.source_concept} → {item.target_concept}:** "
            f"{item.relationship}{self._format_references(item.source_refs)}"
            for item in items
        )

    def _render_instructor_diagrams(self, items: list[Any]) -> str:
        if not items:
            return "_No original instructor diagrams were identified in the synthesis._"
        sections = []
        for item in items:
            sections.append(
                "\n\n".join(
                    part
                    for part in [
                        f"### {item.title}",
                        item.description,
                        self._named_list("Components", item.components)[0]
                        if item.components
                        else "",
                        self._named_list("Labels", item.labels)[0] if item.labels else "",
                        self._named_list("Relationships", item.relationships)[0]
                        if item.relationships
                        else "",
                        f"**Flow direction:** {item.flow_direction}" if item.flow_direction else "",
                        "**Original evidence:** " + self._format_references(item.source_refs)
                        if item.source_refs
                        else "",
                    ]
                    if part
                )
            )
        return "\n\n".join(sections)

    def _render_recommended_diagrams(self, items: list[Any]) -> str:
        if not items:
            return "_No AI-recommended diagram improvements were recorded._"
        sections = []
        for item in items:
            sections.append(
                "\n\n".join(
                    part
                    for part in [
                        f"### AI-recommended improvement: {item.title}",
                        f"**Purpose:** {item.purpose}",
                        item.description,
                        f"**Why it may help:** {item.rationale}",
                        self._named_list("Suggested components", item.components)[0]
                        if item.components
                        else "",
                        self._named_list("Suggested relationships", item.relationships)[0]
                        if item.relationships
                        else "",
                        "**Based on:** " + self._format_references(item.based_on_sources)
                        if item.based_on_sources
                        else "",
                    ]
                    if part
                )
            )
        return "\n\n".join(sections)

    def _render_use_cases(self, items: list[Any]) -> str:
        return self._render_records(
            items,
            lambda item: f"### {item.title}\n\n{item.description}"
            + self._format_references(item.source_refs),
            "_No practical use cases were recorded._",
        )

    def _render_tradeoffs(self, items: list[Any]) -> str:
        return self._render_records(
            items,
            lambda item: "\n\n".join(
                part
                for part in [
                    f"### {item.topic}",
                    self._named_list("Advantages", item.advantages)[0]
                    if item.advantages
                    else "",
                    self._named_list("Limitations", item.limitations)[0]
                    if item.limitations
                    else "",
                    self._format_references(item.source_refs),
                ]
                if part
            ),
            "_No trade-offs or limitations were recorded._",
        )

    def _render_best_practices(self, items: list[Any]) -> str:
        return self._render_records(
            items,
            lambda item: f"- **{item.practice}** — {item.rationale}"
            + self._format_references(item.source_refs),
            "_No best practices were recorded._",
        )

    def _render_interview_questions(self, items: list[Any]) -> str:
        if not items:
            return "_No interview questions were recorded._"
        return "\n\n".join(
            f"### {item.question}\n\n{item.answer}\n\n"
            f"**Classification:** "
            f"{'Supplementary study material' if item.supplementary else 'Source-backed'}"
            f"{self._format_references(item.source_refs)}"
            for item in items
        )

    def _render_source_index(self, items: list[Any]) -> str:
        if not items:
            return "_No source index entries were recorded._"
        rows = [
            "| Chunk | Time range | Topics | Frame IDs |",
            "|---|---|---|---|",
        ]
        rows.extend(
            "| "
            + " | ".join(
                [
                    f"`{item.chunk_id}`",
                    item.time_range,
                    ", ".join(item.topics) or "—",
                    ", ".join(f"`{frame_id}`" for frame_id in item.frame_ids) or "—",
                ]
            )
            + " |"
            for item in items
        )
        return "\n".join(rows)

    def _render_uncertainties(self, items: list[Any]) -> str:
        if not items:
            return "_No uncertainties, contradictions, or evidence gaps were recorded._"
        return "\n\n".join(
            f"### {item.category.replace('_', ' ').title()}\n\n"
            f"{item.description}{self._format_references(item.source_refs)}"
            for item in items
        )

    def _render_supplementary_explanations(
        self,
        items: list[Phase11SupplementaryExplanation],
    ) -> str:
        if not items:
            return "_No top-level supplementary explanations were recorded._"
        return "\n\n".join(
            self._render_supplementary(item)
            for item in items
        )

    @staticmethod
    def _render_usage(artifact: Phase11SynthesisArtifact) -> str:
        usage = artifact.usage
        fields = [
            f"- Model: `{usage.model}`",
            f"- API requests: {usage.api_requests}",
            f"- Input tokens: "
            f"{usage.input_tokens if usage.input_tokens is not None else 'unavailable'}",
            f"- Output tokens: "
            f"{usage.output_tokens if usage.output_tokens is not None else 'unavailable'}",
            f"- Total tokens: "
            f"{usage.total_tokens if usage.total_tokens is not None else 'unavailable'}",
            f"- Estimated input tokens: {usage.estimated_input_tokens}",
            f"- Processing duration (seconds): "
            f"{usage.duration_seconds if usage.duration_seconds is not None else 'unavailable'}",
        ]
        return "\n".join(fields)

    def _render_supplementary(self, item: Phase11SupplementaryExplanation) -> str:
        return (
            f"**Supplementary AI explanation — {item.topic}:** {item.explanation}\n\n"
            f"**Relevance:** {item.relevance}"
            f"{self._format_references(item.source_refs)}"
        )

    def _prompt_diagram_list(
        self,
        items: list[tuple[str, str, list[Phase11SourceReference]]],
    ) -> str:
        if not items:
            return "_None recorded in the synthesis._"
        return "\n".join(
            f"- **{title}:** {description}{self._format_references(references)}"
            for title, description, references in items
        )

    def _named_list(self, heading: str, items: list[str]) -> list[str]:
        if not items:
            return []
        return [f"**{heading}:**\n\n{self._bullet_list(items)}"]

    def _named_code_list(self, heading: str, items: list[str]) -> list[str]:
        if not items:
            return []
        rendered = []
        for item in items:
            if item.lstrip().startswith("```"):
                rendered.append(item)
            elif "\n" in item:
                fence = self._fence_for(item)
                rendered.append(f"{fence}\n{item}\n{fence}")
            else:
                rendered.append(f"- {item}")
        return [f"**{heading}:**\n\n" + "\n\n".join(rendered)]

    @staticmethod
    def _render_records(items: list[Any], render: Any, empty_text: str) -> str:
        if not items:
            return empty_text
        return "\n\n".join(render(item) for item in items)

    @staticmethod
    def _bullet_list(items: list[str]) -> str:
        if not items:
            return "_None recorded._"
        return "\n".join(f"- {item}" for item in items)

    @staticmethod
    def _numbered_list(items: list[str]) -> str:
        if not items:
            return "_None recorded._"
        return "\n".join(f"{index}. {item}" for index, item in enumerate(items, start=1))

    @staticmethod
    def _inline_code_list(items: list[str]) -> str:
        return ", ".join(f"`{item}`" for item in items) if items else "_None recorded._"

    def _chunk_citations(self, chunk_ids: list[str]) -> str:
        return (
            "\n\n**Source chunks:** "
            + ", ".join(f"`{chunk_id}`" for chunk_id in chunk_ids)
            if chunk_ids
            else ""
        )

    def _reference_list(self, references: list[Phase11SourceReference]) -> str:
        return self._bullet_list([self._format_reference(item) for item in references])

    def _format_references(self, references: list[Phase11SourceReference]) -> str:
        if not references:
            return ""
        return "\n\n**Sources:** " + "; ".join(
            self._format_reference(item) for item in references
        )

    @staticmethod
    def _format_reference(reference: Phase11SourceReference) -> str:
        parts = [f"`{reference.chunk_id}`"]
        if reference.timestamps:
            parts.append("timestamps: " + ", ".join(reference.timestamps))
        if reference.frame_ids:
            frame_ids = ", ".join(f"`{frame_id}`" for frame_id in reference.frame_ids)
            parts.append("frames: " + frame_ids)
        return " — ".join(parts)

    def _size_summary(self, context: str, prompt: str) -> Phase12SizeSummary:
        context_metadata = self._file_metadata("lecture_context.md", context)
        prompt_metadata = self._file_metadata("claude_prompt.md", prompt)
        combined_characters = context_metadata.character_count + prompt_metadata.character_count
        return Phase12SizeSummary(
            lecture_context=context_metadata,
            claude_prompt=prompt_metadata,
            combined_character_count=combined_characters,
            combined_approximate_token_count=math.ceil(combined_characters / 4),
        )

    @staticmethod
    def _file_metadata(
        file_name: Literal["lecture_context.md", "claude_prompt.md"],
        content: str,
    ) -> Phase12FileMetadata:
        characters = len(content)
        return Phase12FileMetadata(
            file_name=file_name,
            character_count=characters,
            approximate_token_count=math.ceil(characters / 4),
            byte_count=len(content.encode("utf-8")),
        )

    def _has_complete_handoff(self, video_id: str) -> bool:
        directory = self.handoff_directory(video_id)
        try:
            return all(
                (directory / name).is_file()
                and bool((directory / name).read_text(encoding="utf-8").strip())
                for name in ("lecture_context.md", "claude_prompt.md")
            )
        except OSError:
            return False

    def _save_status(self, status: Phase12HandoffStatus) -> None:
        directory = self.handoff_directory(status.video_id)
        directory.mkdir(parents=True, exist_ok=True)
        self._write_json_atomic(
            directory / "handoff_status.json",
            {
                "schema_version": _STATUS_VERSION,
                **status.model_dump(mode="json"),
            },
        )

    def _acquire_lock(self, video_id: str, job_id: str) -> None:
        path = self._lock_path(video_id)
        for _ in range(2):
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(descriptor, "w", encoding="utf-8") as lock_file:
                    lock_file.write(
                        json.dumps(
                            {
                                "job_id": job_id,
                                "pid": os.getpid(),
                                "created_at": self._now().isoformat(),
                            }
                        )
                    )
                return
            except FileExistsError:
                payload = self._read_json(path)
                pid = payload.get("pid") if payload else None
                if isinstance(pid, int) and self._process_is_running(pid):
                    raise ConflictError("Claude handoff generation is already active.")
                try:
                    path.unlink()
                except FileNotFoundError:
                    continue
        raise ConflictError("Could not acquire the Claude handoff generation lock.")

    def _lock_is_active(self, video_id: str, job_id: str | None) -> bool:
        payload = self._read_json(self._lock_path(video_id))
        return bool(
            payload
            and payload.get("job_id") == job_id
            and isinstance(payload.get("pid"), int)
            and self._process_is_running(payload["pid"])
        )

    def _release_lock(self, video_id: str, job_id: str) -> None:
        path = self._lock_path(video_id)
        payload = self._read_json(path)
        if payload and payload.get("job_id") == job_id:
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def _lock_path(self, video_id: str) -> Path:
        return self.handoff_directory(video_id) / ".active.lock"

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
    def _replace_handoff_pair(files: dict[Path, str]) -> None:
        originals: dict[Path, bytes | None] = {}
        staged: dict[Path, Path] = {}
        try:
            for destination, content in files.items():
                originals[destination] = destination.read_bytes() if destination.exists() else None
                temp_path = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
                staged[destination] = temp_path
                temp_path.write_text(content, encoding="utf-8", newline="\n")
            for destination, temp_path in staged.items():
                os.replace(temp_path, destination)
        except Exception:
            for destination, original in originals.items():
                try:
                    if original is None:
                        destination.unlink(missing_ok=True)
                    else:
                        restore_path = destination.with_name(
                            f".{destination.name}.{uuid4().hex}.restore"
                        )
                        restore_path.write_bytes(original)
                        os.replace(restore_path, destination)
                except OSError:
                    logger.exception("Could not restore a previous Phase 12 handoff file")
            raise
        finally:
            for temp_path in staged.values():
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove a staged Phase 12 handoff file")

    @staticmethod
    def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
        temp_path = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            os.replace(temp_path, path)
        finally:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove a temporary Phase 12 status file")

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any] | None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    @staticmethod
    def _fence_for(value: str) -> str:
        longest = max((len(match.group(0)) for match in re.finditer(r"`+", value)), default=2)
        return "`" * max(3, longest + 1)

    @staticmethod
    def _validate_video_id(video_id: str) -> None:
        if not _VIDEO_ID_RE.fullmatch(video_id):
            raise NotFoundError(f"Video '{video_id}' not found.")

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)
