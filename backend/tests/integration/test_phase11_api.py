"""API tests for Phase 11 synthesis lifecycle and safe retrieval."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings
from app.main import create_app
from app.services.phase11_synthesis import Phase11SynthesisService
from app.api.v1.routes import phase11 as phase11_routes
from tests.phase11_support import FakeOpenAIService, build_video_artifacts

VIDEO_ID = "a" * 32


@pytest.fixture
async def phase11_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-only")
    get_settings.cache_clear()
    build_video_artifacts(upload_directory)
    provider = FakeOpenAIService()
    service = Phase11SynthesisService(get_settings(), provider)
    monkeypatch.setattr(phase11_routes, "_service", lambda: service)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, service, provider, tmp_path
    task = phase11_routes._synthesis_tasks.pop(VIDEO_ID, None)
    if task is not None and not task.done():
        await task
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_preflight_start_status_and_synthesis_retrieval(
    phase11_client: tuple[AsyncClient, Phase11SynthesisService, FakeOpenAIService, Path],
) -> None:
    client, service, provider, tmp_path = phase11_client

    preflight = await client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis/preflight", json={})
    assert preflight.status_code == 200
    assert preflight.json()["ready"] is True
    assert provider.calls == []

    started = await client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis", json={})
    assert started.status_code == 202
    assert started.json()["status"] == "processing"
    assert started.json()["job_id"].startswith(f"phase11:{VIDEO_ID}:")

    status_response = None
    for _ in range(100):
        status_response = await client.get(f"/api/v1/jobs/{VIDEO_ID}/synthesis/status")
        if status_response.json()["status"] in {"completed", "partial", "failed"}:
            break
        await asyncio.sleep(0.01)
    assert status_response is not None
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "completed"
    assert status_response.json()["api_requests"] == 1

    result = await client.get(f"/api/v1/jobs/{VIDEO_ID}/synthesis")
    assert result.status_code == 200
    assert result.json()["schema_version"] == "11.0"
    assert result.json()["usage"]["input_tokens"] == 11
    assert "source_index" in result.json()["content"]
    assert str(tmp_path) not in result.text
    assert "base64" not in result.text.lower()

    restarted_service = Phase11SynthesisService(service._settings)
    persisted_status = restarted_service.load_status(VIDEO_ID)
    assert persisted_status is not None and persisted_status.status == "completed"
    assert provider.calls[0]["text_format"]["strict"] is True


@pytest.mark.asyncio
async def test_duplicate_concurrent_starts_are_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-only")
    get_settings.cache_clear()
    build_video_artifacts(upload_directory)
    service = Phase11SynthesisService(get_settings(), FakeOpenAIService(delay=0.2))
    monkeypatch.setattr(phase11_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        responses = await asyncio.gather(
            client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis", json={}),
            client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis", json={}),
        )
        assert sorted(response.status_code for response in responses) == [202, 409]
        task = phase11_routes._synthesis_tasks[VIDEO_ID]
        await asyncio.wait_for(asyncio.shield(task), timeout=5)
        status = await client.get(f"/api/v1/jobs/{VIDEO_ID}/synthesis/status")
        assert status.status_code == 200
        assert status.json()["status"] == "completed"
        await asyncio.sleep(0)
        phase11_routes._synthesis_tasks.pop(VIDEO_ID, None)
        pending = [
            task for task in asyncio.all_tasks()
            if task is not asyncio.current_task() and not task.done()
        ]
        assert not pending, [repr(task.get_coro()) for task in pending]
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_partial_preflight_and_regeneration_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-only")
    get_settings.cache_clear()
    build_video_artifacts(upload_directory, analysis_status="failed")
    service = Phase11SynthesisService(get_settings(), FakeOpenAIService())
    monkeypatch.setattr(phase11_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        blocked = await client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis/preflight", json={})
        assert blocked.status_code == 200
        assert blocked.json()["ready"] is False

        partial = await client.post(
            f"/api/v1/jobs/{VIDEO_ID}/synthesis/preflight",
            json={"allow_partial": True},
        )
        assert partial.json()["ready"] is True
        started = await client.post(
            f"/api/v1/jobs/{VIDEO_ID}/synthesis",
            json={"allow_partial": True},
        )
        assert started.status_code == 202
        for _ in range(100):
            status = await client.get(f"/api/v1/jobs/{VIDEO_ID}/synthesis/status")
            if status.json()["status"] in {"completed", "partial", "failed"}:
                break
            await asyncio.sleep(0.01)
        assert status.json()["status"] == "partial"
        await asyncio.sleep(0)
        phase11_routes._synthesis_tasks.pop(VIDEO_ID, None)

        regenerated = await client.post(
            f"/api/v1/jobs/{VIDEO_ID}/synthesis/regenerate",
            json={"allow_partial": True},
        )
        assert regenerated.status_code == 202
        assert regenerated.json()["generation"] == 2
        for _ in range(100):
            status = await client.get(f"/api/v1/jobs/{VIDEO_ID}/synthesis/status")
            if status.json()["status"] in {"completed", "partial", "failed"}:
                break
            await asyncio.sleep(0.01)
        assert status.json()["status"] == "partial"
        await asyncio.sleep(0)
        phase11_routes._synthesis_tasks.pop(VIDEO_ID, None)
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_invalid_video_and_missing_synthesis_return_sanitized_404(
    phase11_client: tuple[AsyncClient, Phase11SynthesisService, FakeOpenAIService, Path],
) -> None:
    client, _, _, _ = phase11_client

    invalid = await client.get("/api/v1/jobs/not-valid/synthesis")
    assert invalid.status_code == 404
    missing = await client.get(f"/api/v1/jobs/{'c' * 32}/synthesis")
    assert missing.status_code == 404
    assert "filesystem" not in missing.text.lower()


@pytest.mark.asyncio
async def test_missing_phase91_artifacts_are_reported_by_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    get_settings.cache_clear()
    video_directory = build_video_artifacts(upload_directory)
    (video_directory / "ai_input" / "ai_input_chunks.json").unlink()
    service = Phase11SynthesisService(get_settings())
    monkeypatch.setattr(phase11_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis/preflight", json={})
    assert response.status_code == 200
    assert response.json()["ready"] is False
    assert any("Phase 9.1" in warning for warning in response.json()["warnings"])
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_start_without_openai_key_returns_sanitized_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    build_video_artifacts(upload_directory)
    service = Phase11SynthesisService(get_settings())
    monkeypatch.setattr(phase11_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(f"/api/v1/jobs/{VIDEO_ID}/synthesis", json={})
    assert response.status_code == 401
    assert "OPENAI_API_KEY is not configured" in response.text
    assert str(tmp_path) not in response.text
    get_settings.cache_clear()
