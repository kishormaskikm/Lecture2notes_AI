"""FastAPI application entry point.

Creates and configures the ``FastAPI`` application instance with:
- Centralised configuration from environment / .env.
- Structured logging.
- CORS middleware restricted to the local frontend origin.
- Versioned API routing.
- Centralised exception handlers.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.api.v1.router import api_v1_router
from app.api.v1.routes.health import health_check
from app.schemas.health import HealthResponse

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application startup / shutdown lifecycle hook."""
    settings = get_settings()
    setup_logging(settings)
    logger.info(
        "Starting %s (env=%s, host=%s, port=%s)",
        settings.app_name,
        settings.app_env,
        settings.api_host,
        settings.api_port,
    )
    yield
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Factory function that assembles the FastAPI application."""
    settings = get_settings()

    # Eagerly configure logging so that factory-time log calls are captured.
    setup_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "Local-first backend for converting lecture videos into "
            "timestamped study notes, transcripts, and diagrams."
        ),
        docs_url="/docs" if settings.is_development else None,
        redoc_url="/redoc" if settings.is_development else None,
        lifespan=lifespan,
    )

    # ── CORS ─────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.cors_allowed_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Routes ───────────────────────────────────────────────────────────
    app.include_router(api_v1_router)
    app.add_api_route(
        "/api/health",
        health_check,
        methods=["GET"],
        response_model=HealthResponse,
        tags=["health"],
        summary="Health check (unversioned alias)",
    )

    # ── Exception handlers ───────────────────────────────────────────────
    register_exception_handlers(app)

    return app


# Default application instance used by ``uvicorn app.main:app``.
app = create_app()
