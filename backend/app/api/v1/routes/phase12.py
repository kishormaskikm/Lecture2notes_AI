"""Backend API for generating and retrieving the Phase 12 Claude handoff."""

from __future__ import annotations

import re

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.core.config import get_settings
from app.domain.exceptions import NotFoundError
from app.schemas.phase12_handoff import (
    Phase12HandoffStatus,
    Phase12PreflightResponse,
)
from app.services.phase12_handoff import Phase12HandoffService

router = APIRouter(prefix="/jobs", tags=["phase12-claude-handoff"])
_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")


def _service() -> Phase12HandoffService:
    return Phase12HandoffService(get_settings())


def _validate_video_id(video_id: str) -> None:
    if not _VIDEO_ID_RE.fullmatch(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")


@router.get(
    "/{video_id}/claude-handoff/preflight",
    response_model=Phase12PreflightResponse,
    summary="Check Phase 12 handoff readiness",
)
def handoff_preflight(video_id: str) -> Phase12PreflightResponse:
    _validate_video_id(video_id)
    return _service().preflight(video_id)


@router.post(
    "/{video_id}/claude-handoff/generate",
    response_model=Phase12HandoffStatus,
    summary="Generate the two-file Claude handoff",
)
def generate_handoff(video_id: str) -> Phase12HandoffStatus:
    _validate_video_id(video_id)
    return _service().generate(video_id)


@router.get(
    "/{video_id}/claude-handoff/status",
    response_model=Phase12HandoffStatus,
    summary="Retrieve Phase 12 handoff status and file metadata",
)
def get_handoff_status(video_id: str) -> Phase12HandoffStatus:
    _validate_video_id(video_id)
    return _service().load_status(video_id)


@router.get(
    "/{video_id}/claude-handoff/context",
    response_class=PlainTextResponse,
    summary="Retrieve lecture_context.md",
)
def get_handoff_context(video_id: str) -> PlainTextResponse:
    _validate_video_id(video_id)
    return PlainTextResponse(
        _service().load_file(video_id, "lecture_context.md"),
        media_type="text/markdown",
    )


@router.get(
    "/{video_id}/claude-handoff/prompt",
    response_class=PlainTextResponse,
    summary="Retrieve claude_prompt.md",
)
def get_handoff_prompt(video_id: str) -> PlainTextResponse:
    _validate_video_id(video_id)
    return PlainTextResponse(
        _service().load_file(video_id, "claude_prompt.md"),
        media_type="text/markdown",
    )


@router.post(
    "/{video_id}/claude-handoff/regenerate",
    response_model=Phase12HandoffStatus,
    summary="Regenerate handoff files from existing Phase 11 synthesis",
)
def regenerate_handoff(video_id: str) -> Phase12HandoffStatus:
    _validate_video_id(video_id)
    return _service().generate(video_id)
