"""Phase 7 lightweight dHash frame deduplication and representative selection."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from app.core.config import Settings
from app.domain.exceptions import FrameSelectionError, NotFoundError
from app.schemas.frames import (
    FrameIndex,
    FrameSelectionStatus,
    SelectedFrame,
    SelectedFrameIndex,
)

logger = logging.getLogger(__name__)
_STATUS_FILENAME = "frame_selection.json"
_SELECTED_METADATA_FILENAME = "selected_frames_metadata.json"


class FrameSelectionService:
    """Deduplicate Phase 6 frames visually without modifying or copying images."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    def status_path(self, video_id: str) -> Path:
        return self.video_directory(video_id) / _STATUS_FILENAME

    def load_status(self, video_id: str) -> FrameSelectionStatus | None:
        path = self.status_path(video_id)
        if not path.is_file():
            return None
        try:
            return FrameSelectionStatus.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load frame selection status video_id=%s", video_id, exc_info=True)
            return None

    def load_index(self, video_id: str) -> SelectedFrameIndex | None:
        path = self.video_directory(video_id) / "frames" / _SELECTED_METADATA_FILENAME
        if not path.is_file():
            return None
        try:
            return SelectedFrameIndex.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load selected frame metadata video_id=%s", video_id, exc_info=True)
            return None

    async def select(
        self,
        video_id: str,
        threshold: int | None = None,
        hash_algorithm: str | None = None,
        retry: bool = False,
        max_selected: int | None = None,
    ) -> FrameSelectionStatus:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        selected_threshold = (
            self._settings.frame_similarity_threshold
            if threshold is None
            else threshold
        )
        selected_algorithm = (
            self._settings.frame_hash_algorithm
            if hash_algorithm is None
            else hash_algorithm.strip().lower()
        )
        selected_max = (
            self._settings.frame_max_selected
            if max_selected is None
            else max_selected
        )

        if not 0 <= selected_threshold <= 64:
            raise FrameSelectionError("Similarity threshold must be between 0 and 64.")
        if selected_algorithm != "dhash":
            raise FrameSelectionError("Only the 'dhash' algorithm is supported in this phase.")
        if selected_max < 0:
            raise FrameSelectionError("Maximum selected frames must be zero or greater.")

        existing = self.load_status(video_id)
        if (
            existing is not None
            and existing.status == "completed"
            and not retry
            and existing.similarity_threshold == selected_threshold
            and existing.deduplication_method == "dhash"
            and existing.max_selected_frames == selected_max
        ):
            return existing

        frame_metadata_path = directory / "frames" / "frames_metadata.json"
        if not frame_metadata_path.is_file():
            raise NotFoundError(
                f"Phase 6 frame metadata not found for video '{video_id}'. "
                "Run frame extraction first."
            )

        try:
            frame_index = FrameIndex.model_validate_json(
                frame_metadata_path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise FrameSelectionError("Phase 6 frame metadata is invalid or unreadable.") from exc

        started_at = datetime.now(timezone.utc)
        status = FrameSelectionStatus(
            video_id=video_id,
            status="processing",
            total_extracted_frames=len(frame_index.frames),
            deduplication_method="dhash",
            similarity_threshold=selected_threshold,
            max_selected_frames=selected_max,
            started_at=started_at,
        )
        self._persist_status(status)

        try:
            selected_frames: list[SelectedFrame] = []
            selected_signature: tuple[int, float] | None = None

            for frame in frame_index.frames:
                if selected_max > 0 and len(selected_frames) >= selected_max:
                    break

                image_path = directory / frame.file_path
                try:
                    frame_signature = await asyncio.to_thread(self._dhash, image_path)
                except (FileNotFoundError, OSError, ValueError):
                    logger.warning(
                        "Skipping unreadable or missing frame video_id=%s frame_id=%s path=%s",
                        video_id,
                        frame.frame_id,
                        frame.file_path,
                    )
                    continue

                if selected_signature is None:
                    reason = "initial frame"
                    score = 1.0
                    select = True
                else:
                    selected_hash, selected_mean = selected_signature
                    frame_hash, frame_mean = frame_signature
                    hash_distance = (selected_hash ^ frame_hash).bit_count()
                    luminance_distance = int(abs(selected_mean - frame_mean) / 255.0 * 64.0)
                    distance = hash_distance + luminance_distance
                    score = max(0.0, 1.0 - (distance / 128.0))
                    if distance <= selected_threshold:
                        reason = "near-identical frame"
                        select = False
                    else:
                        reason = "significant visual change"
                        select = True

                if select:
                    selected_frames.append(
                        SelectedFrame(
                            video_id=video_id,
                            frame_id=frame.frame_id,
                            frame_index=frame.frame_index,
                            timestamp_seconds=frame.timestamp_seconds,
                            timestamp_formatted=frame.timestamp_formatted,
                            file_path=frame.file_path,
                            width=frame.width,
                            height=frame.height,
                            selection_reason=reason,
                            similarity_score=score,
                        )
                    )
                    selected_signature = frame_signature

            total_selected = len(selected_frames)
            total_skipped = len(frame_index.frames) - total_selected
            total_skipped = max(total_skipped, 0)

            processing_timestamp = datetime.now(timezone.utc)
            selected_index = SelectedFrameIndex(
                video_id=video_id,
                total_extracted_frames=len(frame_index.frames),
                total_selected_frames=total_selected,
                total_skipped_frames=total_skipped,
                deduplication_method="dhash",
                similarity_threshold=selected_threshold,
                processing_timestamp=processing_timestamp,
                frames=selected_frames,
            )

            selected_metadata_path = directory / "frames" / _SELECTED_METADATA_FILENAME
            selected_metadata_path.parent.mkdir(parents=True, exist_ok=True)
            selected_metadata_path.write_text(
                selected_index.model_dump_json(indent=2),
                encoding="utf-8",
            )

            status = FrameSelectionStatus(
                video_id=video_id,
                status="completed",
                total_extracted_frames=len(frame_index.frames),
                total_selected_frames=total_selected,
                total_skipped_frames=total_skipped,
                deduplication_method="dhash",
                similarity_threshold=selected_threshold,
                max_selected_frames=selected_max,
                selected_metadata_path=f"frames/{_SELECTED_METADATA_FILENAME}",
                started_at=started_at,
                completed_at=processing_timestamp,
                error=None,
            )
            self._persist_status(status)

            logger.info(
                "Frame selection completed video_id=%s extracted=%d selected=%d skipped=%d threshold=%d",
                video_id,
                len(frame_index.frames),
                total_selected,
                total_skipped,
                selected_threshold,
            )
            return status
        except Exception as exc:
            status = FrameSelectionStatus(
                video_id=video_id,
                status="failed",
                deduplication_method="dhash",
                similarity_threshold=selected_threshold,
                max_selected_frames=selected_max,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error=str(exc) or type(exc).__name__,
            )
            self._persist_status(status)
            logger.exception("Frame selection failed video_id=%s", video_id)
            raise FrameSelectionError(str(exc) or "Frame selection failed") from exc

    @staticmethod
    def _dhash(image_path: Path) -> tuple[int, float]:
        with Image.open(image_path) as image:
            grayscale = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = list(grayscale.tobytes())
            mean_luminance = sum(pixels) / len(pixels)

        hash_value = 0
        for row in range(8):
            for column in range(8):
                left = pixels[row * 9 + column]
                right = pixels[row * 9 + column + 1]
                hash_value = (hash_value << 1) | (1 if left < right else 0)
        return hash_value, mean_luminance

    def _persist_status(self, status: FrameSelectionStatus) -> None:
        self.status_path(status.video_id).write_text(
            status.model_dump_json(indent=2),
            encoding="utf-8",
        )
