"""Deterministic Phase 9.1 preparation of LLM-ready evidence packages."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from app.core.config import Settings
from app.domain.exceptions import AIEvidenceOptimizationError, NotFoundError
from app.schemas.ai_evidence import (
    AIImageManifest,
    AIImageManifestEntry,
    AIImageReference,
    AIInputChunk,
    AIInputStatus,
    AITranscriptSegment,
    AIVisualEvidence,
)

logger = logging.getLogger(__name__)
_SOURCE_FILENAME = "evidence_chunks.json"
_STATUS_FILENAME = "ai_evidence_status.json"
_OUTPUT_DIR = "ai_input"
_CHUNKS_FILENAME = "ai_input_chunks.json"
_PREVIEW_FILENAME = "ai_input_preview.md"
_MANIFEST_FILENAME = "image_manifest.json"


class AIEvidenceOptimizationService:
    """Transform Phase 9 evidence into compact, deterministic, image-referenced input."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    def load_status(self, video_id: str) -> AIInputStatus | None:
        path = self.video_directory(video_id) / _STATUS_FILENAME
        if not path.is_file():
            return None
        try:
            return AIInputStatus.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load AI evidence status video_id=%s", video_id, exc_info=True)
            return None

    def load_chunks(self, video_id: str) -> dict[str, Any] | None:
        path = self.video_directory(video_id) / _OUTPUT_DIR / _CHUNKS_FILENAME
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    async def optimize(
        self,
        video_id: str,
        retry: bool = False,
    ) -> AIInputStatus:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        existing = self.load_status(video_id)
        if existing is not None and existing.status in {"completed", "partial"} and not retry:
            return existing

        started_at = datetime.now(timezone.utc)
        source_path = directory / _SOURCE_FILENAME
        if not source_path.is_file():
            status = AIInputStatus(
                video_id=video_id,
                status="failed",
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error=f"Phase 9 evidence artifact not found: {_SOURCE_FILENAME}.",
            )
            self._persist_status(directory, status)
            raise AIEvidenceOptimizationError(
                f"Phase 9 evidence artifact not found: {_SOURCE_FILENAME}. "
                "Generate evidence chunks before AI evidence optimization."
            )

        status = AIInputStatus(
            video_id=video_id,
            status="processing",
            started_at=started_at,
        )
        self._persist_status(directory, status)

        warnings: list[str] = []

        try:
            try:
                source = json.loads(source_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise AIEvidenceOptimizationError(
                    f"Malformed Phase 9 artifact {_SOURCE_FILENAME}: {exc}"
                ) from exc

            if not isinstance(source, dict):
                raise AIEvidenceOptimizationError("Phase 9 artifact root must be a JSON object.")

            source_video_id = source.get("video_id")
            if source_video_id not in {None, video_id}:
                raise AIEvidenceOptimizationError(
                    f"Phase 9 video_id '{source_video_id}' does not match requested video_id '{video_id}'."
                )

            raw_chunks = source.get("chunks")
            if not isinstance(raw_chunks, list):
                raise AIEvidenceOptimizationError("Phase 9 'chunks' property must be a JSON array.")

            selected_index = self._load_optional_json(directory / "frames" / "selected_frames_metadata.json")
            if selected_index is None:
                warnings.append("Selected frame metadata is missing or unreadable; frames are mapped from Phase 9 chunk data.")

            ocr_artifact = self._load_optional_json(directory / "ocr_results.json")
            if ocr_artifact is None:
                warnings.append("OCR results are missing or unreadable; visual evidence may omit OCR text.")

            ocr_by_frame: dict[str, dict[str, Any]] = {}
            if isinstance(ocr_artifact, dict):
                for frame in ocr_artifact.get("frames", []) if isinstance(ocr_artifact.get("frames", []), list) else []:
                    if not isinstance(frame, dict):
                        continue
                    frame_id = str(frame.get("frame_id", ""))
                    if frame_id:
                        ocr_by_frame.setdefault(frame_id, frame)

            selected_by_frame: dict[str, dict[str, Any]] = {}
            if isinstance(selected_index, dict):
                for frame in selected_index.get("frames", []) if isinstance(selected_index.get("frames", []), list) else []:
                    if not isinstance(frame, dict):
                        continue
                    frame_id = str(frame.get("frame_id", ""))
                    if frame_id:
                        selected_by_frame.setdefault(frame_id, frame)

            ai_chunks: list[AIInputChunk] = []
            manifest_entries: list[AIImageManifestEntry] = []
            manifest_ids: set[str] = set()

            for chunk_position, raw_chunk in enumerate(raw_chunks, start=1):
                if not isinstance(raw_chunk, dict):
                    warnings.append(f"Chunk position {chunk_position} is not a JSON object and was skipped.")
                    continue

                chunk_id = str(raw_chunk.get("chunk_id") or f"CHUNK-{chunk_position:06d}")
                try:
                    start_seconds = float(raw_chunk["start_seconds"])
                    end_seconds = float(raw_chunk["end_seconds"])
                except (KeyError, TypeError, ValueError):
                    warnings.append(f"{chunk_id} has an invalid time range and was skipped.")
                    continue

                if start_seconds < 0 or end_seconds < start_seconds:
                    warnings.append(f"{chunk_id} has an invalid time range and was skipped.")
                    continue

                start_timestamp = self._format_timestamp(start_seconds)
                end_timestamp = self._format_timestamp(end_seconds)

                transcript: list[AITranscriptSegment] = []
                transcript_ids: set[str] = set()
                raw_segments = raw_chunk.get("transcript_segments", [])
                if not isinstance(raw_segments, list):
                    warnings.append(f"{chunk_id} has malformed transcript_segments and none were included.")
                    raw_segments = []

                for segment in raw_segments:
                    if not isinstance(segment, dict):
                        warnings.append(f"{chunk_id} contains a malformed transcript segment.")
                        continue
                    try:
                        segment_start = float(segment["start_seconds"])
                        segment_end = float(segment["end_seconds"])
                        text = str(segment["text"])
                    except (KeyError, TypeError, ValueError):
                        warnings.append(f"{chunk_id} contains a transcript segment with invalid timestamps or text.")
                        continue
                    if segment_end < segment_start:
                        warnings.append(f"{chunk_id} contains a transcript segment with end before start.")
                        continue

                    segment_id = str(segment.get("segment_id", ""))
                    if segment_id and segment_id in transcript_ids:
                        continue
                    if segment_id:
                        transcript_ids.add(segment_id)

                    transcript.append(AITranscriptSegment(
                        start=self._format_timestamp(segment_start),
                        end=self._format_timestamp(segment_end),
                        text=text,
                    ))

                transcript.sort(key=lambda item: (self._parse_timestamp(item.start), self._parse_timestamp(item.end), item.text))

                visual_evidence: list[AIVisualEvidence] = []
                frame_ids: set[str] = set()
                raw_frames = raw_chunk.get("frames", [])
                if not isinstance(raw_frames, list):
                    warnings.append(f"{chunk_id} has malformed frames and no visual evidence was included.")
                    raw_frames = []

                for frame in raw_frames:
                    if not isinstance(frame, dict):
                        warnings.append(f"{chunk_id} contains a malformed frame entry.")
                        continue

                    frame_id = str(frame.get("frame_id", ""))
                    if not frame_id:
                        warnings.append(f"{chunk_id} contains a frame without frame_id.")
                        continue
                    if frame_id in frame_ids:
                        warnings.append(f"Duplicate frame reference {frame_id} was removed from {chunk_id}.")
                        continue
                    frame_ids.add(frame_id)

                    try:
                        timestamp_seconds = float(frame["timestamp_seconds"])
                    except (KeyError, TypeError, ValueError):
                        timestamp_seconds = 0.0
                        warnings.append(f"Frame {frame_id} in {chunk_id} has an invalid timestamp; 00:00:00 was recorded.")

                    timestamp = str(frame.get("timestamp_formatted") or self._format_timestamp(timestamp_seconds))

                    ocr_text = ""
                    raw_ocr_entries = raw_chunk.get("ocr_evidence", [])
                    if isinstance(raw_ocr_entries, list):
                        for ocr_entry in raw_ocr_entries:
                            if isinstance(ocr_entry, dict) and str(ocr_entry.get("frame_id", "")) == frame_id:
                                ocr_text = str(ocr_entry.get("detected_text", "")).strip()
                                if not ocr_text:
                                    regions = ocr_entry.get("text_regions", [])
                                    if isinstance(regions, list):
                                        ocr_text = " ".join(
                                            str(region.get("text", "")).strip()
                                            for region in regions
                                            if isinstance(region, dict) and str(region.get("text", "")).strip()
                                        ).strip()
                                break

                    if not ocr_text and frame_id in ocr_by_frame:
                        fallback_frame = ocr_by_frame[frame_id]
                        ocr_text = str(fallback_frame.get("detected_text", "")).strip()

                    relative_path = str(frame.get("file_path", ""))
                    selected_frame = selected_by_frame.get(frame_id)
                    if selected_frame:
                        relative_path = str(selected_frame.get("file_path") or relative_path)

                    safe_relative, available = self._resolve_safe_image(directory, relative_path)
                    if safe_relative is None:
                        warnings.append(f"Frame {frame_id} in {chunk_id} has an unsafe or invalid image path.")

                    visual_evidence.append(AIVisualEvidence(
                        frame_id=frame_id,
                        timestamp=timestamp,
                        ocr_text=ocr_text,
                        image=AIImageReference(
                            available=available,
                            relative_path=safe_relative,
                        ),
                    ))

                    if frame_id not in manifest_ids and safe_relative:
                        manifest_ids.add(frame_id)
                        manifest_entries.append(AIImageManifestEntry(
                            frame_id=frame_id,
                            timestamp=timestamp,
                            relative_path=safe_relative,
                            available=available,
                        ))

                visual_evidence.sort(key=lambda item: (
                    self._parse_timestamp(item.timestamp),
                    int(item.frame_id.split("-")[-1]) if item.frame_id.split("-")[-1].isdigit() else 0,
                    item.frame_id,
                ))

                ai_chunks.append(AIInputChunk(
                    video_id=video_id,
                    chunk_id=chunk_id,
                    time_range=f"{start_timestamp} - {end_timestamp}",
                    transcript=transcript,
                    visual_evidence=visual_evidence,
                ))

            ai_chunks.sort(key=lambda item: (self._parse_timestamp(item.time_range.split(" - ", 1)[0]), item.chunk_id))

            manifest = AIImageManifest(video_id=video_id, images=manifest_entries)

            output_directory = directory / _OUTPUT_DIR
            output_directory.mkdir(parents=True, exist_ok=True)

            chunks_payload = {
                "video_id": video_id,
                "status": "completed" if not warnings else "partial",
                "warnings": warnings,
                "chunks": [chunk.model_dump() for chunk in ai_chunks],
            }
            chunks_path = output_directory / _CHUNKS_FILENAME
            manifest_path = output_directory / _MANIFEST_FILENAME
            preview_path = output_directory / _PREVIEW_FILENAME

            chunks_path.write_text(json.dumps(chunks_payload, indent=2, ensure_ascii=False), encoding="utf-8")
            manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
            preview_path.write_text(self._build_preview(video_id, ai_chunks), encoding="utf-8")

            artifact_paths = [
                f"{_OUTPUT_DIR}/{_CHUNKS_FILENAME}",
                f"{_OUTPUT_DIR}/{_PREVIEW_FILENAME}",
                f"{_OUTPUT_DIR}/{_MANIFEST_FILENAME}",
            ]

            status = AIInputStatus(
                video_id=video_id,
                status="partial" if warnings else "completed",
                total_chunks=len(ai_chunks),
                artifact_paths=artifact_paths,
                warnings=warnings,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
            )
            self._persist_status(directory, status)

            logger.info(
                "AI evidence optimization completed video_id=%s chunks=%d warnings=%d",
                video_id,
                len(ai_chunks),
                len(warnings),
            )
            return status
        except AIEvidenceOptimizationError as exc:
            status = AIInputStatus(
                video_id=video_id,
                status="failed",
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error=str(exc),
            )
            self._persist_status(directory, status)
            raise
        except Exception as exc:
            status = AIInputStatus(
                video_id=video_id,
                status="failed",
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error=str(exc) or type(exc).__name__,
            )
            self._persist_status(directory, status)
            logger.exception("AI evidence optimization failed video_id=%s", video_id)
            raise AIEvidenceOptimizationError(str(exc) or "AI evidence optimization failed") from exc

    def _load_optional_json(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, dict) else None
        except Exception:
            return None

    def _resolve_safe_image(
        self,
        video_directory: Path,
        relative_path: str,
    ) -> tuple[str | None, bool]:
        if not relative_path:
            return None, False

        normalized = relative_path.replace("\\", "/")
        pure_path = PurePosixPath(normalized)
        windows_path = PureWindowsPath(normalized)
        if (
            pure_path.is_absolute()
            or windows_path.is_absolute()
            or windows_path.drive
            or ".." in pure_path.parts
        ):
            return None, False

        resolved_video_dir = video_directory.resolve()
        resolved_image = (resolved_video_dir / PurePosixPath(normalized)).resolve()
        try:
            resolved_image.relative_to(resolved_video_dir)
        except ValueError:
            return None, False

        if not resolved_image.is_file():
            return normalized, False
        return normalized, True

    def _persist_status(self, directory: Path, status: AIInputStatus) -> None:
        (directory / _STATUS_FILENAME).write_text(
            status.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def _build_preview(self, video_id: str, chunks: list[AIInputChunk]) -> str:
        lines = [f"# AI Evidence Preview: {video_id}", ""]
        lines.append("This preview contains deterministic evidence references only; no frame images are embedded.")
        lines.append("")
        for chunk in chunks:
            lines.append(f"## {chunk.chunk_id}: {chunk.time_range}")
            lines.append("")
            lines.append("### Transcript")
            if chunk.transcript:
                for segment in chunk.transcript:
                    lines.append(f"- [{segment.start} - {segment.end}] {segment.text}")
            else:
                lines.append("- No transcript segments available.")
            lines.append("")
            lines.append("### Visual Evidence")
            if chunk.visual_evidence:
                for frame in chunk.visual_evidence:
                    image_status = "available" if frame.image.available else "unavailable"
                    image_path = frame.image.relative_path or "not resolved"
                    lines.append(
                        f"- [{frame.timestamp}] {frame.frame_id}: OCR: {frame.ocr_text or 'No OCR text'}; "
                        f"Image: {image_status} (`{image_path}`)"
                    )
            else:
                lines.append("- No visual evidence available.")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _format_timestamp(seconds: float) -> str:
        total_milliseconds = max(0, round(seconds * 1000))
        hours, remainder = divmod(total_milliseconds, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        secs, milliseconds = divmod(remainder, 1000)
        if milliseconds:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}.{milliseconds:03d}"
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    @staticmethod
    def _parse_timestamp(timestamp: str) -> float:
        try:
            hours, minutes, seconds = timestamp.replace(",", ".").split(":")
            return float(hours) * 3600 + float(minutes) * 60 + float(seconds)
        except (TypeError, ValueError):
            return 0.0
