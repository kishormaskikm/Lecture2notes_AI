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
from app.schemas.transcription import TranscriptMetadata
from app.schemas.frames import (
    FrameExtractionStatus,
    FrameIndex,
    FrameSelectionStatus,
    SelectedFrameIndex,
    OCRResult,
)
from app.schemas.evidence import EvidenceChunkArtifact
from app.schemas.ai_evidence import AIInputStatus
from app.services.video.metadata import VideoMetadataService
from app.services.video.audio import VideoAudioService
from app.services.video.staging import VideoUploadService
from app.services.video.transcription import TranscriptionService
from app.services.video.frames import FrameExtractionService
from app.services.video.frame_selection import FrameSelectionService
from app.services.video.ocr import OCRService
from app.services.video.evidence import EvidenceAlignmentService
from app.services.video.ai_evidence import AIEvidenceOptimizationService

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


# ── Transcription ──────────────────────────────────────────────────────────

@router.post(
    "/{video_id}/transcribe",
    response_model=TranscriptMetadata,
    status_code=201,
    summary="Transcribe extracted WAV audio locally",
)
async def transcribe_audio(video_id: str) -> TranscriptMetadata:
    """Run faster-whisper on the Phase 4 extracted audio."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await TranscriptionService(get_settings()).transcribe(video_id)


@router.get(
    "/{video_id}/transcription",
    response_model=TranscriptMetadata,
    summary="Retrieve transcription status and metadata",
)
async def get_transcription_status(video_id: str) -> TranscriptMetadata:
    """Load persisted transcription status for a video."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    status = TranscriptionService(get_settings()).load_status(video_id)
    if status is None:
        raise NotFoundError(
            f"Transcription not found for video '{video_id}'. "
            "Start it with POST /api/v1/jobs/{video_id}/transcribe."
        )
    return status


@router.get(
    "/{video_id}/transcript",
    summary="Retrieve timestamped transcript JSON",
)
async def get_transcript_json(video_id: str) -> dict:
    """Load the persisted structured transcript JSON."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    transcript = TranscriptionService(get_settings()).load_transcript(video_id)
    if transcript is None:
        raise NotFoundError(f"Transcript JSON not found for video '{video_id}'.")
    return transcript


# ── Frame extraction ──────────────────────────────────────────────────────

@router.post(
    "/{video_id}/frames/extract",
    response_model=FrameExtractionStatus,
    status_code=201,
    summary="Extract periodic frames from the original video",
)
async def extract_frames(
    video_id: str,
    retry: bool = False,
    interval_seconds: float | None = None,
) -> FrameExtractionStatus:
    """Trigger periodic FFmpeg frame extraction for one uploaded video."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await FrameExtractionService(get_settings()).extract(
        video_id,
        interval_seconds=interval_seconds,
        retry=retry,
    )


@router.get(
    "/{video_id}/frames",
    response_model=FrameExtractionStatus,
    summary="Retrieve frame extraction status",
)
async def get_frame_extraction_status(video_id: str) -> FrameExtractionStatus:
    """Load persisted periodic frame extraction status."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    status = FrameExtractionService(get_settings()).load_status(video_id)
    if status is None:
        raise NotFoundError(
            f"Frame extraction not found for video '{video_id}'. "
            "Start it with POST /api/v1/jobs/{video_id}/frames/extract."
        )
    return status


@router.get(
    "/{video_id}/frames/index",
    response_model=FrameIndex,
    summary="Retrieve extracted frame metadata",
)
async def get_frame_index(video_id: str) -> FrameIndex:
    """Load structured metadata for extracted frames."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    index = FrameExtractionService(get_settings()).load_index(video_id)
    if index is None:
        raise NotFoundError(f"Frame metadata not found for video '{video_id}'.")
    return index


# ── Frame selection ───────────────────────────────────────────────────────

@router.post(
    "/{video_id}/frames/select",
    response_model=FrameSelectionStatus,
    status_code=201,
    summary="Deduplicate and select representative frames",
)
async def select_frames(
    video_id: str,
    retry: bool = False,
    threshold: int | None = None,
    hash_algorithm: str | None = None,
    max_selected: int | None = None,
) -> FrameSelectionStatus:
    """Run visual dHash selection without modifying Phase 6 frame artifacts."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await FrameSelectionService(get_settings()).select(
        video_id,
        threshold=threshold,
        hash_algorithm=hash_algorithm,
        retry=retry,
        max_selected=max_selected,
    )


@router.get(
    "/{video_id}/frames/selection",
    response_model=FrameSelectionStatus,
    summary="Retrieve frame selection status",
)
async def get_frame_selection_status(video_id: str) -> FrameSelectionStatus:
    """Load persisted Phase 7 frame selection status."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    status = FrameSelectionService(get_settings()).load_status(video_id)
    if status is None:
        raise NotFoundError(
            f"Frame selection not found for video '{video_id}'. "
            "Start it with POST /api/v1/jobs/{video_id}/frames/select."
        )
    return status


@router.get(
    "/{video_id}/frames/selected",
    response_model=SelectedFrameIndex,
    summary="Retrieve selected frame metadata",
)
async def get_selected_frames(video_id: str) -> SelectedFrameIndex:
    """Load the separate selected-frame metadata artifact."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    index = FrameSelectionService(get_settings()).load_index(video_id)
    if index is None:
        raise NotFoundError(f"Selected frame metadata not found for video '{video_id}'.")
    return index


# ── OCR processing ────────────────────────────────────────────────────────

@router.post(
    "/{video_id}/ocr",
    response_model=OCRResult,
    status_code=201,
    summary="Run local OCR on selected frames",
)
async def process_ocr(video_id: str, retry: bool = False) -> OCRResult:
    """Process Phase 7 representative frames with the configured OCR engine."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await OCRService(get_settings()).process(video_id, retry=retry)


@router.get(
    "/{video_id}/ocr",
    response_model=OCRResult,
    summary="Retrieve OCR status and consolidated results",
)
async def get_ocr_result(video_id: str) -> OCRResult:
    """Load persisted OCR status and frame text results."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    result = OCRService(get_settings()).load_result(video_id)
    if result is None:
        raise NotFoundError(
            f"OCR results not found for video '{video_id}'. "
            "Start it with POST /api/v1/jobs/{video_id}/ocr."
        )
    return result


# ── Evidence alignment and chunking ────────────────────────────────────────

@router.post(
    "/{video_id}/evidence/chunks",
    response_model=EvidenceChunkArtifact,
    status_code=201,
    summary="Align transcript, frame and OCR evidence into chunks",
)
async def align_evidence(
    video_id: str,
    retry: bool = False,
    chunk_duration_seconds: float | None = None,
    chunk_overlap_seconds: float | None = None,
) -> EvidenceChunkArtifact:
    """Generate timestamp-aware evidence chunks for a video."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await EvidenceAlignmentService(get_settings()).align(
        video_id,
        chunk_duration_seconds=chunk_duration_seconds,
        chunk_overlap_seconds=chunk_overlap_seconds,
        retry=retry,
    )


@router.get(
    "/{video_id}/evidence/chunks",
    response_model=EvidenceChunkArtifact,
    summary="Retrieve evidence chunk artifact",
)
async def get_evidence_chunks(video_id: str) -> EvidenceChunkArtifact:
    """Load the persisted evidence chunk artifact."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    artifact = EvidenceAlignmentService(get_settings()).load_artifact(video_id)
    if artifact is None:
        raise NotFoundError(
            f"Evidence chunks not found for video '{video_id}'. "
            "Start them with POST /api/v1/jobs/{video_id}/evidence/chunks."
        )
    return artifact


# ── Phase 9.1 AI evidence optimization ────────────────────────────────────

@router.post(
    "/{video_id}/ai-evidence",
    response_model=AIInputStatus,
    status_code=201,
    summary="Generate deterministic LLM-ready evidence packages",
)
async def optimize_ai_evidence(
    video_id: str,
    retry: bool = False,
) -> AIInputStatus:
    """Prepare Phase 9 evidence for future Phase 10 LLM processing."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    return await AIEvidenceOptimizationService(get_settings()).optimize(
        video_id,
        retry=retry,
    )


@router.get(
    "/{video_id}/ai-evidence",
    response_model=AIInputStatus,
    summary="Retrieve AI evidence optimization status",
)
async def get_ai_evidence_status(video_id: str) -> AIInputStatus:
    """Load the deterministic AI evidence optimization status."""
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")

    status = AIEvidenceOptimizationService(get_settings()).load_status(video_id)
    if status is None:
        raise NotFoundError(
            f"AI evidence artifacts not found for video '{video_id}'. "
            "Start them with POST /api/v1/jobs/{video_id}/ai-evidence."
        )
    return status


# Future: GET /{job_id}, GET /{job_id}/events, POST /{job_id}/actions
