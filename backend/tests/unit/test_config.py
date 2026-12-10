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
    assert settings.video_compression_enabled is False


def test_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment variables should override default settings."""
    monkeypatch.setenv("API_PORT", "9000")
    monkeypatch.setenv("CORS_ALLOWED_ORIGIN", "http://localhost:3000")

    from app.core.config import get_settings
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.api_port == 9000
    assert settings.cors_allowed_origin == "http://localhost:3000"


def test_compression_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Compression settings should come from environment variables."""
    monkeypatch.setenv("VIDEO_COMPRESSION_ENABLED", "false")
    monkeypatch.setenv("VIDEO_COMPRESSION_CRF", "23")
    monkeypatch.setenv("VIDEO_COMPRESSION_FALLBACK_CRF", "30")
    monkeypatch.setenv("VIDEO_COMPRESSION_PRESET", "medium")
    monkeypatch.setenv("VIDEO_COMPRESSION_AUDIO_BITRATE", "96k")
    monkeypatch.setenv("VIDEO_COMPRESSION_KEEP_ORIGINAL_IF_LARGER", "false")

    from app.core.config import get_settings
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.video_compression_enabled is False
    assert settings.video_compression_crf == 23
    assert settings.video_compression_fallback_crf == 30
    assert settings.video_compression_preset == "medium"
    assert settings.video_compression_audio_bitrate == "96k"
    assert settings.video_compression_keep_original_if_larger is False


def test_ocr_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """OCR settings should come from environment variables."""
    monkeypatch.setenv("OCR_ENGINE", "tesseract")
    monkeypatch.setenv("OCR_LANGUAGE", "eng")
    monkeypatch.setenv("OCR_CONFIDENCE_THRESHOLD", "35")
    monkeypatch.setenv("TESSERACT_EXECUTABLE", "C:/OCR/tesseract.exe")

    from app.core.config import get_settings
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.ocr_engine == "tesseract"
    assert settings.ocr_language == "eng"
    assert settings.ocr_confidence_threshold == 35
    assert settings.tesseract_executable == "C:/OCR/tesseract.exe"


def test_openai_settings_override_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenAI settings should come from environment variables."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    monkeypatch.setenv("OPENAI_TIMEOUT", "45")
    monkeypatch.setenv("OPENAI_MAX_RETRIES", "3")
    monkeypatch.setenv("OPENAI_IMAGE_BATCH_SIZE", "6")
    monkeypatch.setenv("OPENAI_IMAGE_DETAIL", "low")
    monkeypatch.setenv("OPENAI_LECTURE_INPUT_TOKEN_BUDGET", "48000")
    monkeypatch.setenv("OPENAI_SYNTHESIS_INPUT_TOKEN_BUDGET", "18000")

    from app.core.config import get_settings
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.openai_api_key == "sk-test"
    assert settings.openai_model == "gpt-4.1-mini"
    assert settings.openai_timeout == 45
    assert settings.openai_max_retries == 3
    assert settings.openai_image_batch_size == 6
    assert settings.openai_image_detail == "low"
    assert settings.openai_lecture_input_token_budget == 48000
    assert settings.openai_synthesis_input_token_budget == 18000


def test_has_api_key_true(monkeypatch: pytest.MonkeyPatch) -> None:
    """has_api_key should be True when the key is non-empty."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

    from app.core.config import get_settings
    get_settings.cache_clear()

    assert get_settings().has_api_key is True
