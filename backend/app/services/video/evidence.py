"""Phase 9 evidence alignment and timestamp-aware chunk generation."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.domain.exceptions import EvidenceAlignmentError, NotFoundError
from app.schemas.evidence import (
    EvidenceChunk,
    EvidenceChunkArtifact,
    EvidenceChunkConfiguration,
    EvidenceFrame,
    EvidenceOCREntry,
    EvidenceOCRRegion,
    EvidenceSummary,
    EvidenceTranscriptSegment,
)

logger = logging.getLogger(__name__)
_ARTIFACT_FILENAME = "evidence_chunks.json"
_PREVIEW_FILENAME = "evidence_chunks_preview.md"


class EvidenceAlignmentService:
    """Align transcript, selected-frame and OCR evidence into overlapping chunks."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    def load_artifact(self, video_id: str) -> EvidenceChunkArtifact | None:
        path = self.video_directory(video_id) / _ARTIFACT_FILENAME
        if not path.is_file():
            return None
        try:
            return EvidenceChunkArtifact.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load evidence chunks video_id=%s", video_id, exc_info=True)
            return None

    async def align(
        self,
        video_id: str,
        chunk_duration_seconds: float | None = None,
        chunk_overlap_seconds: float | None = None,
        retry: bool = False,
    ) -> EvidenceChunkArtifact:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        duration = (
            self._settings.evidence_chunk_duration_seconds
            if chunk_duration_seconds is None
            else chunk_duration_seconds
        )
        overlap = (
            self._settings.evidence_chunk_overlap_seconds
            if chunk_overlap_seconds is None
            else chunk_overlap_seconds
        )
        if duration <= 0:
            raise EvidenceAlignmentError("Chunk duration must be greater than zero.")
        if overlap < 0:
            raise EvidenceAlignmentError("Chunk overlap cannot be negative.")
        if overlap >= duration:
            raise EvidenceAlignmentError("Chunk overlap must be less than chunk duration.")

        existing = self.load_artifact(video_id)
        if (
            existing is not None
            and existing.status in {"completed", "partial"}
            and not retry
            and existing.chunking_configuration.chunk_duration_seconds == duration
            and existing.chunking_configuration.chunk_overlap_seconds == overlap
        ):
            return existing

        started_at = datetime.now(timezone.utc)
        configuration = {
            "chunk_duration_seconds": duration,
            "chunk_overlap_seconds": overlap,
        }

        transcript_segments, missing_sources = self._load_transcript(directory)
        selected_frames, missing_frames = self._load_selected_frames(directory)
        ocr_frames, missing_ocr = self._load_ocr(directory)
        missing_sources.extend(missing_frames)
        missing_sources.extend(missing_ocr)
        missing_sources = list(dict.fromkeys(missing_sources))

        lecture_duration = self._load_duration(directory)
        evidence_maxima = [
            max((segment["end_seconds"] for segment in transcript_segments), default=0.0),
            max((frame["timestamp_seconds"] for frame in selected_frames), default=0.0),
            max((ocr["timestamp_seconds"] for ocr in ocr_frames), default=0.0),
        ]
        if lecture_duration is None:
            lecture_duration = max(evidence_maxima)

        if lecture_duration <= 0:
            artifact = EvidenceChunkArtifact(
                video_id=video_id,
                status="partial" if missing_sources else "completed",
                chunking_configuration=configuration,
                total_chunks=0,
                total_transcript_segments=len(transcript_segments),
                total_selected_frames=len(selected_frames),
                total_ocr_frames=len(ocr_frames),
                missing_sources=missing_sources,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                chunks=[],
                error=None,
            )
            self._persist(directory, artifact)
            return artifact

        try:
            chunks: list[EvidenceChunk] = []
            chunk_start = 0.0
            chunk_index = 1

            while chunk_start < lecture_duration:
                chunk_end = min(lecture_duration, chunk_start + duration)

                transcript_entries: list[EvidenceTranscriptSegment] = []
                transcript_ids: set[str] = set()
                for segment in transcript_segments:
                    if segment["start_seconds"] < chunk_end and segment["end_seconds"] > chunk_start:
                        segment_id = str(segment["segment_id"])
                        if segment_id in transcript_ids:
                            continue
                        transcript_ids.add(segment_id)
                        transcript_entries.append(
                            EvidenceTranscriptSegment(
                                segment_id=segment_id,
                                start_seconds=float(segment["start_seconds"]),
                                end_seconds=float(segment["end_seconds"]),
                                text=str(segment["text"]),
                            )
                        )

                transcript_entries.sort(key=lambda item: (item.start_seconds, item.end_seconds, item.segment_id))

                frame_entries: list[EvidenceFrame] = []
                frame_ids: set[str] = set()
                for frame in selected_frames:
                    timestamp = float(frame["timestamp_seconds"])
                    if chunk_start <= timestamp <= chunk_end:
                        frame_id = str(frame["frame_id"])
                        if frame_id in frame_ids:
                            continue
                        frame_ids.add(frame_id)
                        frame_entries.append(
                            EvidenceFrame(
                                frame_id=frame_id,
                                frame_index=int(frame["frame_index"]),
                                timestamp_seconds=timestamp,
                                timestamp_formatted=str(frame["timestamp_formatted"]),
                                file_path=str(frame["file_path"]),
                                selection_reason=frame.get("selection_reason"),
                            )
                        )

                frame_entries.sort(key=lambda item: (item.timestamp_seconds, item.frame_index, item.frame_id))

                ocr_entries: list[EvidenceOCREntry] = []
                ocr_ids: set[str] = set()
                frame_lookup = {frame.frame_id: frame for frame in frame_entries}
                for ocr in sorted(ocr_frames, key=lambda item: (
                    item["timestamp_seconds"],
                    item["frame_index"],
                    item["frame_id"],
                )):
                    frame_id = str(ocr["frame_id"])
                    if frame_id not in frame_lookup or frame_id in ocr_ids:
                        continue
                    ocr_ids.add(frame_id)

                    regions: list[EvidenceOCRRegion] = []
                    for region_index, region in enumerate(ocr.get("text_regions", []), start=1):
                        bounding_box = region.get("bounding_box")
                        if not isinstance(bounding_box, dict):
                            continue
                        try:
                            normalized_box = {
                                "x1": int(bounding_box["x1"]),
                                "y1": int(bounding_box["y1"]),
                                "x2": int(bounding_box["x2"]),
                                "y2": int(bounding_box["y2"]),
                            }
                        except (KeyError, TypeError, ValueError):
                            continue
                        regions.append(
                            EvidenceOCRRegion(
                                region_id=str(region.get("region_id") or f"R-{region_index:06d}"),
                                text=str(region.get("text", "")),
                                confidence=region.get("confidence"),
                                bounding_box=normalized_box,
                            )
                        )

                    ocr_entries.append(
                        EvidenceOCREntry(
                            frame_id=frame_id,
                            timestamp_seconds=float(ocr["timestamp_seconds"]),
                            timestamp_formatted=str(ocr["timestamp_formatted"]),
                            detected_text=str(ocr.get("detected_text", "")),
                            text_regions=regions,
                        )
                    )

                evidence_summary = EvidenceSummary(
                    transcript_segment_count=len(transcript_entries),
                    frame_count=len(frame_entries),
                    ocr_frame_count=len(ocr_entries),
                    ocr_region_count=sum(len(entry.text_regions) for entry in ocr_entries),
                )

                chunks.append(
                    EvidenceChunk(
                        video_id=video_id,
                        chunk_id=f"CHUNK-{chunk_index:06d}",
                        chunk_index=chunk_index,
                        start_seconds=chunk_start,
                        end_seconds=chunk_end,
                        start_timestamp=self._format_timestamp(chunk_start),
                        end_timestamp=self._format_timestamp(chunk_end),
                        transcript_segments=transcript_entries,
                        transcript_text=" ".join(segment.text.strip() for segment in transcript_entries if segment.text.strip()),
                        frames=frame_entries,
                        ocr_evidence=ocr_entries,
                        evidence_summary=evidence_summary,
                    )
                )

                if chunk_end >= lecture_duration:
                    break

                next_start = chunk_end - overlap
                if next_start <= chunk_start:
                    next_start = chunk_end
                chunk_start = next_start
                chunk_index += 1

            artifact = EvidenceChunkArtifact(
                video_id=video_id,
                status="partial" if missing_sources else "completed",
                chunking_configuration=configuration,
                total_chunks=len(chunks),
                total_transcript_segments=len(transcript_segments),
                total_selected_frames=len(selected_frames),
                total_ocr_frames=len(ocr_frames),
                missing_sources=missing_sources,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                chunks=chunks,
                error=None,
            )
            self._persist(directory, artifact)
            self._write_preview(directory, artifact)
            logger.info(
                "Evidence alignment completed video_id=%s chunks=%d transcript_segments=%d frames=%d ocr_frames=%d",
                video_id,
                len(chunks),
                len(transcript_segments),
                len(selected_frames),
                len(ocr_frames),
            )
            return artifact
        except Exception as exc:
            artifact = EvidenceChunkArtifact(
                video_id=video_id,
                status="failed",
                chunking_configuration=configuration,
                total_transcript_segments=len(transcript_segments),
                total_selected_frames=len(selected_frames),
                total_ocr_frames=len(ocr_frames),
                missing_sources=missing_sources,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error=str(exc) or type(exc).__name__,
            )
            self._persist(directory, artifact)
            logger.exception("Evidence alignment failed video_id=%s", video_id)
            raise EvidenceAlignmentError(str(exc) or "Evidence alignment failed") from exc

    def _load_transcript(self, directory: Path) -> tuple[list[dict[str, Any]], list[str]]:
        path = directory / "transcript.json"
        if not path.is_file():
            return [], ["transcript"]
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            segments = payload.get("segments", [])
            if not isinstance(segments, list):
                return [], ["transcript"]
            cleaned: list[dict[str, Any]] = []
            for segment in segments:
                if not isinstance(segment, dict):
                    continue
                try:
                    start = float(segment["start_seconds"])
                    end = float(segment["end_seconds"])
                    text = str(segment["text"])
                except (KeyError, TypeError, ValueError):
                    continue
                if end < start:
                    continue
                cleaned.append({
                    "segment_id": str(segment.get("segment_id") or f"T-{len(cleaned) + 1:06d}"),
                    "start_seconds": start,
                    "end_seconds": end,
                    "text": text,
                })

            cleaned.sort(key=lambda item: (item["start_seconds"], item["end_seconds"], item["segment_id"]))
            unique: list[dict[str, Any]] = []
            ids: set[str] = set()
            for segment in cleaned:
                if segment["segment_id"] in ids:
                    continue
                ids.add(segment["segment_id"])
                unique.append(segment)
            return unique, []
        except Exception:
            return [], ["transcript"]

    def _load_selected_frames(self, directory: Path) -> tuple[list[dict[str, Any]], list[str]]:
        path = directory / "frames" / "selected_frames_metadata.json"
        if not path.is_file():
            return [], ["selected_frames"]
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            frames = payload.get("frames", [])
            if not isinstance(frames, list):
                return [], ["selected_frames"]

            cleaned: list[dict[str, Any]] = []
            ids: set[str] = set()
            for frame in frames:
                if not isinstance(frame, dict):
                    continue
                try:
                    timestamp = float(frame["timestamp_seconds"])
                    frame_index = int(frame["frame_index"])
                except (KeyError, TypeError, ValueError):
                    continue
                frame_id = str(frame.get("frame_id") or f"F-{frame_index:06d}")
                if frame_id in ids:
                    continue
                ids.add(frame_id)
                cleaned.append({
                    "frame_id": frame_id,
                    "frame_index": frame_index,
                    "timestamp_seconds": timestamp,
                    "timestamp_formatted": str(frame.get("timestamp_formatted") or self._format_timestamp(timestamp)),
                    "file_path": str(frame.get("file_path", "")),
                    "selection_reason": frame.get("selection_reason"),
                })

            cleaned.sort(key=lambda item: (item["timestamp_seconds"], item["frame_index"], item["frame_id"]))
            return cleaned, []
        except Exception:
            return [], ["selected_frames"]

    def _load_ocr(self, directory: Path) -> tuple[list[dict[str, Any]], list[str]]:
        path = directory / "ocr_results.json"
        if not path.is_file():
            return [], ["ocr"]
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            frames = payload.get("frames", [])
            if not isinstance(frames, list):
                return [], ["ocr"]

            cleaned: list[dict[str, Any]] = []
            ids: set[str] = set()
            for frame in frames:
                if not isinstance(frame, dict):
                    continue
                frame_id = str(frame.get("frame_id", ""))
                if not frame_id or frame_id in ids:
                    continue
                try:
                    timestamp = float(frame["timestamp_seconds"])
                    frame_index = int(frame["frame_index"])
                except (KeyError, TypeError, ValueError):
                    continue
                ids.add(frame_id)
                cleaned.append({
                    "frame_id": frame_id,
                    "frame_index": frame_index,
                    "timestamp_seconds": timestamp,
                    "timestamp_formatted": str(frame.get("timestamp_formatted") or self._format_timestamp(timestamp)),
                    "detected_text": str(frame.get("detected_text", "")),
                    "text_regions": frame.get("text_regions", []) if isinstance(frame.get("text_regions", []), list) else [],
                })

            cleaned.sort(key=lambda item: (item["timestamp_seconds"], item["frame_index"], item["frame_id"]))
            return cleaned, []
        except Exception:
            return [], ["ocr"]

    def _load_duration(self, directory: Path) -> float | None:
        metadata_path = directory / "source_metadata.json"
        if metadata_path.is_file():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                duration = metadata.get("duration_seconds")
                if duration is not None:
                    duration = float(duration)
                    if duration > 0:
                        return duration
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        return None

    def _persist(self, directory: Path, artifact: EvidenceChunkArtifact) -> None:
        (directory / _ARTIFACT_FILENAME).write_text(
            artifact.model_dump_json(indent=2),
            encoding="utf-8",
        )

    def _write_preview(self, directory: Path, artifact: EvidenceChunkArtifact) -> None:
        lines = [f"# Evidence Chunks: {artifact.video_id}", ""]
        lines.append(
            f"Chunk duration: {artifact.chunking_configuration.chunk_duration_seconds:g}s; "
            f"Overlap: {artifact.chunking_configuration.chunk_overlap_seconds:g}s"
        )
        lines.append("")
        for chunk in artifact.chunks:
            lines.append(f"## Chunk {chunk.chunk_index}: {chunk.start_timestamp} - {chunk.end_timestamp}")
            lines.append("")
            lines.append(
                f"Evidence: {chunk.evidence_summary.transcript_segment_count} transcript segments, "
                f"{chunk.evidence_summary.frame_count} frames, "
                f"{chunk.evidence_summary.ocr_frame_count} OCR frames"
            )
            lines.append("")
            if chunk.transcript_text:
                lines.append("### Transcript")
                lines.append(chunk.transcript_text)
                lines.append("")
            if chunk.frames:
                lines.append("### Frames")
                for frame in chunk.frames:
                    lines.append(f"- [{frame.timestamp_formatted}] {frame.frame_id}: `{frame.file_path}`")
                lines.append("")
            if chunk.ocr_evidence:
                lines.append("### OCR")
                for ocr in chunk.ocr_evidence:
                    lines.append(f"- [{ocr.timestamp_formatted}] {ocr.frame_id}: {ocr.detected_text}")
                lines.append("")
        (directory / _PREVIEW_FILENAME).write_text("\n".join(lines), encoding="utf-8")

    @staticmethod
    def _format_timestamp(seconds: float) -> str:
        total_seconds = max(0, round(seconds))
        hours, remainder = divmod(total_seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
