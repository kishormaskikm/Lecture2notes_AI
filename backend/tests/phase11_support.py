"""Reusable Phase 11 API and service test fixtures."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.integrations.openai.client import OpenAITextResult
from app.schemas.evidence import EvidenceChunk, EvidenceChunkArtifact
from app.schemas.openai_phase10 import (
    OpenAIUsageMetadata,
    Phase10AnalysisStatus,
    Phase10BatchStatus,
    Phase10ChunkAnalysis,
    Phase10ChunkStatus,
)
from app.schemas.phase11 import (
    Phase11Concept,
    Phase11InstructorDiagram,
    Phase11QuestionAnswer,
    Phase11RecommendedDiagram,
    Phase11Relationship,
    Phase11SourceReference,
    Phase11SynthesisContent,
    Phase11Topic,
)


VIDEO_ID = "a" * 32


def build_video_artifacts(
    upload_directory: Path,
    video_id: str = VIDEO_ID,
    chunks: int = 2,
    analysis_status: str = "completed",
    missing_analysis: set[int] | None = None,
    invalid_analysis: set[int] | None = None,
    wrong_video_id: set[int] | None = None,
) -> Path:
    """Write a small but schema-valid Phase 9/9.1/10 video fixture."""
    video_directory = upload_directory / video_id
    (video_directory / "ai_input").mkdir(parents=True, exist_ok=True)
    analysis_directory = video_directory / "openai_analysis"
    chunk_directory = analysis_directory / "chunk_analyses"
    chunk_directory.mkdir(parents=True, exist_ok=True)

    missing_analysis = missing_analysis or set()
    invalid_analysis = invalid_analysis or set()
    wrong_video_id = wrong_video_id or set()
    now = datetime.now(timezone.utc)

    evidence_chunks: list[EvidenceChunk] = []
    ai_chunks: list[dict[str, Any]] = []
    phase10_analyses: list[Phase10ChunkAnalysis] = []
    phase10_status_chunks: list[Phase10ChunkStatus] = []
    manifest_entries: list[dict[str, Any]] = []
    image_entries: list[dict[str, Any]] = []

    for index in range(1, chunks + 1):
        chunk_id = f"CHUNK-{index:06d}"
        frame_id = f"F-{index:06d}"
        start = (index - 1) * 30.0
        end = start + 60.0
        frame_time = start + 30.0
        transcript_start = start + 1.0
        transcript_end = start + 5.0
        start_text = _timestamp(start)
        end_text = _timestamp(end)
        range_text = f"{start_text} - {end_text}"
        transcript_range = f"{_timestamp(transcript_start)}-{_timestamp(transcript_end)}"

        evidence_chunks.append(
            EvidenceChunk(
                video_id=video_id,
                chunk_id=chunk_id,
                chunk_index=index,
                start_seconds=start,
                end_seconds=end,
                start_timestamp=start_text,
                end_timestamp=end_text,
                transcript_segments=[
                    {
                        "segment_id": f"T-{index:06d}",
                        "start_seconds": transcript_start,
                        "end_seconds": transcript_end,
                        "text": f"Lecture explanation for chunk {index}.",
                    }
                ],
                transcript_text=f"Lecture explanation for chunk {index}.",
                frames=[
                    {
                        "frame_id": frame_id,
                        "frame_index": index,
                        "timestamp_seconds": frame_time,
                        "timestamp_formatted": _timestamp(frame_time),
                        "file_path": f"frames/frame_{index:06d}.jpg",
                    }
                ],
                ocr_evidence=[],
                evidence_summary={
                    "transcript_segment_count": 1,
                    "frame_count": 1,
                    "ocr_frame_count": 0,
                    "ocr_region_count": 0,
                },
            )
        )
        ai_chunks.append(
            {
                "video_id": video_id,
                "chunk_id": chunk_id,
                "time_range": range_text,
                "transcript": [
                    {
                        "start": _timestamp(transcript_start),
                        "end": _timestamp(transcript_end),
                        "text": f"Lecture explanation for chunk {index}.",
                    }
                ],
                "visual_evidence": [
                    {
                        "frame_id": frame_id,
                        "timestamp": _timestamp(frame_time),
                        "ocr_text": "",
                        "image": {"available": False, "relative_path": None},
                    }
                ],
            }
        )
        image_entries.append(
            {
                "frame_id": frame_id,
                "timestamp": _timestamp(frame_time),
                "relative_path": "",
                "available": False,
            }
        )

        analysis_video_id = "b" * 32 if index in wrong_video_id else video_id
        analysis = Phase10ChunkAnalysis(
            video_id=analysis_video_id,
            chunk_id=chunk_id,
            time_range=range_text,
            topics=[f"Topic {index}"],
            concepts=[
                {
                    "name": "Redis",
                    "definition": "An in-memory data structure store.",
                    "technical_details": [f"Unique technical detail {index}."],
                    "examples": [f"Example {index}."],
                }
            ],
            lecture_evidence=[
                {
                    "claim": f"Instructor claim {index}.",
                    "frame_ids": [frame_id],
                    "transcript_segment_ids": [transcript_range],
                    "timestamp_range": f"{_timestamp(transcript_start)} - {_timestamp(transcript_end)}",
                }
            ],
            visual_analysis=[
                {
                    "frame_id": frame_id,
                    "observation": f"Diagram observation {index}.",
                    "timestamp": _timestamp(frame_time),
                    "diagram_elements": ["Redis"],
                }
            ],
            timestamps_and_sources=[
                {
                    "transcript_segment_ids": [transcript_range],
                    "frame_ids": [frame_id],
                    "timestamp_range": f"{_timestamp(transcript_start)} - {_timestamp(transcript_end)}",
                }
            ],
        )
        if index in invalid_analysis:
            (chunk_directory / f"{chunk_id}.json").write_text(
                json.dumps({"schema_version": "invalid"}),
                encoding="utf-8",
            )
        elif index not in missing_analysis:
            (chunk_directory / f"{chunk_id}.json").write_text(
                analysis.model_dump_json(indent=2),
                encoding="utf-8",
            )
        phase10_analyses.append(analysis)

        chunk_state = "failed" if analysis_status == "failed" and index == 1 else "completed"
        phase10_status_chunks.append(
            Phase10ChunkStatus(
                chunk_id=chunk_id,
                status=chunk_state,
                total_batches=1,
                successful_batches=0 if chunk_state == "failed" else 1,
                failed_batches=1 if chunk_state == "failed" else 0,
                batches=[
                    Phase10BatchStatus(
                        batch_index=1,
                        status=chunk_state,
                        frame_ids=[frame_id],
                    )
                ],
            )
        )
        manifest_entries.append(
            {
                "chunk_id": chunk_id,
                "status": chunk_state,
                "artifact_path": f"chunk_analyses/{chunk_id}.json",
            }
        )

    evidence = EvidenceChunkArtifact(
        video_id=video_id,
        status="completed",
        chunking_configuration={
            "chunk_duration_seconds": 60.0,
            "chunk_overlap_seconds": 30.0,
        },
        total_chunks=chunks,
        total_transcript_segments=chunks,
        total_selected_frames=chunks,
        total_ocr_frames=0,
        started_at=now,
        completed_at=now,
        chunks=evidence_chunks,
    )
    (video_directory / "evidence_chunks.json").write_text(
        evidence.model_dump_json(indent=2),
        encoding="utf-8",
    )
    (video_directory / "ai_input" / "ai_input_chunks.json").write_text(
        json.dumps({"video_id": video_id, "chunks": ai_chunks}, indent=2),
        encoding="utf-8",
    )
    (video_directory / "ai_input" / "image_manifest.json").write_text(
        json.dumps({"video_id": video_id, "images": image_entries}, indent=2),
        encoding="utf-8",
    )

    successful_chunks = sum(item.status == "completed" for item in phase10_status_chunks)
    failed_chunks = chunks - successful_chunks
    overall_status = "failed" if failed_chunks else "completed"
    phase10_status = Phase10AnalysisStatus(
        video_id=video_id,
        status=overall_status,
        total_chunks=chunks,
        completed_chunks=successful_chunks,
        failed_chunks=failed_chunks,
        pending_chunks=0,
        total_batches=chunks,
        successful_batches=successful_chunks,
        failed_batches=failed_chunks,
        total_api_requests=chunks,
        chunks=phase10_status_chunks,
        started_at=now,
        completed_at=now,
    )
    (analysis_directory / "processing_status.json").write_text(
        phase10_status.model_dump_json(indent=2),
        encoding="utf-8",
    )
    (analysis_directory / "analysis_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "10.6",
                "video_id": video_id,
                "analysis_status": overall_status,
                "chunk_count": chunks,
                "completed_chunk_count": successful_chunks,
                "failed_chunk_count": failed_chunks,
                "partially_completed_chunk_count": 0,
                "chunk_analyses": manifest_entries,
                "updated_at": now.isoformat(),
                "usage": {},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return video_directory


class FakeOpenAIService:
    """Fake structured synthesis provider; never calls the network."""

    def __init__(self, delay: float = 0.0, invalid_response: bool = False) -> None:
        self.delay = delay
        self.invalid_response = invalid_response
        self.calls: list[dict[str, Any]] = []

    async def create_multimodal_response_async(
        self,
        input_items: list[dict[str, Any]],
        text_format: dict[str, Any] | None = None,
        instructions: str | None = None,
        model: str | None = None,
    ) -> OpenAITextResult:
        if self.delay:
            await asyncio.sleep(self.delay)
        request = {
            "input_items": input_items,
            "text_format": text_format,
            "instructions": instructions,
            "model": model,
        }
        self.calls.append(request)
        if self.invalid_response:
            text = "{}"
        else:
            payload = json.loads(input_items[0]["content"][0]["text"])
            chunk_ids = sorted({
                chunk_id
                for item in payload
                for chunk_id in item.get("source_chunk_ids", [])
            })
            concepts_by_name: dict[str, dict[str, Any]] = {}
            for item in payload:
                analysis = item.get("chunk_analysis", {})
                concepts = analysis.get("concepts", [])
                technical_explanations = analysis.get("technical_explanations", [])
                if "chunk_analysis_fragment" in item:
                    sections = item["chunk_analysis_fragment"].get("sections", [])
                    concepts = [
                        section["value"]
                        for section in sections
                        if section.get("field") == "concepts"
                    ]
                    technical_explanations = [
                        section["value"]
                        for section in sections
                        if section.get("field") == "technical_explanations"
                    ]
                if "intermediate_synthesis" in item:
                    concepts = item["intermediate_synthesis"].get("concepts", [])
                    technical_explanations = []
                for concept in concepts:
                    name = concept.get("name", "Redis")
                    combined = concepts_by_name.setdefault(
                        name,
                        {"technical": [], "examples": []},
                    )
                    combined["technical"].extend(
                        concept.get("technical_details", concept.get("technical_internals", []))
                    )
                    combined["examples"].extend(
                        concept.get("examples", concept.get("examples_and_code", []))
                    )
                if technical_explanations:
                    combined = concepts_by_name.setdefault(
                        "Redis",
                        {"technical": [], "examples": []},
                    )
                    combined["technical"].extend(
                        value.split(" x", 1)[0] for value in technical_explanations
                    )

            references = [Phase11SourceReference(chunk_id=chunk_id) for chunk_id in chunk_ids]
            concepts = [
                Phase11Concept(
                    name=name,
                    definition="Consolidated from the supplied chunk evidence.",
                    detailed_explanation="Merged explanation preserving the unique details.",
                    technical_internals=list(dict.fromkeys(parts["technical"])),
                    examples_and_code=list(dict.fromkeys(parts["examples"])),
                    instructor_evidence=references,
                    source_refs=references,
                )
                for name, parts in concepts_by_name.items()
            ]
            content = Phase11SynthesisContent(
                overview="Detailed synthesis of the supplied lecture evidence.",
                topic_hierarchy=[
                    Phase11Topic(
                        title="Lecture concepts",
                        summary="Consolidated concepts from source chunks.",
                        order=1,
                        source_chunk_ids=chunk_ids,
                    )
                ],
                ordered_outline=["Lecture concepts"],
                concepts=concepts,
                relationships=[
                    Phase11Relationship(
                        source_concept="Redis",
                        target_concept="Persistence",
                        relationship="The concepts are related in the lecture.",
                        source_refs=references,
                    )
                ],
                original_instructor_diagrams=[
                    Phase11InstructorDiagram(
                        title="Instructor diagram",
                        description="A diagram described by the instructor.",
                        components=["Redis"],
                        source_refs=references,
                    )
                ],
                recommended_improved_diagrams=[
                    Phase11RecommendedDiagram(
                        title="Optional concept map",
                        purpose="Clarify concept dependencies.",
                        description="An AI-recommended relationship map.",
                        rationale="It can help compare related concepts.",
                        based_on_sources=references,
                    )
                ],
                interview_questions_and_answers=[
                    Phase11QuestionAnswer(
                        question="What is Redis?",
                        answer="A data structure store.",
                        supplementary=True,
                    )
                ],
            )
            text = content.model_dump_json()
        return OpenAITextResult(
            text=text,
            usage=OpenAIUsageMetadata(
                model=model or "test-model",
                input_tokens=11,
                output_tokens=7,
                total_tokens=18,
                duration_seconds=0.01,
            ),
        )


def _timestamp(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    remainder = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{remainder:06.3f}"
