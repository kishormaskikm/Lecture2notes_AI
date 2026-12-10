"""Phase 10.1 validation of Phase 9.1 AI-ready evidence artifacts."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from app.core.config import Settings
from app.domain.exceptions import AIEvidenceOptimizationError, EvidenceAlignmentError
from app.schemas.openai_phase10 import (
    Phase10ImageManifest,
    Phase10ImageManifestEntry,
    Phase10InputChunk,
    Phase10InputValidation,
)

_VIDEO_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_CHUNK_ID_RE = re.compile(r"^CHUNK-[0-9]{6}$")
_TIMESTAMP_RE = re.compile(r"^(?P<hours>\d{2,}):(?P<minutes>[0-5]\d):(?P<seconds>[0-5]\d(?:\.\d+)?)$")


class Phase10InputValidator:
    """Validate and normalize existing Phase 9.1 artifacts for Phase 10."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    async def validate(self, video_id: str) -> Phase10InputValidation:
        if not _VIDEO_ID_RE.match(video_id):
            raise EvidenceAlignmentError(f"Invalid video ID '{video_id}'.")

        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise EvidenceAlignmentError(f"Video '{video_id}' not found.")

        ai_input_directory = directory / "ai_input"
        chunks_path = ai_input_directory / "ai_input_chunks.json"
        manifest_path = ai_input_directory / "image_manifest.json"

        if not chunks_path.is_file():
            raise EvidenceAlignmentError("Missing Phase 9.1 ai_input_chunks.json artifact.")
        if not manifest_path.is_file():
            raise EvidenceAlignmentError("Missing Phase 9.1 image_manifest.json artifact.")

        warnings: list[str] = []
        chunks_payload = self._load_json(chunks_path, "ai_input_chunks.json")
        manifest_payload = self._load_json(manifest_path, "image_manifest.json")

        payload_video_id = chunks_payload.get("video_id")
        manifest_video_id = manifest_payload.get("video_id")
        if payload_video_id != video_id:
            raise EvidenceAlignmentError("Chunk artifact video_id does not match the requested video.")
        if manifest_video_id != video_id:
            raise EvidenceAlignmentError("Image manifest video_id does not match the requested video.")

        raw_chunks = chunks_payload.get("chunks")
        if not isinstance(raw_chunks, list):
            raise EvidenceAlignmentError("Phase 9.1 'chunks' must be a JSON array.")

        raw_manifest_images = manifest_payload.get("images", [])
        if not isinstance(raw_manifest_images, list):
            raise EvidenceAlignmentError("Phase 9.1 image manifest 'images' must be a JSON array.")

        manifest_entries: list[Phase10ImageManifestEntry] = []
        manifest_frame_ids: set[str] = set()
        manifest_by_frame: dict[str, Phase10ImageManifestEntry] = {}
        for position, raw_entry in enumerate(raw_manifest_images, start=1):
            if not isinstance(raw_entry, dict):
                raise EvidenceAlignmentError(f"Malformed image manifest entry at position {position}.")
            try:
                frame_id = str(raw_entry["frame_id"])
                timestamp = str(raw_entry["timestamp"])
                manifest_relative_path = str(raw_entry["relative_path"])
                available = bool(raw_entry["available"])
            except (KeyError, TypeError, ValueError):
                raise EvidenceAlignmentError(
                    f"Malformed image manifest entry at position {position}."
                )

            self._parse_timestamp(timestamp)
            if frame_id in manifest_frame_ids:
                warnings.append(f"Duplicate image manifest frame_id '{frame_id}' was de-duplicated.")
            manifest_frame_ids.add(frame_id)

            safe_path, resolved_available = self._validate_image_reference(
                directory,
                manifest_relative_path,
                available,
            )
            if manifest_relative_path and safe_path is None:
                warnings.append(f"Unsafe image reference for frame '{frame_id}' was excluded.")

            entry = Phase10ImageManifestEntry(
                frame_id=frame_id,
                timestamp=timestamp,
                relative_path=safe_path or manifest_relative_path,
                available=resolved_available,
            )
            manifest_entries.append(entry)
            manifest_by_frame.setdefault(frame_id, entry)

        manifest = Phase10ImageManifest(video_id=video_id, images=manifest_entries)

        validated_chunks: list[Phase10InputChunk] = []
        seen_chunk_ids: set[str] = set()
        total_frames = 0

        for position, raw_chunk in enumerate(raw_chunks, start=1):
            if not isinstance(raw_chunk, dict):
                raise EvidenceAlignmentError(f"Malformed chunk entry at position {position}.")
            try:
                chunk_video_id = str(raw_chunk["video_id"])
                chunk_id = str(raw_chunk["chunk_id"])
                time_range = str(raw_chunk["time_range"])
            except (KeyError, TypeError, ValueError):
                raise EvidenceAlignmentError(f"Malformed chunk entry at position {position}.")

            if chunk_video_id != video_id:
                raise EvidenceAlignmentError(f"Chunk '{chunk_id}' video_id does not match requested video.")
            if not _CHUNK_ID_RE.match(chunk_id):
                raise EvidenceAlignmentError(f"Invalid chunk ID '{chunk_id}'.")
            if chunk_id in seen_chunk_ids:
                raise EvidenceAlignmentError(f"Duplicate chunk ID '{chunk_id}'.")
            seen_chunk_ids.add(chunk_id)

            start_timestamp, end_timestamp = self._parse_time_range(time_range)
            if end_timestamp < start_timestamp:
                raise EvidenceAlignmentError(f"Chunk '{chunk_id}' ends before it starts.")
            if validated_chunks:
                previous_start = self._parse_timestamp(
                    validated_chunks[-1].time_range.split(" - ", 1)[0]
                )
                if start_timestamp < previous_start:
                    warnings.append(
                        "Phase 9.1 chunk order was non-chronological and was normalized."
                    )

            raw_transcript = raw_chunk.get("transcript", [])
            if not isinstance(raw_transcript, list):
                raise EvidenceAlignmentError(f"Chunk '{chunk_id}' transcript must be a JSON array.")

            transcript_items = []
            previous_start = -1.0
            from app.schemas.openai_phase10 import Phase10TranscriptSegment

            for segment_position, raw_segment in enumerate(raw_transcript, start=1):
                if not isinstance(raw_segment, dict):
                    raise EvidenceAlignmentError(
                        f"Malformed transcript segment in chunk '{chunk_id}' at position {segment_position}."
                    )
                try:
                    start = str(raw_segment["start"])
                    end = str(raw_segment["end"])
                    text = str(raw_segment["text"])
                except (KeyError, TypeError, ValueError):
                    raise EvidenceAlignmentError(
                        f"Malformed transcript segment in chunk '{chunk_id}'."
                    )
                start_seconds = self._parse_timestamp(start)
                end_seconds = self._parse_timestamp(end)
                if end_seconds < start_seconds:
                    raise EvidenceAlignmentError(
                        f"Transcript segment ends before it starts in chunk '{chunk_id}'."
                    )
                if end_seconds < start_timestamp or start_seconds > end_timestamp:
                    raise EvidenceAlignmentError(
                        f"Transcript segment in chunk '{chunk_id}' falls outside its time range."
                    )
                if start_seconds < start_timestamp or end_seconds > end_timestamp:
                    warnings.append(
                        f"Transcript segment crosses a chunk boundary in '{chunk_id}'."
                    )
                if start_seconds < previous_start:
                    warnings.append(
                        f"Transcript segment order was non-monotonic in chunk '{chunk_id}'."
                    )
                previous_start = start_seconds
                if not text.strip():
                    warnings.append(
                        f"Empty transcript segment in chunk '{chunk_id}' was omitted."
                    )
                    continue
                transcript_items.append(Phase10TranscriptSegment(start=start, end=end, text=text))

            raw_visual = raw_chunk.get("visual_evidence", [])
            if not isinstance(raw_visual, list):
                raise EvidenceAlignmentError(f"Chunk '{chunk_id}' visual_evidence must be a JSON array.")

            visual_items = []
            seen_frame_ids: set[str] = set()
            from app.schemas.openai_phase10 import Phase10VisualEvidence, Phase10ImageReference

            for frame_position, raw_frame in enumerate(raw_visual, start=1):
                if not isinstance(raw_frame, dict):
                    raise EvidenceAlignmentError(
                        f"Malformed visual evidence in chunk '{chunk_id}' at position {frame_position}."
                    )
                try:
                    frame_id = str(raw_frame["frame_id"])
                    timestamp = str(raw_frame["timestamp"])
                    ocr_text = str(raw_frame.get("ocr_text", ""))
                    raw_image = raw_frame["image"]
                except (KeyError, TypeError, ValueError):
                    raise EvidenceAlignmentError(
                        f"Malformed visual evidence in chunk '{chunk_id}'."
                    )

                if frame_id in seen_frame_ids:
                    warnings.append(f"Duplicate frame reference '{frame_id}' in chunk '{chunk_id}' was omitted.")
                    continue
                seen_frame_ids.add(frame_id)

                if not isinstance(raw_image, dict):
                    raise EvidenceAlignmentError(
                        f"Frame '{frame_id}' in chunk '{chunk_id}' has malformed image metadata."
                    )

                frame_timestamp = self._parse_timestamp(timestamp)
                if frame_timestamp < start_timestamp or frame_timestamp > end_timestamp:
                    warnings.append(
                        f"Frame '{frame_id}' is outside chunk '{chunk_id}' time range."
                    )

                available = bool(raw_image.get("available", False))
                visual_relative_path = raw_image.get("relative_path")
                if visual_relative_path is not None:
                    visual_relative_path = str(visual_relative_path)

                if frame_id in manifest_by_frame:
                    manifest_entry = manifest_by_frame[frame_id]
                    if self._parse_timestamp(manifest_entry.timestamp) != frame_timestamp:
                        raise EvidenceAlignmentError(
                            f"Frame '{frame_id}' timestamp does not match the image manifest."
                        )
                    if (
                        visual_relative_path
                        and visual_relative_path.replace("\\", "/")
                        != manifest_entry.relative_path.replace("\\", "/")
                    ):
                        raise EvidenceAlignmentError(
                            f"Frame '{frame_id}' image reference does not match the image manifest."
                        )
                    available = manifest_entry.available
                    visual_relative_path = manifest_entry.relative_path
                elif visual_relative_path:
                    safe_path, resolved_available = self._validate_image_reference(
                        directory,
                        visual_relative_path,
                        available,
                    )
                    visual_relative_path = safe_path
                    available = resolved_available

                if not available:
                    warnings.append(f"Frame '{frame_id}' is unavailable in chunk '{chunk_id}'.")

                visual_items.append(Phase10VisualEvidence(
                    frame_id=frame_id,
                    timestamp=timestamp,
                    ocr_text=ocr_text,
                    image=Phase10ImageReference(
                        available=available,
                        relative_path=visual_relative_path,
                    ),
                ))
                total_frames += 1

            visual_items.sort(key=lambda item: (
                self._parse_timestamp(item.timestamp),
                int(item.frame_id.split("-")[-1]) if item.frame_id.split("-")[-1].isdigit() else 0,
                item.frame_id,
            ))
            transcript_items.sort(key=lambda item: (
                self._parse_timestamp(item.start),
                self._parse_timestamp(item.end),
                item.text,
            ))

            validated_chunks.append(Phase10InputChunk(
                video_id=chunk_video_id,
                chunk_id=chunk_id,
                time_range=time_range,
                transcript=transcript_items,
                visual_evidence=visual_items,
            ))

        validated_chunks.sort(key=lambda item: (
            self._parse_timestamp(item.time_range.split(" - ", 1)[0]),
            item.chunk_id,
        ))

        return Phase10InputValidation(
            schema_version="10.1",
            video_id=video_id,
            chunk_count=len(validated_chunks),
            total_frames=total_frames,
            warnings=warnings,
            chunks=validated_chunks,
            manifest=manifest,
        )

    def _load_json(self, path: Path, name: str) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise EvidenceAlignmentError(f"Malformed JSON in {name}: {exc.msg}") from exc
        if not isinstance(payload, dict):
            raise EvidenceAlignmentError(f"{name} root must be a JSON object.")
        return payload

    def _parse_time_range(self, time_range: str) -> tuple[float, float]:
        parts = time_range.split(" - ")
        if len(parts) != 2:
            raise EvidenceAlignmentError(f"Invalid chunk time_range '{time_range}'.")
        start = self._parse_timestamp(parts[0].strip())
        end = self._parse_timestamp(parts[1].strip())
        return start, end

    @staticmethod
    def _parse_timestamp(timestamp: str) -> float:
        match = _TIMESTAMP_RE.match(timestamp.strip())
        if not match:
            raise EvidenceAlignmentError(f"Invalid timestamp '{timestamp}'.")
        hours = int(match.group("hours"))
        minutes = int(match.group("minutes"))
        seconds = float(match.group("seconds"))
        return hours * 3600 + minutes * 60 + seconds

    def _validate_image_reference(
        self,
        directory: Path,
        relative_path: str,
        available: bool,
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

        resolved_directory = directory.resolve()
        resolved_image = (resolved_directory / PurePosixPath(normalized)).resolve()
        try:
            resolved_image.relative_to(resolved_directory)
        except ValueError:
            return None, False

        resolved_available = available and resolved_image.is_file()
        if not resolved_available:
            return normalized, False
        return normalized, True
