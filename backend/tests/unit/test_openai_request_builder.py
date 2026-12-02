"""Unit tests for Phase 10.4 multimodal request preparation."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import get_settings
from app.schemas.openai_phase10 import (
    Phase10ImageManifest,
    Phase10ImageManifestEntry,
    Phase10ImageReference,
    Phase10InputChunk,
    Phase10InputValidation,
    Phase10ResolvedImage,
    Phase10ResolvedImageManifest,
    Phase10ChunkResolvedImages,
    Phase10TranscriptSegment,
    Phase10VisualEvidence,
)
from app.services.openai_request_builder import OpenAIMultimodalRequestBuilder

VIDEO_ID = "2" * 32


def make_chunk_and_resolved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1")
    if "OPENAI_IMAGE_BATCH_SIZE" not in os.environ:
        monkeypatch.setenv("OPENAI_IMAGE_BATCH_SIZE", "2")
    if "OPENAI_IMAGE_DETAIL" not in os.environ:
        monkeypatch.setenv("OPENAI_IMAGE_DETAIL", "high")
    get_settings.cache_clear()
    settings = get_settings()

    video_directory = tmp_path / "uploads" / VIDEO_ID
    frames_directory = video_directory / "frames"
    frames_directory.mkdir(parents=True)

    resolved_images = []
    manifest_entries = []
    visual_evidence = []
    for index, timestamp in enumerate(("00:02:18", "00:02:48", "00:03:20"), start=1):
        filename = f"frame_{index}.jpg"
        Image.new("RGB", (64, 64), color=(index * 60, 100, 150)).save(frames_directory / filename)
        frame_id = f"F-{index:06d}"
        manifest_entries.append(Phase10ImageManifestEntry(
            frame_id=frame_id,
            timestamp=timestamp,
            relative_path=f"frames/{filename}",
            available=True,
        ))
        visual_evidence.append(Phase10VisualEvidence(
            frame_id=frame_id,
            timestamp=timestamp,
            ocr_text=f"OCR for {frame_id}",
            image=Phase10ImageReference(
                available=True,
                relative_path=f"frames/{filename}",
            ),
        ))
        resolved_images.append(Phase10ResolvedImage(
            video_id=VIDEO_ID,
            chunk_id="CHUNK-000001",
            frame_id=frame_id,
            frame_timestamp=timestamp,
            resolved_local_path=str(frames_directory / filename),
            relative_path=f"frames/{filename}",
            image_format="jpeg",
            file_size_bytes=(frames_directory / filename).stat().st_size,
            width=64,
            height=64,
            validation_status="resolved",
        ))

    chunk = Phase10InputChunk(
        video_id=VIDEO_ID,
        chunk_id="CHUNK-000001",
        time_range="00:02:00 - 00:03:30",
        transcript=[
            Phase10TranscriptSegment(start="00:02:10", end="00:02:35", text="API Gateway explanation."),
            Phase10TranscriptSegment(start="00:02:36", end="00:03:05", text="Request routing explanation."),
        ],
        visual_evidence=visual_evidence,
    )
    validated = Phase10InputValidation(
        video_id=VIDEO_ID,
        chunk_count=1,
        total_frames=3,
        chunks=[chunk],
        manifest=Phase10ImageManifest(video_id=VIDEO_ID, images=manifest_entries),
    )
    resolved = Phase10ResolvedImageManifest(
        video_id=VIDEO_ID,
        successfully_resolved=3,
        missing=0,
        invalid=0,
        chunks=[Phase10ChunkResolvedImages(
            video_id=VIDEO_ID,
            chunk_id="CHUNK-000001",
            time_range="00:02:00 - 00:03:30",
            images=resolved_images,
        )],
    )
    return settings, validated, resolved


def test_request_contains_actual_jpeg_data_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, validated, resolved = make_chunk_and_resolved(tmp_path, monkeypatch)

    requests = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)

    assert len(requests) == 2
    first = requests[0]
    assert first.metadata.image_count == 2
    assert first.metadata.frame_ids == ["F-000001", "F-000002"]
    assert first.metadata.model == "gpt-4.1"

    user_content = first.input_items[1]["content"]
    image_entries = [item for item in user_content if item.get("type") == "input_image"]
    assert len(image_entries) == 2
    assert image_entries[0]["image_url"].startswith("data:image/jpeg;base64,")
    assert image_entries[0]["detail"] == "high"


def test_timestamp_association_uses_nearest_transcript_segment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, validated, resolved = make_chunk_and_resolved(tmp_path, monkeypatch)

    requests = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)

    first_text = requests[0].input_items[1]["content"][0]["text"]
    assert "API Gateway explanation." in first_text
    assert "OCR for F-000001" in first_text
    assert "00:02:18" in first_text


def test_preview_does_not_expose_base64(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, validated, resolved = make_chunk_and_resolved(tmp_path, monkeypatch)
    builder = OpenAIMultimodalRequestBuilder(settings)

    requests = builder.build_all(validated, resolved)
    previews = builder.build_preview(requests)

    assert len(previews) == 2
    assert previews[0].image_count == 2
    preview_dump = [preview.model_dump_json() for preview in previews]
    assert all("base64" not in item for item in preview_dump)


def test_empty_image_collection_creates_text_batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, validated, resolved = make_chunk_and_resolved(tmp_path, monkeypatch)
    resolved.chunks[0].images = []

    requests = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)

    assert len(requests) == 1
    assert requests[0].metadata.image_count == 0


def test_missing_image_is_not_included(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, validated, resolved = make_chunk_and_resolved(tmp_path, monkeypatch)
    resolved.chunks[0].images[0].validation_status = "missing"
    resolved.chunks[0].images[0].resolved_local_path = None

    requests = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)

    assert all(request.metadata.frame_ids.count("F-000001") == 0 for request in requests)


def test_batch_size_and_detail_are_configurable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_IMAGE_BATCH_SIZE", "1")
    monkeypatch.setenv("OPENAI_IMAGE_DETAIL", "low")
    settings, validated, resolved = make_chunk_and_resolved(tmp_path, monkeypatch)

    requests = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)

    assert len(requests) == 3
    assert all(request.metadata.image_detail == "low" for request in requests)


def test_real_phase10_artifacts_prepare_requests() -> None:
    from app.core.config import get_settings
    from app.services.openai_input import Phase10InputValidator
    import asyncio

    settings = get_settings()
    settings.upload_directory = str(
        Path(__file__).resolve().parents[2] / "Lecture2Notes_Output" / "uploads"
    )
    video_id = "12da828bc60e4d8fb9c9ed54320e2b53"

    validated = asyncio.run(Phase10InputValidator(settings).validate(video_id))

    from app.services.image_resolver import Phase10ImageResolver
    resolved = Phase10ImageResolver(settings).resolve(validated)
    requests = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)

    assert len(requests) > 0
    assert all(request.metadata.video_id == video_id for request in requests)
