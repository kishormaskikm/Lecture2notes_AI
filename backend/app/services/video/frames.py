"""Phase 6 periodic frame extraction and frame metadata persistence."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from app.core.config import Settings
from app.domain.exceptions import FrameExtractionError, NotFoundError, ValidationError
from app.integrations.media.ffmpeg import FFmpegAdapter
from app.schemas.frames import ExtractedFrame, FrameExtractionStatus, FrameIndex

logger = logging.getLogger(__name__)
_STATUS_FILENAME = "frame_extraction.json"
_FRAME_METADATA_FILENAME = "frames_metadata.json"


class FrameExtractionService:
    """Extract configurable periodic frames from an uploaded original video."""

    def __init__(
        self,
        settings: Settings,
        ffmpeg: FFmpegAdapter | None = None,
    ) -> None:
        self._settings = settings
        self._ffmpeg = ffmpeg or FFmpegAdapter(settings.ffmpeg_executable)

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    def status_path(self, video_id: str) -> Path:
        return self.video_directory(video_id) / _STATUS_FILENAME

    def find_original_video(self, video_id: str) -> Path:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        candidates = [
            path
            for path in directory.iterdir()
            if path.is_file()
            and path.suffix.lower() in {
                ".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm",
                ".avi", ".wmv", ".asf", ".flv", ".mpg", ".mpeg", ".ts", ".mts", ".m2ts",
            }
        ]
        if not candidates:
            raise NotFoundError(f"Original video not found for '{video_id}'.")
        return candidates[0]

    def load_status(self, video_id: str) -> FrameExtractionStatus | None:
        path = self.status_path(video_id)
        if not path.is_file():
            return None
        try:
            return FrameExtractionStatus.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load frame extraction status video_id=%s", video_id, exc_info=True)
            return None

    def load_index(self, video_id: str) -> FrameIndex | None:
        directory = self.video_directory(video_id)
        path = directory / "frames" / _FRAME_METADATA_FILENAME
        if not path.is_file():
            return None
        try:
            return FrameIndex.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load frame metadata video_id=%s", video_id, exc_info=True)
            return None

    async def extract(
        self,
        video_id: str,
        interval_seconds: float | None = None,
        retry: bool = False,
    ) -> FrameExtractionStatus:
        interval = (
            self._settings.frame_extraction_interval_seconds
            if interval_seconds is None
            else interval_seconds
        )
        if interval <= 0:
            raise ValidationError("Frame extraction interval must be greater than zero.")

        video_path = self.find_original_video(video_id)
        directory = video_path.parent

        existing = self.load_status(video_id)
        if existing is not None and existing.status == "processing":
            return existing
        if (
            existing is not None
            and existing.status == "completed"
            and not retry
            and existing.interval_seconds == interval
        ):
            return existing

        output_format = self._settings.frame_output_format.lower().lstrip(".")
        if output_format not in {"jpg", "jpeg", "png"}:
            raise ValidationError("Frame output format must be jpg, jpeg or png.")

        now = datetime.now(timezone.utc)
        status = FrameExtractionStatus(
            video_id=video_id,
            status="processing",
            interval_seconds=interval,
            output_format=output_format,
            total_frames=0,
            started_at=now,
        )
        self._persist_status(directory, status)

        temp_directory = directory / "frames.tmp"
        final_directory = directory / "frames"
        backup_directory = directory / "frames.previous"

        try:
            if temp_directory.exists():
                self._remove_tree(temp_directory)
            temp_directory.mkdir(parents=True)

            await self._ffmpeg.extract_frames(
                video_path,
                temp_directory,
                interval,
                output_format,
                self._settings.frame_jpeg_quality,
            )

            suffix = ".jpg" if output_format in {"jpg", "jpeg"} else ".png"
            sequence_files = sorted(temp_directory.glob(f"frame_*{suffix}"))
            if not sequence_files:
                raise RuntimeError("FFmpeg did not extract any readable frames")

            frames: list[ExtractedFrame] = []
            for frame_index, sequence_path in enumerate(sequence_files, start=1):
                timestamp = frame_index * interval
                timestamp_formatted = self._format_timestamp(timestamp)
                final_name = f"frame_{frame_index:06d}_{timestamp_formatted.replace(':', '-')}{suffix}"

                try:
                    with Image.open(sequence_path) as image:
                        image.verify()
                    with Image.open(sequence_path) as image:
                        width, height = image.size
                except Exception as exc:
                    raise RuntimeError(f"Extracted frame is not a readable image: {sequence_path.name}") from exc

                if width <= 0 or height <= 0:
                    raise RuntimeError(f"Extracted frame has invalid dimensions: {sequence_path.name}")

                final_path = temp_directory / final_name
                sequence_path.replace(final_path)
                frames.append(
                    ExtractedFrame(
                        video_id=video_id,
                        frame_id=f"F-{frame_index:06d}",
                        frame_index=frame_index,
                        timestamp_seconds=timestamp,
                        timestamp_formatted=timestamp_formatted,
                        file_path=f"frames/{final_name}",
                        width=width,
                        height=height,
                    )
                )

            frame_index = FrameIndex(
                video_id=video_id,
                interval_seconds=interval,
                output_format=output_format,
                frames=frames,
            )
            (temp_directory / _FRAME_METADATA_FILENAME).write_text(
                frame_index.model_dump_json(indent=2),
                encoding="utf-8",
            )

            self._swap_directory(temp_directory, final_directory, backup_directory)

            completed_at = datetime.now(timezone.utc)
            status = FrameExtractionStatus(
                video_id=video_id,
                status="completed",
                interval_seconds=interval,
                output_format=output_format,
                total_frames=len(frames),
                frame_metadata_path=f"frames/{_FRAME_METADATA_FILENAME}",
                started_at=now,
                completed_at=completed_at,
                error=None,
            )
            self._persist_status(directory, status)

            logger.info(
                "Frame extraction completed video_id=%s frames=%d interval=%.3fs",
                video_id,
                len(frames),
                interval,
            )
            return status
        except Exception as exc:
            if temp_directory.exists():
                self._remove_tree(temp_directory)

            status = FrameExtractionStatus(
                video_id=video_id,
                status="failed",
                interval_seconds=interval,
                output_format=output_format,
                total_frames=0,
                started_at=now,
                completed_at=datetime.now(timezone.utc),
                error=str(exc) or type(exc).__name__,
            )
            self._persist_status(directory, status)
            logger.exception("Frame extraction failed video_id=%s", video_id)
            raise FrameExtractionError(str(exc) or "Frame extraction failed") from exc

    def _persist_status(self, directory: Path, status: FrameExtractionStatus) -> None:
        self.status_path(status.video_id).write_text(
            status.model_dump_json(indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _format_timestamp(seconds: float) -> str:
        total_seconds = max(0, round(seconds))
        hours, remainder = divmod(total_seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    @staticmethod
    def _remove_tree(path: Path) -> None:
        if not path.exists():
            return
        for child in path.iterdir():
            if child.is_dir():
                FrameExtractionService._remove_tree(child)
            else:
                child.unlink(missing_ok=True)
        path.rmdir()

    @staticmethod
    def _swap_directory(temp: Path, final: Path, backup: Path) -> None:
        if backup.exists():
            FrameExtractionService._remove_tree(backup)
        if final.exists():
            final.replace(backup)
        try:
            temp.replace(final)
        except Exception:
            if backup.exists():
                backup.replace(final)
            raise
        if backup.exists():
            FrameExtractionService._remove_tree(backup)
