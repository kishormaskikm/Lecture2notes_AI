"""Fixtures and mocked Responses API results for direct Phase 10 handoff tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image

from app.schemas.openai_phase10 import OpenAIUsageMetadata

VIDEO_ID = "c" * 32


def build_phase91_artifacts(upload_directory: Path) -> dict[str, Path]:
    video_directory = upload_directory / VIDEO_ID
    ai_input = video_directory / "ai_input"
    frames_directory = video_directory / "frames"
    ai_input.mkdir(parents=True)
    frames_directory.mkdir(parents=True)

    frame_sources: dict[str, Path] = {}
    for frame_number, color in ((1, (20, 90, 160)), (2, (160, 90, 20))):
        frame_id = f"F-{frame_number:06d}"
        frame_path = frames_directory / f"source_{frame_number:06d}.jpg"
        Image.new("RGB", (96, 64), color=color).save(frame_path)
        frame_sources[frame_id] = frame_path

    chunks = {
        "video_id": VIDEO_ID,
        "status": "completed",
        "warnings": [],
        "chunks": [
            {
                "video_id": VIDEO_ID,
                "chunk_id": "CHUNK-000001",
                "time_range": "00:00:00 - 00:01:00",
                "transcript": [
                    {"start": "00:00:00", "end": "00:00:10", "text": "The lecture begins."},
                    {"start": "00:00:10", "end": "00:00:20", "text": "A request enters the API."},
                ],
                "visual_evidence": [
                    {
                        "frame_id": "F-000001",
                        "timestamp": "00:00:15",
                        "ocr_text": "Request flow",
                        "image": {
                            "available": True,
                            "relative_path": "frames/source_000001.jpg",
                        },
                    }
                ],
            },
            {
                "video_id": VIDEO_ID,
                "chunk_id": "CHUNK-000002",
                "time_range": "00:00:10 - 00:01:00",
                "transcript": [
                    {"start": "00:00:10", "end": "00:00:20", "text": "A request enters the API."},
                    {"start": "00:00:40", "end": "00:00:50", "text": "The API returns a response."},
                ],
                "visual_evidence": [
                    {
                        "frame_id": "F-000002",
                        "timestamp": "00:00:45",
                        "ocr_text": "Response status",
                        "image": {
                            "available": True,
                            "relative_path": "frames/source_000002.jpg",
                        },
                    }
                ],
            },
        ],
    }
    manifest = {
        "video_id": VIDEO_ID,
        "images": [
            {
                "frame_id": frame_id,
                "timestamp": "00:00:15" if frame_id.endswith("1") else "00:00:45",
                "relative_path": (
                    "frames/source_000001.jpg"
                    if frame_id.endswith("1")
                    else "frames/source_000002.jpg"
                ),
                "available": True,
            }
            for frame_id in frame_sources
        ],
    }
    (ai_input / "ai_input_chunks.json").write_text(
        json.dumps(chunks),
        encoding="utf-8",
    )
    (ai_input / "image_manifest.json").write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )
    (ai_input / "ai_input_preview.md").write_text(
        f"# AI Evidence Preview: {VIDEO_ID}\n",
        encoding="utf-8",
    )
    return frame_sources


def analysis_response(
    *,
    unknown_frame_id: str | None = None,
) -> str:
    first_frame = unknown_frame_id or "F-000001"
    return json.dumps({
        "main_subject": "HTTP API request and response flow",
        "purpose": "Explain how a client request is handled and answered.",
        "overview": "The lecture explains a basic request/response API flow.",
        "overview_source_chunk_ids": ["CHUNK-000001", "CHUNK-000002"],
        "topics": [
            {
                "title": "Request lifecycle",
                "evidence_classification": "explained",
                "summary": "A request enters the API before a response is returned.",
                "timestamp_range": "00:00:00 - 00:00:50",
                "source_chunk_ids": ["CHUNK-000001", "CHUNK-000002"],
                "frame_ids": [first_frame, "F-000002"],
            },
            {
                "title": "Response status",
                "evidence_classification": "mentioned",
                "summary": "A slide labels a response status without explaining its semantics.",
                "timestamp_range": "00:00:40 - 00:00:50",
                "source_chunk_ids": ["CHUNK-000002"],
                "frame_ids": ["F-000002"],
            }
        ],
        "concepts": [
            {
                "name": "API request",
                "evidence_classification": "explained",
                "summary": "The instructor demonstrates a client request to an API endpoint.",
                "explanation": "The client sends a request to an API endpoint.",
                "technical_details": ["The endpoint processes the incoming request."],
                "examples_and_commands": ["GET /items"],
                "timestamp_range": "00:00:10 - 00:00:20",
                "source_chunk_ids": ["CHUNK-000001"],
                "frame_ids": [first_frame],
            },
            {
                "name": "Response status",
                "evidence_classification": "mentioned",
                "summary": "A slide labels a response status without explaining its semantics.",
                "explanation": "This unsupported long explanation must not reach the handoff.",
                "technical_details": ["Unsupported details must be omitted."],
                "examples_and_commands": ["Unsupported command"],
                "timestamp_range": "00:00:40 - 00:00:50",
                "source_chunk_ids": ["CHUNK-000002"],
                "frame_ids": ["F-000002"],
            }
        ],
        "architecture_and_data_flows": [],
        "examples_and_commands": [],
        "relationships": [{
            "title": "Request and response",
            "details": "The API returns a response after handling the client request.",
            "timestamp_range": "00:00:10 - 00:00:50",
            "source_chunk_ids": ["CHUNK-000001", "CHUNK-000002"],
            "frame_ids": ["F-000001", "F-000002"],
        }],
        "instructor_visuals": [
            {
                "visual_type": "architecture_diagram",
                "evidence_classification": "explained",
                "title": "Request flow",
                "visible_content": ["Client", "API endpoint", "Response"],
                "relationships": ["Client sends a request to the API endpoint."],
                "layout_description": "Client and API endpoint are linked by a directional arrow.",
                "instructional_value": "Supports the instructor's request lifecycle explanation.",
                "uncertainty": None,
                "duplicate_of": None,
                "timestamps": ["00:00:15"],
                "frame_ids": [first_frame],
                "source_chunk_ids": ["CHUNK-000001"],
            },
            {
                "visual_type": "slide",
                "evidence_classification": "mentioned",
                "title": "Response status",
                "visible_content": ["Response status"],
                "relationships": [],
                "layout_description": "",
                "instructional_value": "Shows a heading only.",
                "uncertainty": None,
                "duplicate_of": None,
                "timestamps": ["00:00:45"],
                "frame_ids": ["F-000002"],
                "source_chunk_ids": ["CHUNK-000002"],
            }
        ],
        "supplementary_explanations": [{
            "title": "HTTP method clarification",
            "details": "GET is commonly used to retrieve a resource; this is supplementary context, not an instructor explanation.",
            "timestamp_range": "00:00:10 - 00:00:20",
            "source_chunk_ids": ["CHUNK-000001"],
            "frame_ids": [],
        }],
        "uncertainties": [],
    })


class FakeOpenAIService:
    def __init__(self, response_text: str | None = None) -> None:
        self.response_text = response_text or analysis_response()
        self.calls: list[dict[str, Any]] = []

    async def create_multimodal_response_async(
        self,
        input_items: list[dict[str, Any]],
        text_format: dict[str, Any] | None = None,
        instructions: str | None = None,
        model: str | None = None,
    ) -> Any:
        from app.integrations.openai.client import OpenAITextResult

        self.calls.append({
            "input_items": input_items,
            "text_format": text_format,
            "instructions": instructions,
            "model": model,
        })
        return OpenAITextResult(
            text=self.response_text,
            usage=OpenAIUsageMetadata(
                model=model or "gpt-4.1",
                input_tokens=1000,
                output_tokens=500,
                total_tokens=1500,
                duration_seconds=0.25,
                request_id="resp_test",
            ),
        )
