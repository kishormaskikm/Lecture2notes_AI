"""API tests for Phase 5 transcription endpoints."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "e" * 32


@pytest.fixture
async def transcription_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    directory = tmp_path / "uploads" / VIDEO_ID
    audio_directory = directory / "audio"
    audio_directory.mkdir(parents=True)
    (audio_directory / f"{VIDEO_ID}_extracted_audio.wav").write_bytes(b"RIFF" + (b"\x00" * 100))

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_transcribe_and_retrieve_status_and_json(transcription_client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.video import transcription as transcription_module

    class FakeAdapter:
        def transcribe(self, audio_path: str, language: str, beam_size: int, vad_filter: bool):
            segments = [SimpleNamespace(start=0.0, end=2.0, text="Hello lecture")]
            info = SimpleNamespace(language="en", language_probability=0.98)
            return iter(segments), info, "cpu", "int8"

    monkeypatch.setattr(transcription_module, "FasterWhisperAdapter", lambda *args: FakeAdapter())

    response = await transcription_client.post(f"/api/v1/jobs/{VIDEO_ID}/transcribe")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["segment_count"] == 1
    assert body["device"] == "cpu"

    status_response = await transcription_client.get(f"/api/v1/jobs/{VIDEO_ID}/transcription")
    assert status_response.status_code == 200

    transcript_response = await transcription_client.get(f"/api/v1/jobs/{VIDEO_ID}/transcript")
    assert transcript_response.status_code == 200
    assert transcript_response.json()["segments"][0]["text"] == "Hello lecture"

    directory = tmp_path / "uploads" / VIDEO_ID
    assert (directory / "subtitles.srt").is_file()
    assert (directory / "transcript.json").is_file()


@pytest.mark.asyncio
async def test_missing_wav_returns_404(transcription_client: AsyncClient) -> None:
    missing_id = "f" * 32
    response = await transcription_client.post(f"/api/v1/jobs/{missing_id}/transcribe")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_invalid_video_id_returns_404(transcription_client: AsyncClient) -> None:
    response = await transcription_client.post("/api/v1/jobs/not-a-valid-id/transcribe")
    assert response.status_code == 404
