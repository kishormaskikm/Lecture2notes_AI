"""Unit tests for Phase 9 evidence alignment and chunking."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.domain.exceptions import EvidenceAlignmentError, NotFoundError
from app.services.video.evidence import EvidenceAlignmentService

VIDEO_ID = "9" * 32


@pytest.fixture
def evidence_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("EVIDENCE_CHUNK_DURATION_SECONDS", "300")
    monkeypatch.setenv("EVIDENCE_CHUNK_OVERLAP_SECONDS", "30")
    get_settings.cache_clear()

    directory = tmp_path / "uploads" / VIDEO_ID
    (directory / "frames").mkdir(parents=True)
    yield directory, get_settings()
    get_settings.cache_clear()


def write_sources(directory: Path, duration: float = 650.0) -> None:
    (directory / "source_metadata.json").write_text(
        json.dumps({"duration_seconds": duration}), encoding="utf-8"
    )
    (directory / "transcript.json").write_text(
        json.dumps({
            "video_id": VIDEO_ID,
            "segments": [
                {"segment_id": "T-000001", "start_seconds": 290.0, "end_seconds": 310.0, "text": "crossing segment"},
                {"segment_id": "T-000002", "start_seconds": 320.0, "end_seconds": 330.0, "text": "second segment"},
            ],
        }), encoding="utf-8"
    )
    (directory / "frames" / "selected_frames_metadata.json").write_text(
        json.dumps({
            "video_id": VIDEO_ID,
            "frames": [
                {"frame_id": "F-000001", "frame_index": 1, "timestamp_seconds": 300.0,
                 "timestamp_formatted": "00:05:00", "file_path": "frames/frame_300.jpg",
                 "selection_reason": "significant visual change", "width": 1920, "height": 1080},
                {"frame_id": "F-000002", "frame_index": 2, "timestamp_seconds": 320.0,
                 "timestamp_formatted": "00:05:20", "file_path": "frames/frame_320.jpg",
                 "selection_reason": "representative frame", "width": 1920, "height": 1080},
            ],
        }), encoding="utf-8"
    )
    (directory / "ocr_results.json").write_text(
        json.dumps({
            "video_id": VIDEO_ID,
            "status": "completed",
            "frames": [
                {"frame_id": "F-000001", "frame_index": 1, "timestamp_seconds": 300.0,
                 "timestamp_formatted": "00:05:00", "detected_text": "Architecture", "text_regions": []},
                {"frame_id": "F-000002", "frame_index": 2, "timestamp_seconds": 320.0,
                 "timestamp_formatted": "00:05:20", "detected_text": "Redis Cache", "text_regions": []},
            ],
        }), encoding="utf-8"
    )


@pytest.mark.asyncio
async def test_short_lecture_creates_one_chunk(evidence_environment: tuple[Path, object]) -> None:
    directory, settings = evidence_environment
    write_sources(directory, duration=120.0)

    artifact = await EvidenceAlignmentService(settings).align(VIDEO_ID)

    assert artifact.status == "completed"
    assert artifact.total_chunks == 1
    assert artifact.chunks[0].start_seconds == 0.0
    assert artifact.chunks[0].end_seconds == 120.0


@pytest.mark.asyncio
async def test_long_lecture_uses_overlap_and_crossing_segment(evidence_environment: tuple[Path, object]) -> None:
    directory, settings = evidence_environment
    write_sources(directory, duration=650.0)

    artifact = await EvidenceAlignmentService(settings).align(VIDEO_ID)

    assert artifact.total_chunks == 3
    assert artifact.chunks[0].end_seconds == 300.0
    assert artifact.chunks[1].start_seconds == 270.0
    assert artifact.chunks[1].end_seconds == 570.0
    assert any(segment.segment_id == "T-000001" for segment in artifact.chunks[1].transcript_segments)


@pytest.mark.asyncio
async def test_ocr_associates_by_frame_id(evidence_environment: tuple[Path, object]) -> None:
    directory, settings = evidence_environment
    write_sources(directory, duration=650.0)

    artifact = await EvidenceAlignmentService(settings).align(VIDEO_ID)

    second_chunk = artifact.chunks[1]
    assert [frame.frame_id for frame in second_chunk.frames] == ["F-000001", "F-000002"]
    assert [ocr.frame_id for ocr in second_chunk.ocr_evidence] == ["F-000001", "F-000002"]


@pytest.mark.asyncio
async def test_missing_sources_are_partial(evidence_environment: tuple[Path, object]) -> None:
    directory, settings = evidence_environment
    (directory / "source_metadata.json").write_text(json.dumps({"duration_seconds": 50.0}), encoding="utf-8")

    artifact = await EvidenceAlignmentService(settings).align(VIDEO_ID)

    assert artifact.status == "partial"
    assert "transcript" in artifact.missing_sources
    assert "selected_frames" in artifact.missing_sources
    assert "ocr" in artifact.missing_sources


@pytest.mark.asyncio
async def test_corrupted_json_marks_source_missing(evidence_environment: tuple[Path, object]) -> None:
    directory, settings = evidence_environment
    (directory / "source_metadata.json").write_text(json.dumps({"duration_seconds": 100.0}), encoding="utf-8")
    (directory / "transcript.json").write_text("not json", encoding="utf-8")

    artifact = await EvidenceAlignmentService(settings).align(VIDEO_ID)

    assert artifact.status == "partial"
    assert "transcript" in artifact.missing_sources


@pytest.mark.asyncio
async def test_invalid_chunk_configuration(evidence_environment: tuple[Path, object]) -> None:
    _, settings = evidence_environment

    with pytest.raises(EvidenceAlignmentError, match="overlap"):
        await EvidenceAlignmentService(settings).align(VIDEO_ID, chunk_duration_seconds=30, chunk_overlap_seconds=30)


@pytest.mark.asyncio
async def test_missing_video_returns_not_found(evidence_environment: tuple[Path, object]) -> None:
    _, settings = evidence_environment

    with pytest.raises(NotFoundError, match="not found"):
        await EvidenceAlignmentService(settings).align("a" * 32)


@pytest.mark.asyncio
async def test_artifact_and_preview_are_generated(evidence_environment: tuple[Path, object]) -> None:
    directory, settings = evidence_environment
    write_sources(directory, duration=650.0)

    artifact = await EvidenceAlignmentService(settings).align(VIDEO_ID)

    assert (directory / "evidence_chunks.json").is_file()
    assert (directory / "evidence_chunks_preview.md").is_file()
    assert artifact.total_chunks == 3
