"""Health and worker availability routes."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter

from app.core.config import get_settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    description="Confirm the local API is running and report basic configuration state.",
)
async def health_check() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version="0.1.0",
        environment=settings.app_env,
        api_key_configured=settings.has_api_key,
        timestamp=datetime.now(timezone.utc),
    )
