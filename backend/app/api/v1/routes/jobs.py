"""Job lifecycle API routes."""

from __future__ import annotations

import logging
import re
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, UploadFile

from app.core.config import get_settings
from app.domain.exceptions import ConflictError, NotFoundError, ValidationError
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
from app.integrations.openai.client import OpenAIService
from app.schemas.openai_phase10 import Phase10AnalysisStatus
from app.services.openai_chunk_analysis import OpenAIChunkAnalysisService
from app.services.openai_input import Phase10InputValidator
from app.services.image_resolver import Phase10ImageResolver
from app.services.openai_request_builder import OpenAIMultimodalRequestBuilder
from app.schemas.openai_api import (
    Phase10ChunkAnalysisResponse,
    Phase10ChunkStatusResponse,
    Phase10JobStatusResponse,
    Phase10PreflightResponse,
    Phase10UsageResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])

_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_CHUNK_ID_RE = re.compile(r"^CHUNK-[0-9]{6}$")
_analysis_tasks: dict[str, asyncio.Task] = {}


def _create_phase10_service(settings):
    return OpenAIChunkAnalysisService(
        settings,
        OpenAIService(settings),
    )


def _load_phase10_status(settings, video_id: str) -> Phase10AnalysisStatus | None:
    path = (
        Phase10InputValidator(settings).video_directory(video_id)
        / "openai_analysis"
        / "processing_status.json"
    )
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return Phase10AnalysisStatus.model_validate(payload)
    except (json.JSONDecodeError, OSError, ValueError):
        return None


def _load_phase10_chunk(settings, video_id: str, chunk_id: str) -> dict | None:
    path = (
        Phase10InputValidator(settings).video_directory(video_id)
        / "openai_analysis"
        / "chunk_analyses"
        / f"{chunk_id}.json"
    )
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        from app.schemas.openai_phase10 import Phase10ChunkAnalysis
        Phase10ChunkAnalysis.model_validate(payload)
        return payload
    except (json.JSONDecodeError, OSError, ValueError):
        return None


async def _validate_phase10_video(video_id: str):
    if not _VIDEO_ID_RE.match(video_id):
        raise NotFoundError(f"Video '{video_id}' not found.")
    settings = get_settings()
    validator = Phase10InputValidator(settings)
    validated = await validator.validate(video_id)
    resolved = Phase10ImageResolver(settings).resolve(validated)
    prepared = OpenAIMultimodalRequestBuilder(settings).build_all(validated, resolved)
    return settings, validator, validated, resolved, prepared


def _queue_phase10_run(video_id: str, chunk_id: str | None = None, batch_index: int | None = None):
    if video_id in _analysis_tasks and not _analysis_tasks[video_id].done():
        raise ConflictError(f"Phase 10 analysis is already active for video '{video_id}'.")

    async def execute() -> None:
        try:
            settings = get_settings()
            service = _create_phase10_service(settings)
            await service.run(
                video_id,
                retry_failed=True,
                chunk_id=chunk_id,
                batch_index=batch_index,
            )
        except Exception:
            logger.exception("Phase 10 analysis failed for video %s", video_id)

    task = asyncio.create_task(execute())
    _analysis_tasks[video_id] = task

    def remove_completed(completed: asyncio.Task) -> None:
        if _analysis_tasks.get(video_id) is completed:
            _analysis_tasks.pop(video_id, None)

    task.add_done_callback(remove_completed)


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


# ── Phase 10.7 OpenAI analysis API ────────────────────────────────────────────

@router.get(
    "/{video_id}/openai/preflight",
    response_model=Phase10PreflightResponse,
    summary="Prepare and inspect a Phase 10 analysis preflight",
)
async def phase10_preflight(video_id: str) -> Phase10PreflightResponse:
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    service = _create_phase10_service(settings)
    existing = service.load_status(video_id)

    completed = existing.completed_chunks if existing is not None else 0
    pending = existing.pending_chunks if existing is not None else validated.chunk_count
    failed = existing.failed_chunks if existing is not None else 0

    return Phase10PreflightResponse(
        video_id=video_id,
        phase9_1_available=True,
        phase9_1_status="available",
        total_chunks=validated.chunk_count,
        total_available_images=resolved.successfully_resolved,
        planned_request_batches=len(prepared),
        configured_model=settings.openai_model,
        image_batch_size=settings.openai_image_batch_size,
        image_detail=settings.openai_image_detail,
        already_completed_chunks=completed,
        pending_chunks=pending,
        failed_chunks=failed,
        api_key_configured=bool(settings.openai_api_key.strip()),
        existing_job_status=existing.status if existing is not None else None,
    )


@router.post(
    "/{video_id}/openai/start",
    response_model=Phase10JobStatusResponse,
    status_code=202,
    summary="Start resumable Phase 10 chunk analysis",
)
async def start_phase10_analysis(video_id: str) -> Phase10JobStatusResponse:
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    if not settings.openai_api_key.strip():
        raise ConflictError("OPENAI_API_KEY is not configured.")
    service = _create_phase10_service(settings)
    existing = service.load_status(video_id)
    if existing is not None and existing.status == "processing":
        raise ConflictError(f"Phase 10 analysis is already active for video '{video_id}'.")
    _queue_phase10_run(video_id)
    status = existing or Phase10AnalysisStatus(
        video_id=video_id,
        status="pending",
        total_chunks=validated.chunk_count,
        pending_chunks=validated.chunk_count,
        total_batches=len(prepared),
    )
    return _build_job_status(status)


@router.get(
    "/{video_id}/openai/status",
    response_model=Phase10JobStatusResponse,
    summary="Retrieve persisted Phase 10 overall status",
)
async def get_phase10_status(video_id: str) -> Phase10JobStatusResponse:
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 analysis not found for video '{video_id}'.")
    return _build_job_status(status)


@router.get(
    "/{video_id}/openai/chunks",
    response_model=list[Phase10ChunkStatusResponse],
    summary="Retrieve Phase 10 individual chunk statuses",
)
async def get_phase10_chunk_statuses(video_id: str) -> list[Phase10ChunkStatusResponse]:
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 analysis not found for video '{video_id}'.")

    time_ranges = {
        chunk.chunk_id: chunk.time_range
        for chunk in validated.chunks
    }
    service = _create_phase10_service(settings)
    responses: list[Phase10ChunkStatusResponse] = []
    for chunk in status.chunks:
        completed = sum(1 for batch in chunk.batches if batch.status == "completed")
        failed = sum(1 for batch in chunk.batches if batch.status == "failed")
        artifact_available = service.load_chunk_analysis(video_id, chunk.chunk_id) is not None
        latest_error = chunk.error_message
        for batch in reversed(chunk.batches):
            if batch.error_message:
                latest_error = batch.error_message
                break
        responses.append(Phase10ChunkStatusResponse(
            chunk_id=chunk.chunk_id,
            time_range=time_ranges.get(chunk.chunk_id, ""),
            status=chunk.status,
            total_batches=chunk.total_batches,
            completed_batches=completed,
            failed_batches=failed,
            retry_count=chunk.retry_count,
            last_error=latest_error,
            analysis_artifact_available=artifact_available,
        ))
    return responses


@router.get(
    "/{video_id}/openai/chunks/{chunk_id}/status",
    response_model=Phase10ChunkStatusResponse,
    summary="Retrieve status for one Phase 10 chunk",
)
async def get_phase10_chunk_status(video_id: str, chunk_id: str) -> Phase10ChunkStatusResponse:
    if not _CHUNK_ID_RE.match(chunk_id):
        raise ValidationError(f"Invalid chunk ID '{chunk_id}'.")
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 analysis not found for video '{video_id}'.")

    chunk = next((item for item in status.chunks if item.chunk_id == chunk_id), None)
    if chunk is None:
        raise NotFoundError(f"Chunk '{chunk_id}' not found.")

    time_range = next(
        (item.time_range for item in validated.chunks if item.chunk_id == chunk_id),
        "",
    )
    completed = sum(1 for batch in chunk.batches if batch.status == "completed")
    failed = sum(1 for batch in chunk.batches if batch.status == "failed")
    latest_error = chunk.error_message
    for batch in reversed(chunk.batches):
        if batch.error_message:
            latest_error = batch.error_message
            break
    artifact_available = (
        _create_phase10_service(settings).load_chunk_analysis(video_id, chunk_id) is not None
    )
    return Phase10ChunkStatusResponse(
        chunk_id=chunk.chunk_id,
        time_range=time_range,
        status=chunk.status,
        total_batches=chunk.total_batches,
        completed_batches=completed,
        failed_batches=failed,
        retry_count=chunk.retry_count,
        last_error=latest_error,
        analysis_artifact_available=artifact_available,
    )


@router.post(
    "/{video_id}/openai/chunks/{chunk_id}/retry",
    response_model=Phase10JobStatusResponse,
    status_code=202,
    summary="Retry a failed chunk",
)
async def retry_phase10_chunk(video_id: str, chunk_id: str) -> Phase10JobStatusResponse:
    if not _CHUNK_ID_RE.match(chunk_id):
        raise ValidationError(f"Invalid chunk ID '{chunk_id}'.")
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 analysis not found for video '{video_id}'.")
    chunk_status = next(
        (chunk for chunk in status.chunks if chunk.chunk_id == chunk_id),
        None,
    )
    if chunk_status is None:
        raise NotFoundError(f"Chunk '{chunk_id}' not found.")
    if chunk_status.status not in {"failed", "partially_completed"}:
        raise ConflictError(f"Chunk '{chunk_id}' has no eligible failed work.")
    if not settings.openai_api_key.strip():
        raise ConflictError("OPENAI_API_KEY is not configured.")
    _queue_phase10_run(video_id, chunk_id=chunk_id)
    return _build_job_status(status)


@router.post(
    "/{video_id}/openai/chunks/{chunk_id}/batches/{batch_index}/retry",
    response_model=Phase10JobStatusResponse,
    status_code=202,
    summary="Retry one failed chunk batch",
)
async def retry_phase10_batch(
    video_id: str,
    chunk_id: str,
    batch_index: int,
) -> Phase10JobStatusResponse:
    if not _CHUNK_ID_RE.match(chunk_id):
        raise ValidationError(f"Invalid chunk ID '{chunk_id}'.")
    if batch_index < 1:
        raise ValidationError("Batch index must be at least 1.")
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 analysis not found for video '{video_id}'.")
    chunk_status = next((chunk for chunk in status.chunks if chunk.chunk_id == chunk_id), None)
    if chunk_status is None:
        raise NotFoundError(f"Chunk '{chunk_id}' not found.")
    batch_status = next(
        (batch for batch in chunk_status.batches if batch.batch_index == batch_index),
        None,
    )
    if batch_status is None:
        raise NotFoundError(f"Batch {batch_index} not found for chunk '{chunk_id}'.")
    if batch_status.status != "failed":
        raise ConflictError(
            f"Batch {batch_index} for chunk '{chunk_id}' is not eligible for retry."
        )
    if not settings.openai_api_key.strip():
        raise ConflictError("OPENAI_API_KEY is not configured.")
    _queue_phase10_run(video_id, chunk_id=chunk_id, batch_index=batch_index)
    return _build_job_status(status)


@router.post(
    "/{video_id}/openai/resume",
    response_model=Phase10JobStatusResponse,
    status_code=202,
    summary="Resume interrupted Phase 10 analysis",
)
async def resume_phase10_analysis(video_id: str) -> Phase10JobStatusResponse:
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 analysis not found for video '{video_id}'.")
    if status.status not in {"pending", "processing", "partially_completed", "failed"}:
        raise ConflictError(f"Phase 10 analysis for video '{video_id}' is already completed.")
    if not settings.openai_api_key.strip():
        raise ConflictError("OPENAI_API_KEY is not configured.")
    _queue_phase10_run(video_id)
    return _build_job_status(status)


@router.get(
    "/{video_id}/openai/usage",
    response_model=Phase10UsageResponse,
    summary="Retrieve persisted Phase 10 usage metadata",
)
async def get_phase10_usage(video_id: str) -> Phase10UsageResponse:
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    status = _create_phase10_service(settings).load_status(video_id)
    if status is None:
        raise NotFoundError(f"Phase 10 usage not found for video '{video_id}'.")

    usage = status.usage
    processing_duration = None
    if status.started_at is not None:
        end = status.completed_at or datetime.now(timezone.utc)
        processing_duration = max(0.0, (end - status.started_at).total_seconds())

    per_chunk: dict[str, dict] = {}
    for chunk in status.chunks:
        path = (
            Phase10InputValidator(settings).video_directory(video_id)
            / "openai_analysis"
            / "chunk_analyses"
            / f"{chunk.chunk_id}.json"
        )
        if path.is_file():
            try:
                payload = __import__("json").loads(path.read_text(encoding="utf-8"))
                per_chunk[chunk.chunk_id] = payload.get("usage", {})
            except (OSError, ValueError):
                per_chunk[chunk.chunk_id] = {}

    return Phase10UsageResponse(
        video_id=video_id,
        model=usage.get("model"),
        total_api_requests=status.total_api_requests,
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
        total_tokens=usage.get("total_tokens"),
        image_count=resolved.successfully_resolved,
        completed_chunks=status.completed_chunks,
        processing_duration_seconds=processing_duration,
        per_chunk_usage=per_chunk,
    )


@router.get(
    "/{video_id}/openai/chunks/{chunk_id}",
    response_model=Phase10ChunkAnalysisResponse,
    summary="Retrieve a validated persisted chunk analysis",
)
async def get_phase10_chunk_analysis(video_id: str, chunk_id: str):
    if not _CHUNK_ID_RE.match(chunk_id):
        raise ValidationError(f"Invalid chunk ID '{chunk_id}'.")
    settings, validator, validated, resolved, prepared = await _validate_phase10_video(video_id)
    payload = _create_phase10_service(settings).load_chunk_analysis(video_id, chunk_id)
    if payload is None:
        raise NotFoundError(
            f"Completed analysis artifact not found for chunk '{chunk_id}'."
        )
    return Phase10ChunkAnalysisResponse.model_validate(payload)


def _build_job_status(status: Phase10AnalysisStatus) -> Phase10JobStatusResponse:
    total = status.total_batches
    completed = status.successful_batches
    progress = (completed / total * 100.0) if total else 0.0
    if status.status == "completed":
        progress = 100.0

    current: dict[str, Any] | None = None
    processing_chunks = [
        chunk for chunk in status.chunks
        if chunk.status in {"processing", "partially_completed"}
    ]
    if processing_chunks:
        chunk = processing_chunks[0]
        current = {
            "chunk_id": chunk.chunk_id,
            "status": chunk.status,
            "successful_batches": chunk.successful_batches,
            "failed_batches": chunk.failed_batches,
            "total_batches": chunk.total_batches,
        }

    latest_error = None
    latest_warning = None
    for chunk in reversed(status.chunks):
        if chunk.error_message and latest_error is None:
            latest_error = chunk.error_message
        if latest_error is None:
            for batch in reversed(chunk.batches):
                if batch.error_message:
                    latest_error = batch.error_message
                    break
        if chunk.status == "partially_completed":
            latest_warning = chunk.error_message
        if latest_error and latest_warning:
            break

    return Phase10JobStatusResponse(
        job_id=f"phase10:{status.video_id}",
        video_id=status.video_id,
        status=status.status,
        total_chunks=status.total_chunks,
        completed_chunks=status.completed_chunks,
        partially_completed_chunks=status.partially_completed_chunks,
        failed_chunks=status.failed_chunks,
        pending_chunks=status.pending_chunks,
        total_batches=total,
        completed_batches=status.successful_batches,
        failed_batches=status.failed_batches,
        progress_percentage=round(progress, 2),
        current_processing=current,
        started_at=status.started_at,
        last_updated_at=(
            max(
                (chunk.last_attempt_at for chunk in status.chunks if chunk.last_attempt_at),
                default=status.started_at,
            )
        ),
        completed_at=status.completed_at,
        latest_error=latest_error,
        latest_warning=latest_warning,
    )
