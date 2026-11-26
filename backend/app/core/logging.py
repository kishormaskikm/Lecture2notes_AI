"""Structured logging configuration.

Sets up Python's standard ``logging`` with a structured JSON formatter for
production and a human-readable format for development.  Call
``setup_logging()`` once at application startup.
"""

from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.core.config import Settings


class _JSONFormatter(logging.Formatter):
    """Emit one JSON object per log record (no external dependencies)."""

    def format(self, record: logging.LogRecord) -> str:
        import json

        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[1] is not None:
            payload["exception"] = self.formatException(record.exc_info)
        # Attach extra structured fields when present.
        for key in ("job_id", "stage_id", "segment_id", "request_id"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        return json.dumps(payload, default=str)


class _TextFormatter(logging.Formatter):
    """Readable coloured-ish format for local development."""

    _FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"

    def __init__(self) -> None:
        super().__init__(fmt=self._FORMAT, datefmt="%Y-%m-%d %H:%M:%S")


def setup_logging(settings: Settings) -> None:
    """Configure the root logger based on application settings."""
    root = logging.getLogger()

    # Clear any handlers attached by previous calls (e.g. during tests).
    root.handlers.clear()

    handler = logging.StreamHandler(stream=sys.stdout)
    if settings.log_format == "json":
        handler.setFormatter(_JSONFormatter())
    else:
        handler.setFormatter(_TextFormatter())

    root.addHandler(handler)
    root.setLevel(settings.log_level.upper())

    # Quieten noisy third-party loggers.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a child logger with the given *name*."""
    return logging.getLogger(name)
