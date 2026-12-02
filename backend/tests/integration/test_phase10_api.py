"""API tests for Phase 10.7 backend integration."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app
from app.schemas.openai_phase10 import (
    Phase10AnalysisStatus,
    Phase10BatchStatus,
    Phase10ChunkStatus,
)


VIDEO_ID = "f" * 32
CHUNK_ID = "CHUNK-000001"


@pytest.fixture
async def phase10_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    upload_directory = tmp_path / "uploads"
    video_directory = upload_directory / VIDEO_ID
    ai_input_directory = video_directory / "ai_input"
    ai_input_directory.mkdir(parents=True)

    frame = video_directory / "frames" / "frame_000001.jpg"
    frame.parent.mkdir(parents=True)
    frame.write_bytes(b"\xff\xd8\xff\xd9")

    (ai_input_directory / "ai_input_chunks.json").write_text(json.dumps({
        "video_id": VIDEO_ID,
        "chunks": [{
            "video_id": VIDEO_ID,
            "chunk_id": CHUNK_ID,
            "time_range": "00:00:00 - 00:05:00",
            "transcript": [{
                "start": "00:00:00",
                "end": "00:00:05",
                "text": "Hash table lookup",
            }],
            "visual_evidence": [{
                "frame_id": "F-000001",
                "timestamp": "00:00:30",
                "ocr_text": "Redis",
                "image": {
                    "available": True,
                    "relative_path": "frames/frame_000001.jpg",
                },
            }],
        }],
    }), encoding="utf-8")

    (ai_input_directory / "image_manifest.json").write_text(json.dumps({
        "video_id": VIDEO_ID,
        "images": [{
            "frame_id": "F-000001",
            "timestamp": "00:00:30",
            "relative_path": "frames/frame_000001.jpg",
            "available": True,
        }],
    }), encoding="utf-8")

    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    get_settings.cache_clear()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    get_settings.cache_clear()


def write_status(video_directory: Path, status: str = "completed") -> None:
    analysis_directory = video_directory / "openai_analysis"
    analysis_directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    payload = Phase10AnalysisStatus(
        video_id=VIDEO_ID,
        status=status,
        total_chunks=1,
        completed_chunks=1 if status == "completed" else 0,
        failed_chunks=1 if status == "failed" else 0,
        pending_chunks=1 if status == "pending" else 0,
        total_batches=1,
        successful_batches=1 if status == "completed" else 0,
        failed_batches=1 if status == "failed" else 0,
        total_api_requests=1,
        chunks=[Phase10ChunkStatus(
            chunk_id=CHUNK_ID,
            status="completed" if status == "completed" else status,
            total_batches=1,
            successful_batches=1 if status == "completed" else 0,
            failed_batches=1 if status == "failed" else 0,
            batches=[Phase10BatchStatus(
                batch_index=1,
                status="completed" if status == "completed" else "failed",
                frame_ids=["F-000001"],
                error_message=(
                    "OpenAI rejected request configuration (code=invalid_json_schema)."
                    if status == "failed"
                    else None
                ),
            )],
            started_at=now,
            last_attempt_at=now,
        )],
        usage={
            "model": "gpt-4.1",
            "input_tokens": 10,
            "output_tokens": 5,
            "total_tokens": 15,
        },
        started_at=now,
        completed_at=now if status == "completed" else None,
    )
    (analysis_directory / "processing_status.json").write_text(
        payload.model_dump_json(indent=2),
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_preflight_valid_video(phase10_client: AsyncClient) -> None:
    response = await phase10_client.get(f"/api/v1/jobs/{VIDEO_ID}/openai/preflight")
    assert response.status_code == 200
    body = response.json()
    assert body["video_id"] == VIDEO_ID
    assert body["phase9_1_status"] == "available"
    assert body["total_chunks"] == 1
    assert body["planned_request_batches"] == 1
    assert "test-key" not in response.text
    assert body["api_key_configured"] is True


@pytest.mark.asyncio
async def test_preflight_missing_phase9_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(f"/api/v1/jobs/{VIDEO_ID}/openai/preflight")
    assert response.status_code == 422
    assert "not found" in response.json()["error"]["message"].lower()


@pytest.mark.asyncio
async def test_status_chunk_usage_and_analysis_retrieval(
    phase10_client: AsyncClient,
    tmp_path: Path,
) -> None:
    video_directory = tmp_path / "uploads" / VIDEO_ID
    write_status(video_directory)

    analysis_directory = video_directory / "openai_analysis" / "chunk_analyses"
    analysis_directory.mkdir(parents=True)
    (analysis_directory / f"{CHUNK_ID}.json").write_text(json.dumps({
        "schema_version": "10.5",
        "video_id": VIDEO_ID,
        "chunk_id": CHUNK_ID,
        "time_range": "00:00:00 - 00:05:00",
        "topics": ["Hash tables"],
        "concepts": [],
        "lecture_evidence": [],
        "supplementary_explanation": [],
        "technical_explanations": [],
        "examples_and_code": [],
        "visual_analysis": [],
        "relationships": [],
        "tradeoffs_and_best_practices": [],
        "timestamps_and_sources": [],
        "uncertainties": [],
        "revision_questions": [],
    }), encoding="utf-8")

    status_response = await phase10_client.get(f"/api/v1/jobs/{VIDEO_ID}/openai/status")
    assert status_response.status_code == 200
    assert status_response.json()["progress_percentage"] == 100.0

    chunk_status_response = await phase10_client.get(
        f"/api/v1/jobs/{VIDEO_ID}/openai/chunks/{CHUNK_ID}/status"
    )
    assert chunk_status_response.status_code == 200
    assert chunk_status_response.json()["analysis_artifact_available"] is True

    usage_response = await phase10_client.get(f"/api/v1/jobs/{VIDEO_ID}/openai/usage")
    assert usage_response.status_code == 200
    assert usage_response.json()["input_tokens"] == 10
    assert usage_response.json()["total_api_requests"] == 1

    analysis_response = await phase10_client.get(
        f"/api/v1/jobs/{VIDEO_ID}/openai/chunks/{CHUNK_ID}"
    )
    assert analysis_response.status_code == 200
    assert analysis_response.json()["chunk_id"] == CHUNK_ID


@pytest.mark.asyncio
async def test_invalid_ids_and_missing_artifacts(phase10_client: AsyncClient) -> None:
    invalid_video = await phase10_client.get("/api/v1/jobs/not-valid/openai/preflight")
    assert invalid_video.status_code == 404

    invalid_chunk = await phase10_client.get(
        f"/api/v1/jobs/{VIDEO_ID}/openai/chunks/not-valid"
    )
    assert invalid_chunk.status_code == 422

    missing_status = await phase10_client.get(f"/api/v1/jobs/{VIDEO_ID}/openai/status")
    assert missing_status.status_code == 404


@pytest.mark.asyncio
async def test_duplicate_active_job_prevention(
    phase10_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.api.v1.routes.jobs as jobs

    class PendingTask:
        def done(self) -> bool:
            return False

    jobs._analysis_tasks[VIDEO_ID] = PendingTask()
    response = await phase10_client.post(f"/api/v1/jobs/{VIDEO_ID}/openai/start")
    assert response.status_code == 409
    jobs._analysis_tasks.pop(VIDEO_ID, None)


@pytest.mark.asyncio
async def test_start_retry_and_resume_routes(
    phase10_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.api.v1.routes.jobs as jobs

    queued: list[tuple[str, str | None, int | None]] = []
    monkeypatch.setattr(
        jobs,
        "_queue_phase10_run",
        lambda video_id, chunk_id=None, batch_index=None:
        queued.append((video_id, chunk_id, batch_index)),
    )

    start_response = await phase10_client.post(
        f"/api/v1/jobs/{VIDEO_ID}/openai/start"
    )
    assert start_response.status_code == 202
    assert queued[-1] == (VIDEO_ID, None, None)

    video_directory = tmp_path / "uploads" / VIDEO_ID
    write_status(video_directory, "failed")
    status_response = await phase10_client.get(
        f"/api/v1/jobs/{VIDEO_ID}/openai/status"
    )
    assert status_response.status_code == 200
    assert "invalid_json_schema" in status_response.json()["latest_error"]

    retry_response = await phase10_client.post(
        f"/api/v1/jobs/{VIDEO_ID}/openai/chunks/{CHUNK_ID}/retry"
    )
    assert retry_response.status_code == 202
    assert queued[-1] == (VIDEO_ID, CHUNK_ID, None)

    batch_response = await phase10_client.post(
        f"/api/v1/jobs/{VIDEO_ID}/openai/chunks/{CHUNK_ID}/batches/1/retry"
    )
    assert batch_response.status_code == 202
    assert queued[-1] == (VIDEO_ID, CHUNK_ID, 1)

    resume_response = await phase10_client.post(
        f"/api/v1/jobs/{VIDEO_ID}/openai/resume"
    )
    assert resume_response.status_code == 202
    assert queued[-1] == (VIDEO_ID, None, None)
