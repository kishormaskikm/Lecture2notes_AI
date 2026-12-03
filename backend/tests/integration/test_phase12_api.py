"""API tests for Phase 12 generation and Markdown retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.routes import phase12 as phase12_routes
from app.core.config import get_settings
from app.main import create_app
from app.services.phase12_handoff import Phase12HandoffService
from tests.phase12_support import VIDEO_ID, persist_synthesis


@pytest.fixture
async def phase12_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    get_settings.cache_clear()
    persist_synthesis(upload_directory)
    service = Phase12HandoffService(get_settings())
    monkeypatch.setattr(phase12_routes, "_service", lambda: service)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, service, tmp_path
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_preflight_generate_status_files_and_regenerate(
    phase12_client: tuple[AsyncClient, Phase12HandoffService, Path],
) -> None:
    client, service, tmp_path = phase12_client
    base = f"/api/v1/jobs/{VIDEO_ID}/claude-handoff"

    preflight = await client.get(f"{base}/preflight")
    assert preflight.status_code == 200
    assert preflight.json()["ready"] is True
    assert preflight.json()["existing_handoff_available"] is False

    generated = await client.post(f"{base}/generate")
    assert generated.status_code == 200
    assert generated.json()["status"] == "completed"
    assert generated.json()["size_summary"]["combined_approximate_token_count"] > 0

    status = await client.get(f"{base}/status")
    assert status.status_code == 200
    assert status.json()["last_successful_generation"] == 1

    context = await client.get(f"{base}/context")
    prompt = await client.get(f"{base}/prompt")
    assert context.status_code == prompt.status_code == 200
    assert context.headers["content-type"].startswith("text/markdown")
    assert "Lecture Overview" in context.text
    assert "Redis cache" in prompt.text
    assert str(tmp_path) not in context.text + prompt.text

    regenerated = await client.post(f"{base}/regenerate")
    assert regenerated.status_code == 200
    assert regenerated.json()["generation"] == 2
    assert service.preflight(VIDEO_ID).existing_handoff_available is True


@pytest.mark.asyncio
async def test_invalid_video_and_missing_synthesis_errors(
    phase12_client: tuple[AsyncClient, Phase12HandoffService, Path],
) -> None:
    client, _, _ = phase12_client
    base = f"/api/v1/jobs/{VIDEO_ID}/claude-handoff"

    invalid = await client.get("/api/v1/jobs/not-valid/claude-handoff/preflight")
    assert invalid.status_code == 404

    missing = await client.post(
        f"/api/v1/jobs/{'b' * 32}/claude-handoff/generate"
    )
    assert missing.status_code == 404
    assert "Complete Phase 11" in missing.json()["error"]["message"]

    missing_file = await client.get(f"{base}/context")
    assert missing_file.status_code == 404
