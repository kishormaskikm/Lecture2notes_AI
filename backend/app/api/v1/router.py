"""Registers versioned API routes under ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import health, jobs, settings, artifacts, phase11, phase10_handoff

api_v1_router = APIRouter(prefix="/api/v1")

# Health lives at /api/v1/health (no extra prefix).
api_v1_router.include_router(health.router)

# Domain resource routers – endpoints added in later phases.
api_v1_router.include_router(jobs.router)
api_v1_router.include_router(settings.router)
api_v1_router.include_router(artifacts.router)
api_v1_router.include_router(phase11.router)
api_v1_router.include_router(phase10_handoff.router)
