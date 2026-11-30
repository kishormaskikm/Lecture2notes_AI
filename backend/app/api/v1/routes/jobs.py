"""Job lifecycle API routes."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import APIRouter, File, UploadFile

from app.core.config import get_settings
from app.domain.exceptions import NotFoundError
from app.schemas.job import VideoUploadResponse
from app.schemas.video_metadata import VideoMetadata
from app.schemas.audio import AudioExtractionMetadata
from app.services.video.metadata import VideoMetadataService
from app.services.video.audio import VideoAudioService
from app.services.video.staging import VideoUploadService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])

_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")


# ── Upload ───────────────────────────────────────────────────────────────────

@router.post(
	"",
	response_model=VideoUploadResponse,
	status_code=201,
	summary="Upload one video for local processing",
)
async def upload_video(file: UploadFile = File(...)) -> VideoUploadResponse:
	"""Validate and stage a single uploaded video, then extract metadata."""
	settings = get_settings()
	result = await VideoUploadService(settings).upload(file)

	# Phase 3 — best-effort metadata extraction from the staged original.
	response_data: dict = dict(result)
	try:
		ext = Path(str(result["filename"])).suffix.lower()
		video_path = (
			Path(settings.upload_directory).expanduser().resolve()
			/ str(result["video_id"])
			/ f"{result['video_id']}{ext}"
		)
		metadata = await VideoMetadataService(settings).extract_and_persist(
			video_path,
			str(result["video_id"]),
			str(result["filename"]),
		)
		response_data["duration_seconds"] = metadata.duration_seconds
		response_data["width"] = metadata.width
		response_data["height"] = metadata.height
		response_data["has_audio"] = metadata.has_audio
	except Exception:
		logger.warning(
			"Metadata extraction failed for video %s; upload still accepted",
			result["video_id"],
			exc_info=True,
		)

	return VideoUploadResponse(**response_data)


# ── Metadata retrieval ───────────────────────────────────────────────────────

@router.get(
	"/{video_id}/metadata",
	response_model=VideoMetadata,
	summary="Retrieve extracted video metadata",
	description="Return the structured FFprobe metadata for a previously uploaded video.",
)
async def get_video_metadata(video_id: str) -> VideoMetadata:
	"""Load persisted metadata for a given video."""
	if not _VIDEO_ID_RE.match(video_id):
		raise NotFoundError(f"Video '{video_id}' not found.")

	settings = get_settings()
	metadata = VideoMetadataService(settings).load(video_id)
	if metadata is None:
		raise NotFoundError(
			f"Metadata not found for video '{video_id}'. "
			"The video may not exist or metadata extraction may have failed."
		)
	return metadata


# ── Audio extraction ────────────────────────────────────────────────────────

@router.post(
    "/{video_id}/audio/extract",
    response_model=AudioExtractionMetadata,
    status_code=201,
    summary="Extract mono 16 kHz WAV audio",
)
async def extract_audio(video_id: str) -> AudioExtractionMetadata:
    """Extract audio from a previously uploaded original video."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await VideoAudioService(get_settings()).extract(video_id)


@router.get(
    "/{video_id}/audio",
    response_model=AudioExtractionMetadata,
    summary="Retrieve extracted audio metadata",
)
async def get_audio_extraction(video_id: str) -> AudioExtractionMetadata:
    """Load persisted audio extraction metadata for a video."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    result = VideoAudioService(get_settings()).load(video_id)
    if result is None:
        raise NotFoundError(
            f"Audio extraction not found for video '{video_id}'. "
            "Extract it first with POST /api/v1/jobs/{video_id}/audio/extract."
        )
    return result


# Future: GET /{job_id}, GET /{job_id}/events, POST /{job_id}/actions
