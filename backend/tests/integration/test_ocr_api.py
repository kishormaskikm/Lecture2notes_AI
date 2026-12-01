"""API tests for Phase 8 OCR endpoints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "d" * 32


@pytest.fixture
async def ocr_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    directory = tmp_path / "uploads" / VIDEO_ID
    frames_directory = directory / "frames"
    frames_directory.mkdir(parents=True)
    Image.new("RGB", (64, 64), color=(255, 255, 255)).save(frames_directory / "frame_000001.jpg")

    selected = {
        "video_id": VIDEO_ID,
        "total_extracted_frames": 1,
        "total_selected_frames": 1,
        "total_skipped_frames": 0,
        "deduplication_method": "dhash",
        "similarity_threshold": 8,
        "processing_timestamp": "2026-12-01T00:00:00Z",
        "frames": [{
            "video_id": VIDEO_ID,
            "frame_id": "F-000001",
            "frame_index": 1,
            "timestamp_seconds": 5.0,
            "timestamp_formatted": "00:00:05",
            "file_path": "frames/frame_000001.jpg",
            "width": 64,
            "height": 64,
            "selection_reason": "initial frame",
            "similarity_score": 1.0,
        }],
    }
    (frames_directory / "selected_frames_metadata.json").write_text(
        json.dumps(selected), encoding="utf-8"
    )

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("OCR_ENGINE", "tesseract")
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_trigger_and_retrieve_ocr(ocr_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.video import ocr as ocr_module

    class FakeEngine:
        def process_image(self, image_path: Path):
            return [{
                "text": "Architecture Diagram",
                "confidence": 91.0,
                "bounding_box": {"x1": 5, "y1": 6, "x2": 55, "y2": 30},
            }], "Architecture Diagram"

    monkeypatch.setattr(ocr_module, "TesseractAdapter", lambda *args, **kwargs: FakeEngine())

    response = await ocr_client.post(f"/api/v1/jobs/{VIDEO_ID}/ocr")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["ocr_engine"] == "tesseract"
    assert body["total_frames_processed"] == 1
    assert body["total_frames_with_text"] == 1
    assert body["total_text_regions"] == 1

    retrieval = await ocr_client.get(f"/api/v1/jobs/{VIDEO_ID}/ocr")
    assert retrieval.status_code == 200
    assert retrieval.json()["frames"][0]["detected_text"] == "Architecture Diagram"


@pytest.mark.asyncio
async def test_ocr_missing_video_returns_404(ocr_client: AsyncClient) -> None:
    response = await ocr_client.post(f"/api/v1/jobs/{'e' * 32}/ocr")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_ocr_invalid_video_id_returns_404(ocr_client: AsyncClient) -> None:
    response = await ocr_client.post("/api/v1/jobs/not-valid/ocr")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_ocr_status_before_processing_returns_404(ocr_client: AsyncClient) -> None:
    response = await ocr_client.get(f"/api/v1/jobs/{'a' * 32}/ocr")
    assert response.status_code == 404
