"""Unit tests for Phase 10.5/10.6 execution and resumable persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.integrations.openai.client import OpenAITextResult
from app.schemas.openai_phase10 import (
    OpenAIUsageMetadata,
    Phase10ChunkResolvedImages,
    Phase10ImageManifest,
    Phase10InputChunk,
    Phase10InputValidation,
    Phase10PreparedRequest,
    Phase10RequestMetadata,
    Phase10ResolvedImage,
    Phase10ResolvedImageManifest,
)
from app.services.openai_chunk_analysis import OpenAIChunkAnalysisService


VIDEO_ID = "12da828bc60e4d8fb9c9ed54320e2b53"
CHUNK_ID = "CHUNK-000001"


class FakeValidator:
    def __init__(self, validated) -> None:
        self.validated = validated

    def video_directory(self, video_id: str) -> Path:
        return self.validated_directory

    async def validate(self, video_id: str):
        return self.validated


class FakeResolver:
    def __init__(self, resolved) -> None:
        self.resolved = resolved

    def resolve(self, validated):
        return self.resolved


class FakeBuilder:
    def __init__(self, prepared) -> None:
        self.prepared = prepared

    def build_all(self, validated, resolved):
        return self.prepared


class FakeOpenAI:
    def __init__(self, results=None, error: Exception | None = None) -> None:
        self.results = list(results or [])
        self.error = error
        self.calls = 0

    def create_multimodal_response(self, **kwargs):
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.results:
            return self.results.pop(0)
        raise RuntimeError("Unexpected extra OpenAI call")


def valid_analysis_text(chunk_id: str = CHUNK_ID) -> str:
    return json.dumps({
        "schema_version": "10.5",
        "video_id": VIDEO_ID,
        "chunk_id": chunk_id,
        "time_range": "00:00:00 - 00:05:00",
        "topics": ["Redis internals"],
        "concepts": [{"name": "hash table", "definition": "Key lookup structure"}],
        "lecture_evidence": [{"claim": "Redis uses a hash table", "frame_ids": ["F-000001"]}],
        "supplementary_explanation": [],
        "technical_explanations": ["The lecture explains key lookup."],
        "examples_and_code": [],
        "visual_analysis": [{"frame_id": "F-000001", "observation": "Diagram of lookup"}],
        "relationships": [],
        "tradeoffs_and_best_practices": [],
        "timestamps_and_sources": [{
            "transcript_segment_ids": [],
            "frame_ids": ["F-000001"],
            "timestamp_range": "00:00:30 - 00:00:35",
        }],
        "uncertainties": [],
        "revision_questions": ["Why is hashing useful?"],
    })


@pytest.fixture
def execution_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    get_settings.cache_clear()
    settings = get_settings()
    directory = tmp_path / "uploads" / VIDEO_ID
    directory.mkdir(parents=True)

    chunk = Phase10InputChunk(
        video_id=VIDEO_ID,
        chunk_id=CHUNK_ID,
        time_range="00:00:00 - 00:05:00",
        transcript=[],
        visual_evidence=[],
    )
    validated = Phase10InputValidation(
        video_id=VIDEO_ID,
        chunk_count=1,
        total_frames=1,
        chunks=[chunk],
        manifest=Phase10ImageManifest(video_id=VIDEO_ID, images=[]),
    )
    resolved = Phase10ResolvedImageManifest(
        video_id=VIDEO_ID,
        successfully_resolved=1,
        missing=0,
        invalid=0,
        chunks=[Phase10ChunkResolvedImages(
            video_id=VIDEO_ID,
            chunk_id=CHUNK_ID,
            time_range="00:00:00 - 00:05:00",
            images=[Phase10ResolvedImage(
                video_id=VIDEO_ID,
                chunk_id=CHUNK_ID,
                frame_id="F-000001",
                frame_timestamp="00:00:30",
                resolved_local_path=str(directory / "frame.jpg"),
                relative_path="frame.jpg",
                image_format="JPEG",
                file_size_bytes=10,
                width=100,
                height=100,
                validation_status="resolved",
            )],
        )],
    )

    prepared = []
    for batch_index in (1, 2):
        prepared.append(Phase10PreparedRequest(
            metadata=Phase10RequestMetadata(
                video_id=VIDEO_ID,
                chunk_id=CHUNK_ID,
                batch_index=batch_index,
                model="gpt-4.1",
                transcript_time_range="00:00:00 - 00:05:00",
                frame_ids=["F-000001"],
                frame_timestamps=["00:00:30"],
                image_count=1,
                image_detail="high",
                prompt_template_version="10.4-v1",
            ),
            input_items=[{"role": "user", "content": [{"type": "input_text", "text": "test"}]}],
        ))

    yield settings, directory, validated, resolved, prepared
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_successful_batches_persist_and_resume(execution_environment) -> None:
    settings, directory, validated, resolved, prepared = execution_environment
    usage = OpenAIUsageMetadata(model="gpt-4.1", input_tokens=10, output_tokens=5, total_tokens=15)
    results = [
        OpenAITextResult(valid_analysis_text(), usage),
        OpenAITextResult(valid_analysis_text(), usage),
    ]
    fake_openai = FakeOpenAI(results)

    validator = FakeValidator(validated)
    validator.validated_directory = directory
    service = OpenAIChunkAnalysisService(
        settings,
        fake_openai,
        validator=validator,
        resolver=FakeResolver(resolved),
        request_builder=FakeBuilder(prepared),
    )

    status = await service.run(VIDEO_ID)

    assert status.status == "completed"
    assert status.completed_chunks == 1
    assert fake_openai.calls == 2
    assert (directory / "openai_analysis" / "chunk_analyses" / f"{CHUNK_ID}.json").is_file()
    assert (directory / "openai_analysis" / "batch_analyses" / CHUNK_ID / "batch_001.json").is_file()

    rerun_status = await service.run(VIDEO_ID)
    assert rerun_status.status == "completed"
    assert fake_openai.calls == 2


@pytest.mark.asyncio
async def test_failed_batch_leaves_partial_status(execution_environment) -> None:
    settings, directory, validated, resolved, prepared = execution_environment
    usage = OpenAIUsageMetadata(model="gpt-4.1", input_tokens=10, output_tokens=5, total_tokens=15)

    class OneSuccessThenFailure:
        def __init__(self) -> None:
            self.calls = 0

        def create_multimodal_response(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return OpenAITextResult(valid_analysis_text(), usage)
            raise RuntimeError("temporary provider failure")

    fake_openai = OneSuccessThenFailure()
    validator = FakeValidator(validated)
    validator.validated_directory = directory
    service = OpenAIChunkAnalysisService(
        settings,
        fake_openai,
        validator=validator,
        resolver=FakeResolver(resolved),
        request_builder=FakeBuilder(prepared),
    )

    status = await service.run(VIDEO_ID)

    assert status.status == "partially_completed"
    assert status.partially_completed_chunks == 1
    assert status.failed_batches == 1
    chunk_status = status.chunks[0]
    assert chunk_status.status == "partially_completed"
    assert chunk_status.successful_batches == 1


@pytest.mark.asyncio
async def test_wrong_chunk_identity_is_rejected(execution_environment) -> None:
    settings, directory, validated, resolved, prepared = execution_environment
    fake_openai = FakeOpenAI([
        OpenAITextResult(
            valid_analysis_text("CHUNK-999999"),
            OpenAIUsageMetadata(model="gpt-4.1"),
        )
    ])
    validator = FakeValidator(validated)
    validator.validated_directory = directory
    service = OpenAIChunkAnalysisService(
        settings,
        fake_openai,
        validator=validator,
        resolver=FakeResolver(resolved),
        request_builder=FakeBuilder(prepared),
    )

    status = await service.run(VIDEO_ID)

    assert status.status == "failed"
    assert status.failed_batches >= 1


def test_text_format_schema_matches_strict_structured_output_rules(execution_environment) -> None:
    settings, directory, validated, resolved, prepared = execution_environment
    validator = FakeValidator(validated)
    validator.validated_directory = directory
    service = OpenAIChunkAnalysisService(
        settings,
        FakeOpenAI(),
        validator=validator,
        resolver=FakeResolver(resolved),
        request_builder=FakeBuilder(prepared),
    )
    schema = service._text_format()["schema"]

    def assert_strict(node) -> None:
        if not isinstance(node, dict):
            return
        if node.get("type") == "object" and isinstance(node.get("properties"), dict):
            assert node.get("additionalProperties") is False
            assert set(node.get("required", [])) == set(node["properties"])
        assert "const" not in node
        for value in node.values():
            if isinstance(value, dict):
                assert_strict(value)
            elif isinstance(value, list):
                for item in value:
                    assert_strict(item)

    assert_strict(schema)
