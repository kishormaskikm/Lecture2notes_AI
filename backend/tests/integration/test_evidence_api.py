"""API tests for Phase 9 evidence alignment endpoints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app

VIDEO_ID = "4" * 32


@pytest.fixture
async def evidence_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    directory = tmp_path / "uploads" / VIDEO_ID
    (directory / "frames").mkdir(parents=True)
    (directory / "source_metadata.json").write_text(
        json.dumps({"duration_seconds": 120.0}), encoding="utf-8"
    )
    (directory / "transcript.json").write_text(
        json.dumps({"segments": [{
            "segment_id": "T-000001", "start_seconds": 10.0,
            "end_seconds": 20.0, "text": "Evidence text"
        }]}), encoding="utf-8"
    )
    (directory / "frames" / "selected_frames_metadata.json").write_text(
        json.dumps({"frames": [{
            "frame_id": "F-000001", "frame_index": 1,
            "timestamp_seconds": 15.0, "timestamp_formatted": "00:00:15",
            "file_path": "frames/frame_000001.jpg", "selection_reason": "initial frame"
        }]}), encoding="utf-8"
    )
    (directory / "ocr_results.json").write_text(
        json.dumps({"frames": [{
            "frame_id": "F-000001", "frame_index": 1,
            "timestamp_seconds": 15.0, "timestamp_formatted": "00:00:15",
            "detected_text": "Redis Cache", "text_regions": []
        }]}), encoding="utf-8"
    )

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_trigger_and_retrieve_evidence_chunks(evidence_client: AsyncClient) -> None:
    response = await evidence_client.post(
        f"/api/v1/jobs/{VIDEO_ID}/evidence/chunks",
        params={"chunk_duration_seconds": 300, "chunk_overlap_seconds": 30},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "completed"
    assert body["total_chunks"] == 1
    assert body["chunks"][0]["transcript_segments"][0]["segment_id"] == "T-000001"
    assert body["chunks"][0]["frames"][0]["frame_id"] == "F-000001"
    assert body["chunks"][0]["ocr_evidence"][0]["frame_id"] == "F-000001"

    retrieval = await evidence_client.get(f"/api/v1/jobs/{VIDEO_ID}/evidence/chunks")
    assert retrieval.status_code == 200


@pytest.mark.asyncio
async def test_evidence_invalid_video_id_returns_404(evidence_client: AsyncClient) -> None:
    response = await evidence_client.post("/api/v1/jobs/not-valid/evidence/chunks")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_evidence_missing_video_returns_404(evidence_client: AsyncClient) -> None:
    response = await evidence_client.post(f"/api/v1/jobs/{'5' * 32}/evidence/chunks")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_evidence_status_before_chunking_returns_404(evidence_client: AsyncClient) -> None:
    response = await evidence_client.get(f"/api/v1/jobs/{'6' * 32}/evidence/chunks")
    assert response.status_code == 404
