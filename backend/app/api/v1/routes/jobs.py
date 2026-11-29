"""Job lifecycle API routes.

Placeholder – endpoints for job creation, status, events, and actions
will be implemented in later phases.
"""

from __future__ import annotations

from fastapi import APIRouter, File, UploadFile

from app.core.config import get_settings
from app.schemas.job import VideoUploadResponse
from app.services.video.staging import VideoUploadService

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post(
	"",
	response_model=VideoUploadResponse,
	status_code=201,
	summary="Upload one video for local processing",
)
async def upload_video(file: UploadFile = File(...)) -> VideoUploadResponse:
	"""Validate and stage a single uploaded video on local storage."""
	result = await VideoUploadService(get_settings()).upload(file)
	return VideoUploadResponse(**result)


# Future: GET /{job_id}, GET /{job_id}/events, POST /{job_id}/actions
