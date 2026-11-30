"""API tests for Phase 6 frame extraction endpoints."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "1" * 32


@pytest.fixture
async def frame_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    directory = tmp_path / "uploads" / VIDEO_ID
    directory.mkdir(parents=True)
    (directory / f"{VIDEO_ID}.mp4").write_bytes(b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00")

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("FRAME_EXTRACTION_INTERVAL_SECONDS", "5")
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_extract_and_retrieve_frame_results(frame_client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.video import frames as frames_module

    class FakeFFmpeg:
        async def extract_frames(
            self,
            source: Path,
            output_directory: Path,
            interval_seconds: float,
            output_format: str,
            jpeg_quality: int,
        ) -> None:
            Image.new("RGB", (1280, 720), color=(30, 60, 90)).save(
                output_directory / "frame_000001.jpg",
                quality=90,
            )

    monkeypatch.setattr(frames_module, "FFmpegAdapter", lambda executable="ffmpeg": FakeFFmpeg())

    response = await frame_client.post(f"/api/v1/jobs/{VIDEO_ID}/frames/extract")

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["total_frames"] == 1

    status_response = await frame_client.get(f"/api/v1/jobs/{VIDEO_ID}/frames")
    assert status_response.status_code == 200

    index_response = await frame_client.get(f"/api/v1/jobs/{VIDEO_ID}/frames/index")
    assert index_response.status_code == 200
    index = index_response.json()
    assert index["video_id"] == VIDEO_ID
    assert len(index["frames"]) == 1
    assert index["frames"][0]["timestamp_seconds"] == 5.0


@pytest.mark.asyncio
async def test_invalid_video_id_returns_404(frame_client: AsyncClient) -> None:
    response = await frame_client.post("/api/v1/jobs/not-a-valid-id/frames/extract")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_missing_video_returns_404(frame_client: AsyncClient) -> None:
    missing_id = "2" * 32
    response = await frame_client.post(f"/api/v1/jobs/{missing_id}/frames/extract")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_frame_status_before_extraction_returns_404(frame_client: AsyncClient) -> None:
    other_id = "3" * 32
    response = await frame_client.get(f"/api/v1/jobs/{other_id}/frames")
    assert response.status_code == 404
