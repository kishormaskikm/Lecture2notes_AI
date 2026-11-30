"""API tests for single-video upload behavior."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app

VALID_MP4 = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"


@pytest.fixture
async def upload_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("MAX_UPLOAD_SIZE_BYTES", "32")
    get_settings.cache_clear()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_upload_saves_video_and_returns_metadata(upload_client: AsyncClient, tmp_path: Path) -> None:
    response = await upload_client.post(
        "/api/v1/jobs",
        files={"file": (r"C:\\lectures\\intro.mp4", VALID_MP4, "video/mp4")},
    )

    assert response.status_code == 201
    result = response.json()
    assert result["filename"] == "intro.mp4"
    assert result["file_size"] == len(VALID_MP4)
    assert result["status"] == "uploaded"
    video_path = tmp_path / "uploads" / result["video_id"] / f"{result['video_id']}.mp4"
    assert video_path.read_bytes() == VALID_MP4


@pytest.mark.asyncio
async def test_upload_does_not_create_compressed_copy_when_disabled(
    upload_client: AsyncClient,
    tmp_path: Path,
) -> None:
    response = await upload_client.post(
        "/api/v1/jobs",
        files={"file": ("intro.mp4", VALID_MP4, "video/mp4")},
    )

    assert response.status_code == 201
    video_id = response.json()["video_id"]
    video_directory = tmp_path / "uploads" / video_id
    stored = video_directory / f"{video_id}.mp4"
    assert stored.read_bytes() == VALID_MP4
    assert not (video_directory / "compressed.mp4").exists()
    assert not (video_directory / "upload.part").exists()


@pytest.mark.asyncio
async def test_upload_rejects_unsupported_extension(upload_client: AsyncClient) -> None:
    response = await upload_client.post(
        "/api/v1/jobs",
        files={"file": ("notes.txt", VALID_MP4, "text/plain")},
    )

    assert response.status_code == 422
    assert "Unsupported video format" in response.json()["error"]["message"]


@pytest.mark.asyncio
async def test_upload_rejects_container_signature_mismatch(upload_client: AsyncClient) -> None:
    response = await upload_client.post(
        "/api/v1/jobs",
        files={"file": ("fake.mp4", b"not a video file", "video/mp4")},
    )

    assert response.status_code == 422
    assert "do not match" in response.json()["error"]["message"]


@pytest.mark.asyncio
async def test_upload_rejects_oversized_file(upload_client: AsyncClient) -> None:
    response = await upload_client.post(
        "/api/v1/jobs",
        files={"file": ("large.mp4", VALID_MP4 + b"x" * 32, "video/mp4")},
    )

    assert response.status_code == 413
    assert "maximum size" in response.json()["error"]["message"]


@pytest.mark.asyncio
async def test_upload_rejects_empty_file(upload_client: AsyncClient) -> None:
    response = await upload_client.post(
        "/api/v1/jobs",
        files={"file": ("empty.mp4", b"", "video/mp4")},
    )

    assert response.status_code == 422