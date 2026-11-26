"""Shared backend test fixtures."""

from __future__ import annotations

import os
from typing import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest.fixture(autouse=True)
def _set_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force a testing environment for every test."""
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    # Ensure no real API key leaks into tests.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    # Clear the cached settings so each test picks up monkeypatched env.
    from app.core.config import get_settings
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """Provide an async HTTP client wired to the test application."""
    # Import *after* env is patched so settings reflect test values.
    from app.main import create_app

    app = create_app()
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
