"""API tests for Phase 9.1 AI evidence optimization."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "b" * 32


@pytest.fixture
async def ai_evidence_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    directory = tmp_path / "uploads" / VIDEO_ID
    (directory / "frames").mkdir(parents=True)
    (directory / "evidence_chunks.json").write_text(json.dumps({
        "video_id": VIDEO_ID,
        "chunks": [{
            "chunk_id": "CHUNK-000001",
            "start_seconds": 0.0,
            "end_seconds": 300.0,
            "transcript_segments": [{
                "segment_id": "T-000001", "start_seconds": 0.0,
                "end_seconds": 5.0, "text": "Hello Redis"
            }],
            "frames": [{
                "frame_id": "F-000001", "frame_index": 1,
                "timestamp_seconds": 30.0, "timestamp_formatted": "00:00:30",
                "file_path": "frames/frame_000001.jpg"
            }],
            "ocr_evidence": [{
                "frame_id": "F-000001", "timestamp_seconds": 30.0,
                "timestamp_formatted": "00:00:30", "detected_text": "Redis", "text_regions": []
            }],
        }],
    }), encoding="utf-8")

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_generate_and_retrieve_ai_evidence_status(ai_evidence_client: AsyncClient) -> None:
    response = await ai_evidence_client.post(f"/api/v1/jobs/{VIDEO_ID}/ai-evidence")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] in {"completed", "partial"}
    assert body["total_chunks"] == 1
    assert len(body["artifact_paths"]) == 3

    retrieval = await ai_evidence_client.get(f"/api/v1/jobs/{VIDEO_ID}/ai-evidence")
    assert retrieval.status_code == 200


@pytest.mark.asyncio
async def test_ai_evidence_invalid_video_id_returns_404(ai_evidence_client: AsyncClient) -> None:
    response = await ai_evidence_client.post("/api/v1/jobs/not-valid/ai-evidence")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_ai_evidence_missing_video_returns_404(ai_evidence_client: AsyncClient) -> None:
    response = await ai_evidence_client.post(f"/api/v1/jobs/{'c' * 32}/ai-evidence")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_ai_evidence_status_before_generation_returns_404(ai_evidence_client: AsyncClient) -> None:
    response = await ai_evidence_client.get(f"/api/v1/jobs/{'d' * 32}/ai-evidence")
    assert response.status_code == 404
