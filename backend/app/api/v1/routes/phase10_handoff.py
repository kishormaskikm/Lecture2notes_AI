"""Direct Phase 9.1 multimodal analysis and Claude handoff endpoints."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.core.config import get_settings
from app.schemas.phase10_handoff import (
    Phase10HandoffPreflight,
    Phase10HandoffStatus,
)
from app.services.phase10_handoff import Phase10HandoffService

router = APIRouter(prefix="/jobs", tags=["phase10-claude-handoff"])


def _service() -> Phase10HandoffService:
    return Phase10HandoffService(get_settings())


@router.get(
    "/{video_id}/claude-handoff/preflight",
    response_model=Phase10HandoffPreflight,
    summary="Validate Phase 9.1 evidence and one-request size",
)
async def handoff_preflight(video_id: str) -> Phase10HandoffPreflight:
    return await _service().preflight(video_id)


@router.post(
    "/{video_id}/claude-handoff/generate",
    response_model=Phase10HandoffStatus,
    summary="Analyze the complete lecture and generate the Claude handoff",
)
async def generate_handoff(video_id: str) -> Phase10HandoffStatus:
    return await _service().generate(video_id)


@router.get(
    "/{video_id}/claude-handoff/status",
    response_model=Phase10HandoffStatus,
    summary="Retrieve direct Phase 10 handoff status and usage metadata",
)
def get_handoff_status(video_id: str) -> Phase10HandoffStatus:
    return _service().load_status(video_id)


@router.get(
    "/{video_id}/claude-handoff/context",
    response_class=PlainTextResponse,
    summary="Retrieve lecture_context.md",
)
def get_handoff_context(video_id: str) -> PlainTextResponse:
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
    return PlainTextResponse(
        _service().load_file(video_id, "claude_prompt.md"),
        media_type="text/markdown",
    )


@router.post(
    "/{video_id}/claude-handoff/regenerate",
    response_model=Phase10HandoffStatus,
    summary="Regenerate the direct Phase 10 handoff from Phase 9.1 evidence",
)
async def regenerate_handoff(video_id: str) -> Phase10HandoffStatus:
    return await _service().generate(video_id, regenerate=True)
