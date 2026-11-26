"""Unit tests for centralised configuration."""

from __future__ import annotations

import pytest


def test_default_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings should load defaults when no env overrides are present."""
    from app.core.config import get_settings
    get_settings.cache_clear()

    settings = get_settings()
    # Env is patched to "testing" by conftest.
    assert settings.app_env == "testing"
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8000
    assert settings.has_api_key is False


def test_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment variables should override default settings."""
    monkeypatch.setenv("API_PORT", "9000")
    monkeypatch.setenv("CORS_ALLOWED_ORIGIN", "http://localhost:3000")

    from app.core.config import get_settings
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.api_port == 9000
    assert settings.cors_allowed_origin == "http://localhost:3000"


def test_has_api_key_true(monkeypatch: pytest.MonkeyPatch) -> None:
    """has_api_key should be True when the key is non-empty."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

    from app.core.config import get_settings
    get_settings.cache_clear()

    assert get_settings().has_api_key is True
