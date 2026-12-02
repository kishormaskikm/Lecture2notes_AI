"""Backend API for Phase 11 lecture-level synthesis."""

from __future__ import annotations

import asyncio
import logging
import re

from fastapi import APIRouter, Body

from app.core.config import get_settings
from app.domain.exceptions import ConflictError, NotFoundError
from app.schemas.phase11 import (
    Phase11PreflightResponse,
    Phase11SynthesisArtifact,
    Phase11SynthesisRequest,
    Phase11SynthesisStatus,
)
from app.services.phase11_synthesis import Phase11SynthesisService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["phase11-synthesis"])
_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_synthesis_tasks: dict[str, asyncio.Task] = {}


def _service() -> Phase11SynthesisService:
    return Phase11SynthesisService(get_settings())


def _validate_video_id(video_id: str) -> None:
    if not _VIDEO_ID_RE.fullmatch(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")


def _queue_synthesis(video_id: str, allow_partial: bool) -> None:
    service = _service()

    async def execute() -> None:
        try:
            await service.run(video_id, allow_partial)
        except Exception:
            logger.exception("Phase 11 task failed for video %s", video_id)

    task = asyncio.create_task(execute())
    _synthesis_tasks[video_id] = task

    def remove_completed(completed: asyncio.Task) -> None:
        if _synthesis_tasks.get(video_id) is completed:
            _synthesis_tasks.pop(video_id, None)

    task.add_done_callback(remove_completed)


@router.post(
    "/{video_id}/synthesis/preflight",
    response_model=Phase11PreflightResponse,
    summary="Check Phase 11 synthesis readiness",
)
async def synthesis_preflight(
    video_id: str,
    request: Phase11SynthesisRequest = Body(default={}),
) -> Phase11PreflightResponse:
    _validate_video_id(video_id)
    return await _service().preflight(video_id, request.allow_partial)


@router.post(
    "/{video_id}/synthesis",
    response_model=Phase11SynthesisStatus,
    status_code=202,
    summary="Start lecture-level synthesis",
)
async def start_synthesis(
    video_id: str,
    request: Phase11SynthesisRequest = Body(default={}),
) -> Phase11SynthesisStatus:
    _validate_video_id(video_id)
    service = _service()
    preflight = await service.preflight(video_id, request.allow_partial)
    status = service.begin(video_id, preflight, request.allow_partial)
    try:
        _queue_synthesis(video_id, request.allow_partial)
    except Exception:
        service.release_begin(status)
        raise
    return status


@router.post(
    "/{video_id}/synthesis/regenerate",
    response_model=Phase11SynthesisStatus,
    status_code=202,
    summary="Regenerate synthesis from existing Phase 10 results",
)
async def regenerate_synthesis(
    video_id: str,
    request: Phase11SynthesisRequest = Body(default={}),
) -> Phase11SynthesisStatus:
    _validate_video_id(video_id)
    service = _service()
    preflight = await service.preflight(video_id, request.allow_partial)
    if not preflight.existing_synthesis_available:
        raise ConflictError("No valid Phase 11 synthesis exists to regenerate.")
    status = service.begin(
        video_id,
        preflight,
        request.allow_partial,
        regenerate=True,
    )
    try:
        _queue_synthesis(video_id, request.allow_partial)
    except Exception:
        service.release_begin(status)
        raise
    return status


@router.get(
    "/{video_id}/synthesis/status",
    response_model=Phase11SynthesisStatus,
    summary="Retrieve persisted Phase 11 synthesis status",
)
async def get_synthesis_status(video_id: str) -> Phase11SynthesisStatus:
    _validate_video_id(video_id)
    status = _service().load_status(video_id)
    if status is None:
        raise NotFoundError("Phase 11 synthesis status is not available.")
    return status


@router.get(
    "/{video_id}/synthesis",
    response_model=Phase11SynthesisArtifact,
    summary="Retrieve the validated lecture synthesis",
)
async def get_synthesis(video_id: str) -> Phase11SynthesisArtifact:
    _validate_video_id(video_id)
    artifact = _service().load_artifact(video_id)
    if artifact is None:
        raise NotFoundError("A completed Phase 11 synthesis artifact is not available.")
    return artifact
