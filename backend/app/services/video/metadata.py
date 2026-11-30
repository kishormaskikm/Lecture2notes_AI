"""Video metadata extraction service using FFprobe.

Extracts structured metadata from a locally stored video, persists it as
``source_metadata.json`` alongside the video file, and loads it back for
API responses.  This service is intentionally stateless and reusable by
future processing stages (preflight, visual scanning, etc.).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.domain.exceptions import NotFoundError, ValidationError
from app.integrations.media.ffprobe import FFprobeAdapter
from app.schemas.video_metadata import (
    AudioStreamDetails,
    FormatDetails,
    VideoMetadata,
    VideoStreamDetails,
)

logger = logging.getLogger(__name__)

_METADATA_FILENAME = "source_metadata.json"


# ── Safe value parsers ──────────────────────────────────────────────────────

def _safe_int(value: Any) -> int | None:
    """Parse an integer, returning *None* on failure or negative values."""
    if value is None:
        return None
    try:
        v = int(value)
        return v if v >= 0 else None
    except (ValueError, TypeError):
        return None


def _safe_float(value: Any) -> float | None:
    """Parse a float, returning *None* on failure or negative values."""
    if value is None:
        return None
    try:
        v = float(value)
        return v if v >= 0 else None
    except (ValueError, TypeError):
        return None


def _parse_frame_rate(value: Any) -> float | None:
    """Parse a rational frame-rate string like ``'30/1'`` into a float."""
    if not value or str(value) in {"0/0", "0", ""}:
        return None
    try:
        result = float(Fraction(str(value)))
        return result if result > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


# ── Stream parsers ──────────────────────────────────────────────────────────

def _parse_video_stream(raw: dict[str, Any]) -> VideoStreamDetails:
    fps = _parse_frame_rate(raw.get("avg_frame_rate"))
    if fps is None:
        fps = _parse_frame_rate(raw.get("r_frame_rate"))

    return VideoStreamDetails(
        index=int(raw.get("index", 0)),
        codec_name=raw.get("codec_name"),
        codec_long_name=raw.get("codec_long_name"),
        profile=raw.get("profile") if raw.get("profile") != "unknown" else None,
        width=_safe_int(raw.get("width")),
        height=_safe_int(raw.get("height")),
        display_aspect_ratio=raw.get("display_aspect_ratio"),
        pix_fmt=raw.get("pix_fmt"),
        avg_frame_rate=raw.get("avg_frame_rate"),
        r_frame_rate=raw.get("r_frame_rate"),
        fps=fps,
        nb_frames=_safe_int(raw.get("nb_frames")),
        duration_seconds=_safe_float(raw.get("duration")),
        bit_rate=_safe_int(raw.get("bit_rate")),
        level=_safe_int(raw.get("level")),
    )


def _parse_audio_stream(raw: dict[str, Any]) -> AudioStreamDetails:
    return AudioStreamDetails(
        index=int(raw.get("index", 0)),
        codec_name=raw.get("codec_name"),
        codec_long_name=raw.get("codec_long_name"),
        profile=raw.get("profile") if raw.get("profile") != "unknown" else None,
        sample_rate=_safe_int(raw.get("sample_rate")),
        channels=_safe_int(raw.get("channels")),
        channel_layout=raw.get("channel_layout"),
        bit_rate=_safe_int(raw.get("bit_rate")),
        duration_seconds=_safe_float(raw.get("duration")),
    )


# ── Service ─────────────────────────────────────────────────────────────────

class VideoMetadataService:
    """Extract, persist and load structured video metadata.

    Parameters
    ----------
    settings:
        Application settings (provides upload directory and FFprobe path).
    ffprobe:
        Optional FFprobe adapter override (useful for testing).
    """

    def __init__(
        self,
        settings: Settings,
        ffprobe: FFprobeAdapter | None = None,
    ) -> None:
        self._settings = settings
        self._ffprobe = ffprobe or FFprobeAdapter(settings.ffprobe_executable)

    # ── Public API ───────────────────────────────────────────────────────

    async def extract(
        self,
        video_path: Path,
        video_id: str,
        filename: str,
    ) -> VideoMetadata:
        """Run FFprobe on *video_path* and return structured metadata.

        Raises
        ------
        ValidationError
            When the file cannot be probed or contains no usable streams.
        RuntimeError
            When FFprobe is not installed or returns a non-zero exit code.
        """
        if not video_path.is_file():
            raise ValidationError(f"Video file not found: {video_path.name}")

        file_size = video_path.stat().st_size

        logger.info(
            "Extracting metadata video_id=%s path=%s size=%d",
            video_id,
            video_path.name,
            file_size,
        )

        try:
            raw = await self._ffprobe.inspect(video_path)
        except RuntimeError:
            logger.exception("FFprobe failed for video_id=%s", video_id)
            raise

        metadata = self._parse_raw(raw, video_id, filename, file_size)

        logger.info(
            "Metadata extracted video_id=%s duration=%.2fs resolution=%sx%s "
            "video_codec=%s audio_codec=%s fps=%s frame_count=%s has_audio=%s",
            video_id,
            metadata.duration_seconds or 0,
            metadata.width or "?",
            metadata.height or "?",
            metadata.video_codec or "none",
            metadata.audio_codec or "none",
            metadata.fps or "?",
            metadata.frame_count or "?",
            metadata.has_audio,
        )

        return metadata

    async def extract_and_persist(
        self,
        video_path: Path,
        video_id: str,
        filename: str,
    ) -> VideoMetadata:
        """Extract metadata and write ``source_metadata.json`` beside the video."""
        metadata = await self.extract(video_path, video_id, filename)
        self._persist(metadata, video_path.parent)
        return metadata

    def load(self, video_id: str) -> VideoMetadata | None:
        """Load previously persisted metadata for *video_id*.

        Returns *None* when the metadata file does not exist.
        """
        directory = Path(self._settings.upload_directory).expanduser().resolve() / video_id
        metadata_path = directory / _METADATA_FILENAME
        if not metadata_path.is_file():
            return None
        try:
            return VideoMetadata.model_validate_json(
                metadata_path.read_text(encoding="utf-8")
            )
        except Exception:
            logger.warning(
                "Failed to load persisted metadata for video_id=%s",
                video_id,
                exc_info=True,
            )
            return None

    # ── Internals ────────────────────────────────────────────────────────

    def _persist(self, metadata: VideoMetadata, directory: Path) -> None:
        path = directory / _METADATA_FILENAME
        path.write_text(
            metadata.model_dump_json(indent=2),
            encoding="utf-8",
        )
        logger.debug("Metadata persisted to %s", path)

    def _parse_raw(
        self,
        raw: dict[str, Any],
        video_id: str,
        filename: str,
        file_size: int,
    ) -> VideoMetadata:
        """Transform raw FFprobe JSON into a validated ``VideoMetadata``."""
        fmt = raw.get("format", {})

        format_details = FormatDetails(
            format_name=fmt.get("format_name"),
            format_long_name=fmt.get("format_long_name"),
            duration_seconds=_safe_float(fmt.get("duration")),
            size_bytes=_safe_int(fmt.get("size")),
            bit_rate=_safe_int(fmt.get("bit_rate")),
            nb_streams=_safe_int(fmt.get("nb_streams")),
        )

        video_streams: list[VideoStreamDetails] = []
        audio_streams: list[AudioStreamDetails] = []

        for stream in raw.get("streams", []):
            codec_type = stream.get("codec_type", "")
            if codec_type == "video":
                video_streams.append(_parse_video_stream(stream))
            elif codec_type == "audio":
                audio_streams.append(_parse_audio_stream(stream))

        # Convenience fields from the primary (first) streams.
        primary_video = video_streams[0] if video_streams else None
        primary_audio = audio_streams[0] if audio_streams else None

        # Best-available duration: prefer format-level, fall back to primary
        # video stream, then primary audio stream.
        duration = format_details.duration_seconds
        if duration is None and primary_video:
            duration = primary_video.duration_seconds
        if duration is None and primary_audio:
            duration = primary_audio.duration_seconds

        return VideoMetadata(
            video_id=video_id,
            filename=filename,
            file_size_bytes=file_size,
            format=format_details,
            video_streams=video_streams,
            audio_streams=audio_streams,
            duration_seconds=duration,
            video_codec=primary_video.codec_name if primary_video else None,
            audio_codec=primary_audio.codec_name if primary_audio else None,
            width=primary_video.width if primary_video else None,
            height=primary_video.height if primary_video else None,
            fps=primary_video.fps if primary_video else None,
            frame_count=primary_video.nb_frames if primary_video else None,
            has_video=len(video_streams) > 0,
            has_audio=len(audio_streams) > 0,
            extracted_at=datetime.now(timezone.utc),
        )
