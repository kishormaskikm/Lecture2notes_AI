"""Tests for one-request Phase 10 analysis and handoff persistence."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Generator
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.domain.exceptions import ValidationError
from app.schemas.phase10_handoff import Phase10HandoffStatus
from app.services.phase10_handoff import Phase10HandoffService
from tests.phase10_handoff_support import (
    FakeOpenAIService,
    VIDEO_ID,
    build_phase91_artifacts,
    analysis_response,
)


@pytest.fixture
def handoff_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path], None, None]:
    upload_directory = tmp_path / "uploads"
    frame_sources = build_phase91_artifacts(upload_directory)
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("OPENAI_LECTURE_INPUT_TOKEN_BUDGET", "64000")
    get_settings.cache_clear()
    fake_openai = FakeOpenAIService()
    service = Phase10HandoffService(get_settings(), openai_service=fake_openai)
    yield service, fake_openai, frame_sources, upload_directory
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_preflight_validates_phase91_schema_and_estimates_one_request(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment

    result = await service.preflight(VIDEO_ID)

    assert result.ready is True
    assert result.source_status == "completed"
    assert result.chunk_count == 2
    assert result.transcript_segment_count == 4
    assert result.transcript_character_count > 0
    assert result.ocr_character_count > 0
    assert result.unique_frame_count == 2
    assert result.source_image_count == 2
    assert result.resolved_image_count == 2
    assert result.planned_strategy == "single_request"
    assert result.estimated_input_tokens < result.input_token_budget
    assert result.api_key_configured is True
    assert fake_openai.calls == []


@pytest.mark.asyncio
async def test_generation_sends_one_multimodal_request_and_creates_text_only_handoff(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
    tmp_path: Path,
) -> None:
    service, fake_openai, frame_sources, upload_directory = handoff_environment
    phase91_paths = [
        *sorted((upload_directory / VIDEO_ID / "ai_input").rglob("*")),
        *frame_sources.values(),
    ]
    phase91_hashes = {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in phase91_paths
        if path.is_file()
    }

    result = await service.generate(VIDEO_ID)

    assert result.status == "completed"
    assert result.api_requests == 1
    assert result.image_count == 0
    assert result.usage is not None
    assert result.usage.input_tokens == 1000
    assert len(fake_openai.calls) == 1
    call = fake_openai.calls[0]
    assert call["model"] == "gpt-4.1"
    assert call["text_format"]["type"] == "json_schema"
    assert call["instructions"]

    content = call["input_items"][1]["content"]
    text = "\n".join(
        item["text"] for item in content if item.get("type") == "input_text"
    )
    assert text.count("A request enters the API.") == 1
    assert "CHUNK-000001, CHUNK-000002" in text
    assert "Request flow" in text
    assert str(tmp_path) not in text
    timeline_markers = [
        next(index for index, item in enumerate(content)
             if item.get("type") == "input_text" and marker in item.get("text", ""))
        for marker in (
            "The lecture begins.",
            "A request enters the API.",
            "Frame F-000001",
            "The API returns a response.",
            "Frame F-000002",
        )
    ]
    assert timeline_markers == sorted(timeline_markers)
    for frame_id, source_path in frame_sources.items():
        marker_index = next(
            index for index, item in enumerate(content)
            if item.get("type") == "input_text" and f"Frame {frame_id}" in item.get("text", "")
        )
        image_item = content[marker_index + 1]
        assert image_item["type"] == "input_image"
        image_bytes = base64.b64decode(image_item["image_url"].split(",", 1)[1])
        assert image_bytes == source_path.read_bytes()

    handoff = service.handoff_directory(VIDEO_ID)
    assert (handoff / "lecture_context.md").is_file()
    assert (handoff / "claude_prompt.md").is_file()
    assert (handoff / "handoff_status.json").is_file()
    assert sorted(path.name for path in handoff.iterdir()) == [
        "claude_prompt.md",
        "handoff_status.json",
        "lecture_context.md",
    ]
    assert not (handoff / "images").exists()
    context = service.load_file(VIDEO_ID, "lecture_context.md")
    prompt = service.load_file(VIDEO_ID, "claude_prompt.md")
    assert "00:00:15" in context
    assert "F-000001" in context
    assert "Topics Mentioned" in context
    assert "Concepts Actually Explained" in context
    assert "Minimal Supplementary Notes" in context
    assert "**Visible content:** Client; API endpoint; Response" in context
    assert "**Relationships / flow:** Client sends a request to the API endpoint." in context
    assert "**Layout:** Client and API endpoint are linked by a directional arrow." in context
    assert "Unsupported details must be omitted." not in context
    assert "Unsupported command" not in context
    assert "AI-generated clarification" in context
    assert "A slide labels a response status without explaining its semantics." in context
    assert "images/F-" not in context
    assert "OCR:" not in context
    assert "Excalidraw" in prompt
    assert "supplementary" in prompt.lower()
    assert "text-only handoff" in prompt.lower()
    assert str(tmp_path) not in context + prompt
    assert result.context_metrics.word_count == len(context.split())
    assert result.context_metrics.character_count == len(context)
    assert result.context_metrics.estimated_claude_text_tokens >= 1
    assert result.visual_metrics.source_image_count == 2
    assert result.visual_metrics.images_analyzed == 2
    assert result.visual_metrics.visual_descriptions_generated == 2
    assert result.visual_metrics.visual_descriptions_retained == 2
    assert result.visual_metrics.images_attached_to_claude == 0
    assert result.evidence_metrics.explained_topics == 1
    assert result.evidence_metrics.mentioned_topics == 1
    assert result.optimization.text_only_handoff is True
    assert result.optimization.word_target_met is False
    assert result.prompt_template_version == "10.1-optimized-v1"
    assert not (upload_directory / VIDEO_ID / "phase11_synthesis").exists()
    assert not (upload_directory / VIDEO_ID / "lecture_synthesis.json").exists()
    assert phase91_hashes == {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in phase91_hashes
    }
    assert "base64" not in service.status_path(VIDEO_ID).read_text(encoding="utf-8")
    assert not (upload_directory / VIDEO_ID / "claude_handoff_status.json").exists()
    assert service.load_status(VIDEO_ID).artifact_available is True
    preflight_after_generation = await service.preflight(VIDEO_ID)
    assert preflight_after_generation.previous_context_word_count == len(context.split())
    assert preflight_after_generation.previous_context_claude_tokens == (
        result.context_metrics.estimated_claude_text_tokens
    )


@pytest.mark.asyncio
async def test_duplicate_visuals_merge_frames_and_keep_unique_details(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    duplicate = payload["instructor_visuals"][1]
    duplicate["duplicate_of"] = "F-000001"
    duplicate["visible_content"] = ["Response status", "Unique status label"]
    duplicate["instructional_value"] = "Adds one distinct status-screen detail."
    fake_openai.response_text = json.dumps(payload)

    result = await service.generate(VIDEO_ID)

    context = service.load_file(VIDEO_ID, "lecture_context.md")
    assert result.visual_metrics.visual_descriptions_generated == 2
    assert result.visual_metrics.visual_descriptions_retained == 1
    assert result.visual_metrics.duplicate_visuals_consolidated == 1
    assert "Unique status label" in context
    assert "`F-000001` at 00:00:15" in context
    assert "`F-000002` at 00:00:45" in context
    assert "Adds one distinct status-screen detail." in context
    assert any("duplicate visual description(s) were consolidated" in item
               for item in result.warnings)


@pytest.mark.asyncio
async def test_duplicate_topics_merge_source_references_without_repeating_explanations(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    duplicate = dict(payload["topics"][0])
    duplicate["source_chunk_ids"] = ["CHUNK-000002"]
    duplicate["frame_ids"] = ["F-000002"]
    payload["topics"].append(duplicate)
    fake_openai.response_text = json.dumps(payload)

    result = await service.generate(VIDEO_ID)

    context = service.load_file(VIDEO_ID, "lecture_context.md")
    topic_outline = context.split("## 2. Chronological Topics", 1)[1].split(
        "## 3. Concepts Actually Explained",
        1,
    )[0]
    assert topic_outline.count("Request lifecycle") == 1
    assert "`F-000001` at 00:00:15" in topic_outline
    assert "`F-000002` at 00:00:45" in topic_outline
    assert result.optimization.redundancy_removed is True


@pytest.mark.asyncio
async def test_preflight_requires_video_owned_phase91_preview(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, upload_directory = handoff_environment
    preview = (
        upload_directory / VIDEO_ID / "ai_input" / "ai_input_preview.md"
    )
    preview.write_text("# AI Evidence Preview: " + ("d" * 32), encoding="utf-8")

    result = await service.preflight(VIDEO_ID)

    assert result.ready is False
    assert any("does not match" in blocker for blocker in result.blockers)
    assert fake_openai.calls == []


@pytest.mark.asyncio
async def test_missing_and_invalid_selected_images_block_preflight(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, _, frame_sources, _ = handoff_environment
    frame_sources["F-000001"].unlink()
    missing = await service.preflight(VIDEO_ID)
    assert missing.ready is False
    assert missing.missing_image_count == 1
    assert any("cannot be attached" in message for message in missing.blockers)

    frame_sources["F-000001"].write_bytes(b"not an image")
    invalid = await service.preflight(VIDEO_ID)
    assert invalid.ready is False
    assert invalid.invalid_image_count == 1
    assert any("cannot be attached" in message for message in invalid.blockers)


@pytest.mark.asyncio
async def test_over_budget_request_fails_without_calling_openai(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    build_phase91_artifacts(upload_directory)
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("OPENAI_LECTURE_INPUT_TOKEN_BUDGET", "1")
    get_settings.cache_clear()
    fake_openai = FakeOpenAIService()
    service = Phase10HandoffService(get_settings(), openai_service=fake_openai)
    try:
        preflight = await service.preflight(VIDEO_ID)
        assert preflight.ready is False
        assert any("exceeds" in blocker for blocker in preflight.blockers)
        with pytest.raises(ValidationError, match="exceeds"):
            await service.generate(VIDEO_ID)
        assert fake_openai.calls == []
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_malformed_openai_response_preserves_previous_handoff(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    await service.generate(VIDEO_ID)
    directory = service.handoff_directory(VIDEO_ID)
    files = [
        directory / "lecture_context.md",
        directory / "claude_prompt.md",
    ]
    previous_hashes = [
        hashlib.sha256(path.read_bytes()).hexdigest() for path in files
    ]
    fake_openai.response_text = "not json"

    with pytest.raises(ValidationError, match="invalid lecture analysis response"):
        await service.generate(VIDEO_ID, regenerate=True)

    assert previous_hashes == [
        hashlib.sha256(path.read_bytes()).hexdigest() for path in files
    ]
    assert not (directory / "images").exists()
    status = service.load_status(VIDEO_ID)
    assert status.status == "failed"
    assert status.last_successful_generation == 1
    assert status.artifact_available is True
    assert status.last_error is not None


@pytest.mark.asyncio
async def test_missing_source_chunk_ids_are_recovered_from_timestamp_evidence(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    payload["supplementary_explanations"][0]["source_chunk_ids"] = []
    fake_openai.response_text = json.dumps(payload)

    result = await service.generate(VIDEO_ID)

    assert result.status == "completed"
    assert any(
        "aligned from the timestamp range in supplementary_explanations item 1"
        in warning
        for warning in result.warnings
    )


@pytest.mark.asyncio
async def test_unknown_source_chunk_ids_are_recovered_from_frame_evidence(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    payload["topics"][0]["source_chunk_ids"] = ["CHUNK-999999"]
    fake_openai.response_text = json.dumps(payload)

    result = await service.generate(VIDEO_ID)

    assert result.status == "completed"
    assert "CHUNK-999999" not in result.source_chunk_ids
    assert any("Unknown source chunk IDs were removed from topics item 1." == warning
               for warning in result.warnings)
    assert any(
        "Source chunks were aligned from frame IDs in topics item 1." == warning
        for warning in result.warnings
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model_timestamps",
    [
        ["00:00:15"],
        ["00:00:17", "not a timestamp"],
    ],
)
async def test_incomplete_instructor_frame_timestamps_are_rebuilt_from_phase91(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
    model_timestamps: list[str],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    payload["instructor_visuals"][0]["frame_ids"] = [
        "F-000001",
        "F-000002",
    ]
    payload["instructor_visuals"][0]["timestamps"] = model_timestamps
    fake_openai.response_text = json.dumps(payload)

    result = await service.generate(VIDEO_ID)

    context = service.load_file(VIDEO_ID, "lecture_context.md")
    assert result.status == "completed"
    assert "`F-000001` at 00:00:15" in context
    assert "`F-000002` at 00:00:45" in context
    assert any(
        "timestamps were aligned from Phase 9.1 frame IDs" in warning
        for warning in result.warnings
    )


@pytest.mark.asyncio
async def test_unattached_model_frame_is_removed_and_reported(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    fake_openai.response_text = analysis_response(unknown_frame_id="F-999999")

    result = await service.generate(VIDEO_ID)

    assert result.status == "completed"
    assert any("Unknown frame IDs were removed" in warning for warning in result.warnings)
    assert "F-999999" not in service.load_file(VIDEO_ID, "lecture_context.md")


@pytest.mark.asyncio
async def test_normalizes_common_model_timestamp_formats(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    payload["topics"][0]["timestamp_range"] = "0:00:00 – 0:00:50"
    payload["instructor_visuals"][0]["timestamps"] = ["0:00:15"]
    fake_openai.response_text = json.dumps(payload)

    await service.generate(VIDEO_ID)

    context = service.load_file(VIDEO_ID, "lecture_context.md")
    assert "time 00:00:00 - 00:00:50" in context
    assert "`F-000001` at 00:00:15" in context


@pytest.mark.asyncio
async def test_invalid_timestamp_is_omitted_and_reported(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, fake_openai, _, _ = handoff_environment
    payload = json.loads(analysis_response())
    payload["topics"][0]["timestamp_range"] = "during the introduction"
    fake_openai.response_text = json.dumps(payload)

    result = await service.generate(VIDEO_ID)

    assert result.status == "completed"
    assert any(
        "invalid timestamp range was omitted from topics item 1" in warning
        for warning in result.warnings
    )
    assert "time during the introduction" not in service.load_file(
        VIDEO_ID,
        "lecture_context.md",
    )


@pytest.mark.asyncio
async def test_status_persistence_failure_rolls_back_replacement(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _, _ = handoff_environment
    await service.generate(VIDEO_ID)
    directory = service.handoff_directory(VIDEO_ID)
    paths = [
        directory / "lecture_context.md",
        directory / "claude_prompt.md",
    ]
    previous_hashes = [
        hashlib.sha256(path.read_bytes()).hexdigest() for path in paths
    ]
    original_save = service._save_status

    def fail_completed_status(status: Phase10HandoffStatus) -> None:
        if status.status == "completed":
            raise OSError("simulated status persistence failure")
        original_save(status)

    monkeypatch.setattr(service, "_save_status", fail_completed_status)
    with pytest.raises(OSError, match="simulated status persistence"):
        await service.generate(VIDEO_ID, regenerate=True)

    assert previous_hashes == [
        hashlib.sha256(path.read_bytes()).hexdigest() for path in paths
    ]
    status = service.load_status(VIDEO_ID)
    assert status.status == "failed"
    assert status.last_successful_generation == 1
    assert status.artifact_available is True


@pytest.mark.asyncio
async def test_existing_phase12_handoff_is_archived_without_data_loss(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, _, _, upload_directory = handoff_environment
    old_directory = upload_directory / VIDEO_ID / "claude_handoff"
    old_directory.mkdir()
    old_files = {
        "lecture_context.md": b"Historical Phase 12 context",
        "claude_prompt.md": b"Historical Phase 12 prompt",
        "handoff_status.json": b'{"schema_version":"12.0"}',
    }
    for name, content in old_files.items():
        (old_directory / name).write_bytes(content)

    await service.generate(VIDEO_ID)

    archives = list((upload_directory / VIDEO_ID).glob("claude_handoff_legacy_phase12_*"))
    assert len(archives) == 1
    assert {
        name: (archives[0] / name).read_bytes()
        for name in old_files
    } == old_files
    assert not (service.handoff_directory(VIDEO_ID) / "images").exists()


@pytest.mark.asyncio
async def test_migrates_previous_sidecar_status_into_handoff_directory(
    handoff_environment: tuple[
        Phase10HandoffService, FakeOpenAIService, dict[str, Path], Path
    ],
) -> None:
    service, _, _, upload_directory = handoff_environment
    await service.generate(VIDEO_ID)

    handoff = service.handoff_directory(VIDEO_ID)
    old_status = upload_directory / VIDEO_ID / "claude_handoff_status.json"
    old_status.write_bytes((handoff / "handoff_status.json").read_bytes())
    (handoff / "handoff_status.json").unlink()
    assert service.load_status(VIDEO_ID).status == "completed"

    await service.generate(VIDEO_ID, regenerate=True)

    assert service.status_path(VIDEO_ID).is_file()
    assert not old_status.exists()
    assert not (upload_directory / VIDEO_ID / ".claude_handoff_status.json").exists()


@pytest.mark.asyncio
async def test_real_phase91_artifacts_preflight_as_one_full_lecture() -> None:
    video_id = "12da828bc60e4d8fb9c9ed54320e2b53"
    settings = get_settings()
    settings.upload_directory = str(
        Path(__file__).resolve().parents[2]
        / "Lecture2Notes_Output"
        / "uploads"
    )
    settings.openai_api_key = "mock-key"
    service = Phase10HandoffService(settings, openai_service=FakeOpenAIService())

    preflight = await service.preflight(video_id)

    assert preflight.source_status == "completed"
    assert preflight.chunk_count == 3
    assert preflight.transcript_segment_count == 232
    assert preflight.unique_frame_count == 17
    assert preflight.resolved_image_count == 17
    assert preflight.ready is True
    assert preflight.estimated_input_tokens <= preflight.input_token_budget
    get_settings.cache_clear()
