"""API tests for the video metadata retrieval endpoint."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app
from app.schemas.video_metadata import VideoMetadata

# A minimal valid MP4 header (passes container signature check in staging).
VALID_MP4 = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"

VIDEO_ID = "a" * 32


def _sample_metadata_dict(video_id: str = VIDEO_ID) -> dict:
    """Return a serialisable metadata dict for seeding test fixtures."""
    return {
        "video_id": video_id,
        "filename": "lecture.mp4",
        "file_size_bytes": 1024,
        "format": {
            "format_name": "mov,mp4",
            "format_long_name": "QuickTime / MOV",
            "duration_seconds": 90.0,
            "size_bytes": 1024,
            "bit_rate": 100000,
            "nb_streams": 2,
        },
        "video_streams": [
            {
                "index": 0,
                "codec_name": "h264",
                "codec_long_name": "H.264 / AVC",
                "profile": "High",
                "width": 1920,
                "height": 1080,
                "display_aspect_ratio": "16:9",
                "pix_fmt": "yuv420p",
                "avg_frame_rate": "30/1",
                "r_frame_rate": "30/1",
                "fps": 30.0,
                "nb_frames": 2700,
                "duration_seconds": 90.0,
                "bit_rate": 90000,
                "level": 41,
            },
        ],
        "audio_streams": [
            {
                "index": 1,
                "codec_name": "aac",
                "codec_long_name": "AAC",
                "profile": "LC",
                "sample_rate": 44100,
                "channels": 2,
                "channel_layout": "stereo",
                "bit_rate": 128000,
                "duration_seconds": 90.0,
            },
        ],
        "duration_seconds": 90.0,
        "video_codec": "h264",
        "audio_codec": "aac",
        "width": 1920,
        "height": 1080,
        "fps": 30.0,
        "frame_count": 2700,
        "has_video": True,
        "has_audio": True,
        "extracted_at": "2026-11-30T12:00:00Z",
    }


@pytest.fixture
def _seed_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create an upload directory with pre-seeded source_metadata.json."""
    upload_dir = tmp_path / "uploads"
    video_dir = upload_dir / VIDEO_ID
    video_dir.mkdir(parents=True)
    metadata_path = video_dir / "source_metadata.json"
    metadata_path.write_text(
        json.dumps(_sample_metadata_dict()),
        encoding="utf-8",
    )
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_dir))
    get_settings.cache_clear()
    return video_dir


@pytest.fixture
async def metadata_client(_seed_metadata, tmp_path: Path):
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    get_settings.cache_clear()


# ── Tests ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_metadata_returns_200(metadata_client: AsyncClient) -> None:
    """GET /api/v1/jobs/{video_id}/metadata should return persisted metadata."""
    resp = await metadata_client.get(f"/api/v1/jobs/{VIDEO_ID}/metadata")

    assert resp.status_code == 200
    body = resp.json()
    assert body["video_id"] == VIDEO_ID
    assert body["duration_seconds"] == 90.0
    assert body["video_codec"] == "h264"
    assert body["audio_codec"] == "aac"
    assert body["width"] == 1920
    assert body["height"] == 1080
    assert body["fps"] == 30.0
    assert body["frame_count"] == 2700
    assert body["has_video"] is True
    assert body["has_audio"] is True
    assert body["format"]["format_name"] == "mov,mp4"
    assert len(body["video_streams"]) == 1
    assert len(body["audio_streams"]) == 1


@pytest.mark.asyncio
async def test_get_metadata_nonexistent_video(metadata_client: AsyncClient) -> None:
    """GET metadata for a missing video should return 404."""
    resp = await metadata_client.get(f"/api/v1/jobs/{'b' * 32}/metadata")
    assert resp.status_code == 404
    assert "error" in resp.json()


@pytest.mark.asyncio
async def test_get_metadata_invalid_video_id(metadata_client: AsyncClient) -> None:
    """GET metadata with an invalid ID format should return 404."""
    resp = await metadata_client.get("/api/v1/jobs/not-a-valid-id/metadata")
    assert resp.status_code == 404

    resp2 = await metadata_client.get("/api/v1/jobs/../../../etc/passwd/metadata")
    assert resp2.status_code == 404


@pytest.mark.asyncio
async def test_upload_still_works_without_ffprobe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Upload should succeed even when FFprobe is not available."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("MAX_UPLOAD_SIZE_BYTES", "32")
    monkeypatch.setenv("FFPROBE_EXECUTABLE", "nonexistent_binary")
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/api/v1/jobs",
            files={"file": ("lecture.mp4", VALID_MP4, "video/mp4")},
        )

    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "uploaded"
    assert body["filename"] == "lecture.mp4"
    # Metadata fields are None because FFprobe failed gracefully.
    assert body["duration_seconds"] is None
    assert body["width"] is None
    assert body["height"] is None
    assert body["has_audio"] is None
    get_settings.cache_clear()
