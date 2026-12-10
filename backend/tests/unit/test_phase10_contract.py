"""Unit tests for the Phase 10.1 input contract and real Phase 9.1 fixture."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.domain.exceptions import EvidenceAlignmentError
from app.services.openai_input import Phase10InputValidator

VIDEO_ID = "12da828bc60e4d8fb9c9ed54320e2b53"


@pytest.fixture
def contract_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    directory = tmp_path / "uploads" / VIDEO_ID
    (directory / "ai_input").mkdir(parents=True)
    yield directory, get_settings()
    get_settings.cache_clear()


def write_valid_contract(directory: Path) -> None:
    ai_directory = directory / "ai_input"
    (ai_directory / "ai_input_chunks.json").write_text(json.dumps({
        "video_id": VIDEO_ID,
        "chunks": [{
            "video_id": VIDEO_ID,
            "chunk_id": "CHUNK-000001",
            "time_range": "00:00:00 - 00:05:00",
            "transcript": [{"start": "00:00:00", "end": "00:00:04.320", "text": "Redis is fast."}],
            "visual_evidence": [{
                "frame_id": "F-000001",
                "timestamp": "00:00:30",
                "ocr_text": "Redis internals",
                "image": {"available": True, "relative_path": "frames/frame_000001.jpg"},
            }],
        }],
    }), encoding="utf-8")
    (ai_directory / "image_manifest.json").write_text(json.dumps({
        "video_id": VIDEO_ID,
        "images": [{
            "frame_id": "F-000001",
            "timestamp": "00:00:30",
            "relative_path": "frames/frame_000001.jpg",
            "available": True,
        }],
    }), encoding="utf-8")


@pytest.mark.asyncio
async def test_valid_phase91_contract(contract_environment: tuple[Path, object]) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)
    (directory / "frames").mkdir()
    (directory / "frames" / "frame_000001.jpg").write_bytes(b"jpg")

    result = await Phase10InputValidator(settings).validate(VIDEO_ID)

    assert result.schema_version == "10.1"
    assert result.chunk_count == 1
    assert result.total_frames == 1
    assert result.chunks[0].chunk_id == "CHUNK-000001"
    assert result.manifest.images[0].available is True


@pytest.mark.asyncio
async def test_missing_image_is_warning(contract_environment: tuple[Path, object]) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)

    result = await Phase10InputValidator(settings).validate(VIDEO_ID)

    assert result.chunks[0].visual_evidence[0].image.available is False
    assert any("unavailable" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_duplicate_frame_reference_is_warning(contract_environment: tuple[Path, object]) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)
    chunk_path = directory / "ai_input" / "ai_input_chunks.json"
    payload = json.loads(chunk_path.read_text(encoding="utf-8"))
    payload["chunks"][0]["visual_evidence"].append(payload["chunks"][0]["visual_evidence"][0].copy())
    chunk_path.write_text(json.dumps(payload), encoding="utf-8")

    result = await Phase10InputValidator(settings).validate(VIDEO_ID)

    assert len(result.chunks[0].visual_evidence) == 1
    assert any("Duplicate frame reference" in warning for warning in result.warnings)


@pytest.mark.asyncio
async def test_invalid_time_range_is_fatal(contract_environment: tuple[Path, object]) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)
    chunk_path = directory / "ai_input" / "ai_input_chunks.json"
    payload = json.loads(chunk_path.read_text(encoding="utf-8"))
    payload["chunks"][0]["time_range"] = "bad range"
    chunk_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(EvidenceAlignmentError, match="time_range"):
        await Phase10InputValidator(settings).validate(VIDEO_ID)


@pytest.mark.asyncio
async def test_transcript_must_overlap_its_chunk_time_range(
    contract_environment: tuple[Path, object],
) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)
    chunk_path = directory / "ai_input" / "ai_input_chunks.json"
    payload = json.loads(chunk_path.read_text(encoding="utf-8"))
    payload["chunks"][0]["time_range"] = "00:10:00 - 00:15:00"
    chunk_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(EvidenceAlignmentError, match="falls outside"):
        await Phase10InputValidator(settings).validate(VIDEO_ID)


@pytest.mark.asyncio
async def test_visual_image_reference_must_match_manifest(
    contract_environment: tuple[Path, object],
) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)
    chunk_path = directory / "ai_input" / "ai_input_chunks.json"
    payload = json.loads(chunk_path.read_text(encoding="utf-8"))
    payload["chunks"][0]["visual_evidence"][0]["image"]["relative_path"] = (
        "frames/other.jpg"
    )
    chunk_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(EvidenceAlignmentError, match="does not match the image manifest"):
        await Phase10InputValidator(settings).validate(VIDEO_ID)


@pytest.mark.asyncio
async def test_malformed_manifest_is_fatal(contract_environment: tuple[Path, object]) -> None:
    directory, settings = contract_environment
    write_valid_contract(directory)
    (directory / "ai_input" / "image_manifest.json").write_text("not json", encoding="utf-8")

    with pytest.raises(EvidenceAlignmentError, match="Malformed"):
        await Phase10InputValidator(settings).validate(VIDEO_ID)


@pytest.mark.asyncio
async def test_real_phase91_artifact_validates() -> None:
    video_id = "12da828bc60e4d8fb9c9ed54320e2b53"
    settings = get_settings()
    settings.upload_directory = str(
        Path(__file__).resolve().parents[2] / "Lecture2Notes_Output" / "uploads"
    )

    result = await Phase10InputValidator(settings).validate(video_id)

    assert result.schema_version == "10.1"
    assert result.chunk_count == 3
    assert result.total_frames == 21
