"""Unit tests for structured logging setup."""

from __future__ import annotations

import json
import logging

import pytest


def test_json_formatter_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """JSON log format should produce parseable JSON with expected keys."""
    monkeypatch.setenv("LOG_FORMAT", "json")

    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.core.logging import setup_logging
    settings = get_settings()
    setup_logging(settings)

    test_logger = logging.getLogger("test.json_format")
    # Capture output through the handler.
    root = logging.getLogger()
    assert len(root.handlers) > 0

    handler = root.handlers[0]
    record = test_logger.makeRecord(
        name="test.json_format",
        level=logging.INFO,
        fn="test",
        lno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    output = handler.format(record)
    parsed = json.loads(output)

    assert parsed["level"] == "INFO"
    assert parsed["message"] == "hello world"
    assert "timestamp" in parsed


def test_text_formatter_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Text format should contain the log level and message."""
    monkeypatch.setenv("LOG_FORMAT", "text")

    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.core.logging import setup_logging
    settings = get_settings()
    setup_logging(settings)

    root = logging.getLogger()
    handler = root.handlers[0]
    record = logging.getLogger("test.text").makeRecord(
        name="test.text",
        level=logging.WARNING,
        fn="test",
        lno=1,
        msg="warn msg",
        args=(),
        exc_info=None,
    )
    output = handler.format(record)
    assert "WARNING" in output
    assert "warn msg" in output
