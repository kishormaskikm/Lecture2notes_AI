"""API tests for Phase 4 audio extraction endpoints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "c" * 32


@pytest.fixture
async def audio_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    upload_directory = tmp_path / "uploads"
    video_directory = upload_directory / VIDEO_ID
    video_directory.mkdir(parents=True)
    video_path = video_directory / f"{VIDEO_ID}.mp4"
    video_path.write_bytes(b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00")
    (video_directory / "source_metadata.json").write_text(
        json.dumps({"has_audio": True}),
        encoding="utf-8",
    )

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_extract_audio_returns_metadata(audio_client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.video import audio as audio_module

    class FakeFFmpeg:
        async def extract_audio(self, source: Path, destination: Path, sample_rate: int, channels: int) -> None:
            destination.write_bytes(b"RIFF" + (b"\x00" * 100))

    class FakeFFprobe:
        async def inspect(self, path: Path) -> dict:
            return {"streams": [{"codec_type": "audio", "sample_rate": "16000", "channels": 1}]}

    monkeypatch.setattr(audio_module, "FFmpegAdapter", lambda executable="ffmpeg": FakeFFmpeg())
    monkeypatch.setattr(audio_module, "FFprobeAdapter", lambda executable="ffprobe": FakeFFprobe())

    response = await audio_client.post(f"/api/v1/jobs/{VIDEO_ID}/audio/extract")

    assert response.status_code == 201
    body = response.json()
    assert body["video_id"] == VIDEO_ID
    assert body["format"] == "wav"
    assert body["sample_rate"] == 16000
    assert body["channels"] == 1
    assert body["status"] == "extracted"

    wav_path = tmp_path / "uploads" / VIDEO_ID / "audio" / f"{VIDEO_ID}_extracted_audio.wav"
    assert wav_path.is_file()

    retrieval = await audio_client.get(f"/api/v1/jobs/{VIDEO_ID}/audio")
    assert retrieval.status_code == 200
    assert retrieval.json()["status"] == "extracted"


@pytest.mark.asyncio
async def test_extract_audio_missing_video_returns_404(audio_client: AsyncClient) -> None:
    response = await audio_client.post(f"/api/v1/jobs/{'d' * 32}/audio/extract")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_extract_audio_invalid_id_returns_404(audio_client: AsyncClient) -> None:
    response = await audio_client.post("/api/v1/jobs/not-a-valid-id/audio/extract")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_audio_before_extraction_returns_404(audio_client: AsyncClient) -> None:
    response = await audio_client.get(f"/api/v1/jobs/{VIDEO_ID}/audio")
    assert response.status_code == 404
