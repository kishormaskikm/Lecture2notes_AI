"""Unit tests for centralised exception handling."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_404_on_unknown_route(client: AsyncClient) -> None:
    """Requesting an unknown path should return a structured 404."""
    resp = await client.get("/api/v1/nonexistent")
    assert resp.status_code == 404

    body = resp.json()
    assert "error" in body
    assert body["error"]["type"] == "HTTPException"


@pytest.mark.asyncio
async def test_domain_exception_returns_400() -> None:
    """A domain exception raised in a route should produce a clean error."""
    from app.main import create_app
    from app.domain.exceptions import DomainException
    from httpx import ASGITransport, AsyncClient as AC

    app = create_app()

    @app.get("/api/v1/_test_domain_error")
    async def _trigger() -> None:
        raise DomainException("test domain error")

    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    async with AC(transport=transport, base_url="http://testserver") as ac:
        resp = await ac.get("/api/v1/_test_domain_error")

    assert resp.status_code == 400
    body = resp.json()
    assert body["error"]["type"] == "DomainException"
    assert "test domain error" in body["error"]["message"]
