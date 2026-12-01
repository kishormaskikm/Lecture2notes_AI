"""API tests for Phase 7 frame selection endpoints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "8" * 32


@pytest.fixture
async def frame_selection_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    directory = tmp_path / "uploads" / VIDEO_ID
    frames_directory = directory / "frames"
    frames_directory.mkdir(parents=True)
    Image.new("RGB", (64, 64), color=(100, 100, 100)).save(frames_directory / "frame_000001.jpg")

    payload = {
        "video_id": VIDEO_ID,
        "interval_seconds": 5.0,
        "output_format": "jpg",
        "frames": [{
            "video_id": VIDEO_ID,
            "frame_id": "F-000001",
            "frame_index": 1,
            "timestamp_seconds": 5.0,
            "timestamp_formatted": "00:00:05",
            "file_path": "frames/frame_000001.jpg",
            "width": 64,
            "height": 64,
        }],
    }
    (frames_directory / "frames_metadata.json").write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_select_and_retrieve_selected_frames(frame_selection_client: AsyncClient) -> None:
    response = await frame_selection_client.post(f"/api/v1/jobs/{VIDEO_ID}/frames/select")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["total_extracted_frames"] == 1
    assert body["total_selected_frames"] == 1

    status = await frame_selection_client.get(f"/api/v1/jobs/{VIDEO_ID}/frames/selection")
    assert status.status_code == 200

    selected = await frame_selection_client.get(f"/api/v1/jobs/{VIDEO_ID}/frames/selected")
    assert selected.status_code == 200
    assert selected.json()["frames"][0]["frame_id"] == "F-000001"
    assert selected.json()["frames"][0]["selection_reason"] == "initial frame"


@pytest.mark.asyncio
async def test_selection_missing_video_returns_404(frame_selection_client: AsyncClient) -> None:
    response = await frame_selection_client.post(f"/api/v1/jobs/{'9' * 32}/frames/select")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_selection_invalid_video_id_returns_404(frame_selection_client: AsyncClient) -> None:
    response = await frame_selection_client.post("/api/v1/jobs/not-valid/frames/select")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_selected_status_before_selection_returns_404(frame_selection_client: AsyncClient) -> None:
    response = await frame_selection_client.get(f"/api/v1/jobs/{'a' * 32}/frames/selected")
    assert response.status_code == 404
