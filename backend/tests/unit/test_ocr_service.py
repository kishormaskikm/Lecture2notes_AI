"""Unit tests for Phase 8 OCR processing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import get_settings
from app.domain.exceptions import OCRProcessingError, NotFoundError
from app.services.video.ocr import OCRService

VIDEO_ID = "c" * 32


class FakeOCREngine:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def process_image(self, image_path: Path):
        if self.fail:
            raise RuntimeError("engine failure")
        if "no-text" in image_path.name:
            return [], ""
        return [
            {
                "text": "Redis  Cache",
                "confidence": 96.2,
                "bounding_box": {"x1": 10, "y1": 20, "x2": 110, "y2": 50},
            }
        ], "Redis  Cache"


@pytest.fixture
def ocr_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("OCR_ENGINE", "tesseract")
    get_settings.cache_clear()

    directory = tmp_path / "uploads" / VIDEO_ID
    frames_directory = directory / "frames"
    frames_directory.mkdir(parents=True)
    yield directory, get_settings()
    get_settings.cache_clear()


def seed_selected_metadata(directory: Path, names: list[str]) -> None:
    frames = []
    for index, name in enumerate(names, start=1):
        frames.append({
            "video_id": VIDEO_ID,
            "frame_id": f"F-{index:06d}",
            "frame_index": index,
            "timestamp_seconds": float(index * 5),
            "timestamp_formatted": f"00:00:{index * 5:02d}",
            "file_path": f"frames/{name}",
            "width": 64,
            "height": 64,
            "selection_reason": "significant visual change",
            "similarity_score": 0.5,
        })
    payload = {
        "video_id": VIDEO_ID,
        "total_extracted_frames": len(names),
        "total_selected_frames": len(names),
        "total_skipped_frames": 0,
        "deduplication_method": "dhash",
        "similarity_threshold": 8,
        "processing_timestamp": "2026-12-01T00:00:00Z",
        "frames": frames,
    }
    (directory / "frames" / "selected_frames_metadata.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


@pytest.mark.asyncio
async def test_ocr_extracts_text_regions_and_persists_artifacts(ocr_environment: tuple[Path, object]) -> None:
    directory, settings = ocr_environment
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(directory / "frames" / "one.jpg")
    seed_selected_metadata(directory, ["one.jpg"])

    result = await OCRService(settings, engine=FakeOCREngine()).process(VIDEO_ID)

    assert result.status == "completed"
    assert result.total_frames_processed == 1
    assert result.total_frames_with_text == 1
    assert result.total_text_regions == 1
    assert result.frames[0].detected_text == "Redis Cache"
    assert result.frames[0].text_regions[0].confidence == 96.2
    assert result.frames[0].text_regions[0].bounding_box == {
        "x1": 10, "y1": 20, "x2": 110, "y2": 50
    }
    assert (directory / "ocr_results.json").is_file()
    assert (directory / "ocr_text.txt").is_file()


@pytest.mark.asyncio
async def test_empty_text_frame_is_recorded(ocr_environment: tuple[Path, object]) -> None:
    directory, settings = ocr_environment
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(directory / "frames" / "no-text.jpg")
    seed_selected_metadata(directory, ["no-text.jpg"])

    result = await OCRService(settings, engine=FakeOCREngine()).process(VIDEO_ID)

    assert result.status == "completed"
    assert result.total_frames_processed == 1
    assert result.total_frames_with_text == 0
    assert result.total_text_regions == 0


@pytest.mark.asyncio
async def test_missing_frame_is_recorded_and_processing_continues(ocr_environment: tuple[Path, object]) -> None:
    directory, settings = ocr_environment
    seed_selected_metadata(directory, ["missing.jpg", "valid.jpg"])
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(directory / "frames" / "valid.jpg")

    result = await OCRService(settings, engine=FakeOCREngine()).process(VIDEO_ID)

    assert result.status == "partial"
    assert result.total_frames_processed == 2
    assert result.frames[0].error is not None
    assert result.frames[1].detected_text == "Redis Cache"


@pytest.mark.asyncio
async def test_corrupt_image_is_recorded_as_frame_error(ocr_environment: tuple[Path, object]) -> None:
    directory, settings = ocr_environment
    (directory / "frames" / "corrupt.jpg").write_bytes(b"not an image")
    seed_selected_metadata(directory, ["corrupt.jpg"])

    result = await OCRService(settings, engine=FakeOCREngine()).process(VIDEO_ID)

    assert result.status == "partial"
    assert result.frames[0].error is not None


@pytest.mark.asyncio
async def test_missing_selected_metadata_returns_not_found(ocr_environment: tuple[Path, object]) -> None:
    _, settings = ocr_environment

    with pytest.raises(NotFoundError, match="Selected frame metadata"):
        await OCRService(settings, engine=FakeOCREngine()).process(VIDEO_ID)


@pytest.mark.asyncio
async def test_engine_failure_is_retried_and_persisted(ocr_environment: tuple[Path, object]) -> None:
    directory, settings = ocr_environment
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(directory / "frames" / "one.jpg")
    seed_selected_metadata(directory, ["one.jpg"])

    result = await OCRService(settings, engine=FakeOCREngine(fail=True)).process(VIDEO_ID)

    assert result.status == "partial"
    assert result.frames[0].error == "engine failure"

    retried = await OCRService(settings, engine=FakeOCREngine()).process(VIDEO_ID, retry=True)
    assert retried.status == "completed"
