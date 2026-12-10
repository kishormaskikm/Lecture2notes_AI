"""API tests for direct Phase 10 Claude handoff generation."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.routes import phase10_handoff as handoff_routes
from app.core.config import get_settings
from app.main import create_app
from app.services.phase10_handoff import Phase10HandoffService
from tests.phase10_handoff_support import (
    FakeOpenAIService,
    VIDEO_ID,
    build_phase91_artifacts,
)


@pytest.fixture
async def handoff_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[AsyncClient, Phase10HandoffService, FakeOpenAIService, Path]]:
    upload_directory = tmp_path / "uploads"
    build_phase91_artifacts(upload_directory)
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    get_settings.cache_clear()
    fake_openai = FakeOpenAIService()
    service = Phase10HandoffService(
        get_settings(),
        openai_service=fake_openai,
    )
    monkeypatch.setattr(handoff_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, service, fake_openai, tmp_path
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_preflight_generate_retrieve_and_regenerate(
    handoff_client: tuple[AsyncClient, Phase10HandoffService, FakeOpenAIService, Path],
) -> None:
    client, service, fake_openai, tmp_path = handoff_client
    base = f"/api/v1/jobs/{VIDEO_ID}/claude-handoff"

    preflight = await client.get(f"{base}/preflight")
    assert preflight.status_code == 200
    assert preflight.json()["ready"] is True
    assert preflight.json()["planned_strategy"] == "single_request"
    assert preflight.json()["api_key_configured"] is True

    generated = await client.post(f"{base}/generate")
    assert generated.status_code == 200
    assert generated.json()["status"] == "completed"
    assert generated.json()["api_requests"] == 1
    assert generated.json()["image_count"] == 0
    assert generated.json()["visual_metrics"]["images_attached_to_claude"] == 0
    assert generated.json()["optimization"]["text_only_handoff"] is True
    assert len(fake_openai.calls) == 1

    status = await client.get(f"{base}/status")
    assert status.status_code == 200
    assert status.json()["last_successful_generation"] == 1
    assert status.json()["usage"]["input_tokens"] == 1000

    context = await client.get(f"{base}/context")
    prompt = await client.get(f"{base}/prompt")
    assert context.status_code == prompt.status_code == 200
    assert context.headers["content-type"].startswith("text/markdown")
    assert "Lecture Overview" in context.text
    assert "Topics Mentioned" in context.text
    assert "images/" not in context.text
    assert "Excalidraw" in prompt.text
    assert str(tmp_path) not in context.text + prompt.text

    regenerated = await client.post(f"{base}/regenerate")
    assert regenerated.status_code == 200
    assert regenerated.json()["generation"] == 2
    assert len(fake_openai.calls) == 2
    assert service.load_status(VIDEO_ID).artifact_available is True


@pytest.mark.asyncio
async def test_invalid_video_and_missing_phase91_artifacts(
    handoff_client: tuple[AsyncClient, Phase10HandoffService, FakeOpenAIService, Path],
) -> None:
    client, _, _, _ = handoff_client
    invalid = await client.get("/api/v1/jobs/not-valid/claude-handoff/preflight")
    assert invalid.status_code == 404

    missing_video = f"{'b' * 32}"
    missing = await client.get(
        f"/api/v1/jobs/{missing_video}/claude-handoff/preflight"
    )
    assert missing.status_code == 422
    assert "not found" in missing.json()["error"]["message"].lower()

    missing_status = await client.get(
        f"/api/v1/jobs/{missing_video}/claude-handoff/status"
    )
    assert missing_status.status_code == 404


@pytest.mark.asyncio
async def test_openai_response_validation_returns_sanitized_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    build_phase91_artifacts(upload_directory)
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    get_settings.cache_clear()
    fake_openai = FakeOpenAIService(response_text="not json")
    service = Phase10HandoffService(
        get_settings(),
        openai_service=fake_openai,
    )
    monkeypatch.setattr(handoff_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    try:
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            response = await client.post(
                f"/api/v1/jobs/{VIDEO_ID}/claude-handoff/generate"
            )
            assert response.status_code == 422
            assert "invalid lecture analysis response" in response.json()["error"]["message"]
            assert str(tmp_path) not in response.text
            status = await client.get(
                f"/api/v1/jobs/{VIDEO_ID}/claude-handoff/status"
            )
            assert status.status_code == 200
            assert status.json()["status"] == "failed"
            assert status.json()["artifact_available"] is False
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_preflight_and_generate_report_request_budget_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_directory = tmp_path / "uploads"
    build_phase91_artifacts(upload_directory)
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("OPENAI_LECTURE_INPUT_TOKEN_BUDGET", "1")
    get_settings.cache_clear()
    fake_openai = FakeOpenAIService()
    service = Phase10HandoffService(
        get_settings(),
        openai_service=fake_openai,
    )
    monkeypatch.setattr(handoff_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    try:
        async with AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            base = f"/api/v1/jobs/{VIDEO_ID}/claude-handoff"
            preflight = await client.get(f"{base}/preflight")
            assert preflight.status_code == 200
            assert preflight.json()["ready"] is False
            assert "exceeds" in preflight.json()["blockers"][0]

            generated = await client.post(f"{base}/generate")
            assert generated.status_code == 422
            assert "exceeds" in generated.json()["error"]["message"]
            assert fake_openai.calls == []
    finally:
        get_settings.cache_clear()
