"""Unit tests for the health-check endpoint."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_returns_200(client: AsyncClient) -> None:
    """GET /api/v1/health should return 200 with the expected structure."""
    resp = await client.get("/api/v1/health")
    assert resp.status_code == 200

    body = resp.json()
    assert body["status"] == "ok"
    assert body["app_name"] == "Lecture2Notes AI"
    assert body["version"] == "0.1.0"
    assert body["environment"] == "testing"
    assert body["api_key_configured"] is False
    assert "timestamp" in body


@pytest.mark.asyncio
async def test_health_with_api_key(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """api_key_configured should reflect the env variable."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-key")

    from app.core.config import get_settings
    get_settings.cache_clear()

    # Rebuild the app with the new settings.
    from app.main import create_app
    from httpx import ASGITransport

    app = create_app()
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        resp = await ac.get("/api/v1/health")

    assert resp.status_code == 200
    assert resp.json()["api_key_configured"] is True


@pytest.mark.asyncio
async def test_unversioned_health_returns_200(client: AsyncClient) -> None:
    """GET /api/health should also return 200 with the health payload."""
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_cors_allows_configured_origin(client: AsyncClient) -> None:
    """CORS preflight/response should allow the configured frontend origin."""
    resp = await client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
