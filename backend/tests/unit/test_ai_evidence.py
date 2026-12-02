"""Unit tests for deterministic Phase 9.1 AI evidence optimization."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.domain.exceptions import AIEvidenceOptimizationError
from app.services.video.ai_evidence import AIEvidenceOptimizationService

VIDEO_ID = "a" * 32


@pytest.fixture
def ai_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    directory = tmp_path / "uploads" / VIDEO_ID
    (directory / "frames").mkdir(parents=True)
    yield directory, get_settings()
    get_settings.cache_clear()


def write_phase9_sources(directory: Path) -> bytes:
    source = {
        "video_id": VIDEO_ID,
        "status": "completed",
        "chunks": [
            {
                "chunk_id": "CHUNK-000001",
                "start_seconds": 0.0,
                "end_seconds": 300.0,
                "transcript_text": "DUPLICATE REPRESENTATION SHOULD NOT APPEAR",
                "transcript_segments": [
                    {"segment_id": "T-000001", "start_seconds": 0.0, "end_seconds": 4.0, "text": "Redis is fast."},
                    {"segment_id": "T-000001", "start_seconds": 0.0, "end_seconds": 4.0, "text": "Redis is fast."},
                    {"segment_id": "T-000002", "start_seconds": 4.0, "end_seconds": 9.0, "text": "It uses an event loop."},
                ],
                "frames": [
                    {"frame_id": "F-000001", "frame_index": 1, "timestamp_seconds": 30.0,
                     "timestamp_formatted": "00:00:30", "file_path": "frames/frame_000001.jpg",
                     "selection_reason": "initial frame"},
                    {"frame_id": "F-000001", "frame_index": 1, "timestamp_seconds": 30.0,
                     "timestamp_formatted": "00:00:30", "file_path": "frames/frame_000001.jpg",
                     "selection_reason": "initial frame"},
                    {"frame_id": "F-000002", "frame_index": 2, "timestamp_seconds": 120.0,
                     "timestamp_formatted": "00:02:00", "file_path": "frames/missing.jpg",
                     "selection_reason": "significant visual change"},
                ],
                "ocr_evidence": [
                    {"frame_id": "F-000001", "timestamp_seconds": 30.0,
                     "timestamp_formatted": "00:00:30", "detected_text": "Redis internals", "text_regions": []},
                ],
            }
        ],
    }
    path = directory / "evidence_chunks.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.asyncio
async def test_successful_generation_preserves_transcript_and_removes_duplicates(ai_environment: tuple[Path, object]) -> None:
    directory, settings = ai_environment
    source_hash = write_phase9_sources(directory)
    (directory / "frames" / "frame_000001.jpg").write_bytes(b"fake-image")

    result = await AIEvidenceOptimizationService(settings).optimize(VIDEO_ID)

    assert result.status in {"completed", "partial"}
    payload = json.loads((directory / "ai_input" / "ai_input_chunks.json").read_text(encoding="utf-8"))
    chunk = payload["chunks"][0]
    assert len(chunk["transcript"]) == 2
    assert "transcript_text" not in chunk
    assert chunk["transcript"][0]["text"] == "Redis is fast."
    assert len(chunk["visual_evidence"]) == 2
    assert chunk["visual_evidence"][0]["ocr_text"] == "Redis internals"
    assert chunk["visual_evidence"][0]["image"]["available"] is True
    assert chunk["visual_evidence"][1]["image"]["available"] is False

    assert hashlib.sha256((directory / "evidence_chunks.json").read_bytes()).hexdigest() == source_hash


@pytest.mark.asyncio
async def test_missing_phase9_artifact_is_fatal(ai_environment: tuple[Path, object]) -> None:
    _, settings = ai_environment

    with pytest.raises(AIEvidenceOptimizationError, match="evidence_chunks.json"):
        await AIEvidenceOptimizationService(settings).optimize(VIDEO_ID)


@pytest.mark.asyncio
async def test_malformed_phase9_json_is_fatal(ai_environment: tuple[Path, object]) -> None:
    directory, settings = ai_environment
    (directory / "evidence_chunks.json").write_text("not json", encoding="utf-8")

    with pytest.raises(AIEvidenceOptimizationError, match="Malformed"):
        await AIEvidenceOptimizationService(settings).optimize(VIDEO_ID)


@pytest.mark.asyncio
async def test_unsafe_image_path_is_reported_as_warning(ai_environment: tuple[Path, object]) -> None:
    directory, settings = ai_environment
    source_hash = write_phase9_sources(directory)
    source = json.loads((directory / "evidence_chunks.json").read_text(encoding="utf-8"))
    source["chunks"][0]["frames"][0]["file_path"] = "../../outside.jpg"
    (directory / "evidence_chunks.json").write_text(json.dumps(source), encoding="utf-8")

    result = await AIEvidenceOptimizationService(settings).optimize(VIDEO_ID)

    assert result.status == "partial"
    assert any("unsafe" in warning for warning in result.warnings)
    assert hashlib.sha256((directory / "evidence_chunks.json").read_bytes()).hexdigest() != source_hash


@pytest.mark.asyncio
async def test_invalid_chunk_time_range_is_skipped(ai_environment: tuple[Path, object]) -> None:
    directory, settings = ai_environment
    (directory / "evidence_chunks.json").write_text(json.dumps({
        "video_id": VIDEO_ID,
        "chunks": [{"chunk_id": "CHUNK-BAD", "start_seconds": 100.0, "end_seconds": 50.0,
                    "transcript_segments": [], "frames": [], "ocr_evidence": []}],
    }), encoding="utf-8")

    result = await AIEvidenceOptimizationService(settings).optimize(VIDEO_ID)

    assert result.status in {"partial", "completed"}
    assert any("invalid time range" in warning for warning in result.warnings)
    payload = json.loads((directory / "ai_input" / "ai_input_chunks.json").read_text(encoding="utf-8"))
    assert payload["chunks"] == []


@pytest.mark.asyncio
async def test_image_manifest_contains_available_and_missing_entries(ai_environment: tuple[Path, object]) -> None:
    directory, settings = ai_environment
    write_phase9_sources(directory)
    (directory / "frames" / "frame_000001.jpg").write_bytes(b"fake-image")

    await AIEvidenceOptimizationService(settings).optimize(VIDEO_ID)

    manifest = json.loads((directory / "ai_input" / "image_manifest.json").read_text(encoding="utf-8"))
    assert manifest["video_id"] == VIDEO_ID
    assert len(manifest["images"]) == 2
    assert manifest["images"][0]["available"] is True
    assert manifest["images"][1]["available"] is False
