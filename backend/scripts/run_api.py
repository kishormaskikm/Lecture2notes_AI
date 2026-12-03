"""Development API runner.

Usage:
    python -m scripts.run_api

Starts Uvicorn without auto-reload so in-process background jobs are not
cancelled when watched source files change.
"""

from __future__ import annotations

import logging
import signal
from types import FrameType

import uvicorn

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _phase11_synthesis_is_active() -> bool:
    from app.api.v1.routes.phase11 import _synthesis_tasks

    return any(not task.done() for task in _synthesis_tasks.values())


class _SynthesisAwareServer(uvicorn.Server):
    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        if (
            sig == signal.SIGINT
            and _phase11_synthesis_is_active()
        ):
            logger.warning(
                "Ignoring Ctrl+C while Phase 11 synthesis is active; "
                "the server can be stopped after the job finishes."
            )
            return
        super().handle_exit(sig, frame)


def main() -> None:
    settings = get_settings()
    config = uvicorn.Config(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
        log_level=settings.log_level.lower(),
    )
    _SynthesisAwareServer(config).run()


if __name__ == "__main__":
    main()
