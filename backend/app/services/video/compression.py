"""Local H.264/AAC video compression and output validation."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.integrations.media.ffmpeg import FFmpegAdapter
from app.integrations.media.ffprobe import FFprobeAdapter

logger = logging.getLogger(__name__) 


@dataclass(frozen=True)
class CompressionResult:
    """Outcome of compression, including the final path and measured metrics."""

    final_path: Path
    original_size: int
    final_size: int
    compression_duration_seconds: float
    compression_ratio: float
    status: str


class VideoCompressionService:
    """Compress one staged video and validate resolution, frame rate, streams and duration."""

    def __init__(
        self,
        settings: Settings,
        ffmpeg: FFmpegAdapter | None = None,
        ffprobe: FFprobeAdapter | None = None,
    ) -> None:
        self._settings = settings
        self._ffmpeg = ffmpeg or FFmpegAdapter(settings.ffmpeg_executable)
        self._ffprobe = ffprobe or FFprobeAdapter(settings.ffprobe_executable)

    async def compress(self, source: Path) -> CompressionResult:
        """Compress to MP4, validate it, and return it or the untouched source fallback."""
        started = time.monotonic()
        original_size = source.stat().st_size
        output = source.with_name("compressed.mp4")

        try:
            original_metadata = await self._ffprobe.inspect(source)
            await self._ffmpeg.compress(
                source,
                output,
                self._settings.video_compression_crf,
                self._settings.video_compression_preset,
                self._normalize_audio_bitrate(
                    self._settings.video_compression_audio_bitrate
                ),
            )

            if not output.exists() or output.stat().st_size == 0:
                raise RuntimeError("Compressed video output is missing or empty")

            compressed_metadata = await self._ffprobe.inspect(output)
            self._validate_output(original_metadata, compressed_metadata)

            compressed_size = output.stat().st_size
            elapsed = time.monotonic() - started
            ratio = compressed_size / original_size if original_size else 0.0

            if compressed_size >= original_size:
                fallback_crf = self._settings.video_compression_fallback_crf
                if (
                    fallback_crf is not None
                    and fallback_crf != self._settings.video_compression_crf
                ):
                    await self._ffmpeg.compress(
                        source,
                        output,
                        fallback_crf,
                        self._settings.video_compression_preset,
                        self._normalize_audio_bitrate(
                            self._settings.video_compression_audio_bitrate
                        ),
                    )

                    if not output.exists() or output.stat().st_size == 0:
                        raise RuntimeError("Fallback compressed video output is missing or empty")

                    fallback_metadata = await self._ffprobe.inspect(output)
                    self._validate_output(original_metadata, fallback_metadata)
                    fallback_size = output.stat().st_size

                    if fallback_size < original_size:
                        elapsed = time.monotonic() - started
                        fallback_ratio = fallback_size / original_size
                        logger.info(
                            "Video compressed with fallback CRF=%d original=%d compressed=%d duration=%.3fs ratio=%.3f",
                            fallback_crf,
                            original_size,
                            fallback_size,
                            elapsed,
                            fallback_ratio,
                        )
                        return CompressionResult(
                            final_path=output,
                            original_size=original_size,
                            final_size=fallback_size,
                            compression_duration_seconds=elapsed,
                            compression_ratio=fallback_ratio,
                            status="compressed",
                        )
                    compressed_size = fallback_size

                if self._settings.video_compression_keep_original_if_larger:
                    output.unlink(missing_ok=True)
                    logger.info(
                        "Compression fallback retained original size=%d compressed=%d duration=%.3fs ratio=%.3f",
                        original_size,
                        compressed_size,
                        elapsed,
                        ratio,
                    )
                    return CompressionResult(
                        final_path=source,
                        original_size=original_size,
                        final_size=original_size,
                        compression_duration_seconds=elapsed,
                        compression_ratio=1.0,
                        status="original-retained",
                    )

            logger.info(
                "Video compressed original=%d compressed=%d duration=%.3fs ratio=%.3f",
                original_size,
                compressed_size,
                elapsed,
                ratio,
            )
            return CompressionResult(
                final_path=output,
                original_size=original_size,
                final_size=compressed_size,
                compression_duration_seconds=elapsed,
                compression_ratio=ratio,
                status="compressed",
            )
        except Exception as exc:
            elapsed = time.monotonic() - started
            output.unlink(missing_ok=True)
            logger.warning(
                "Video compression failed; retaining original size=%d duration=%.3fs error_type=%s error=%s",
                original_size,
                elapsed,
                type(exc).__name__,
                str(exc) or repr(exc),
            )
            return CompressionResult(
                final_path=source,
                original_size=original_size,
                final_size=original_size,
                compression_duration_seconds=elapsed,
                compression_ratio=1.0,
                status="fallback-original",
            )

    def _validate_output(
        self,
        original_metadata: dict[str, Any],
        compressed_metadata: dict[str, Any],
    ) -> None:
        source_video = self._find_stream(original_metadata, "video")
        output_video = self._find_stream(compressed_metadata, "video")
        if source_video is None or output_video is None:
            raise RuntimeError("A video stream is unavailable before or after compression")

        source_width = int(source_video.get("width", 0))
        source_height = int(source_video.get("height", 0))
        output_width = int(output_video.get("width", 0))
        output_height = int(output_video.get("height", 0))
        if (source_width, source_height) != (output_width, output_height):
            raise RuntimeError(
                f"Resolution changed during compression: "
                f"{source_width}x{source_height} -> {output_width}x{output_height}"
            )

        source_fps = self._frame_rate(source_video)
        output_fps = self._frame_rate(output_video)
        if source_fps and output_fps and abs(source_fps - output_fps) > 0.01:
            raise RuntimeError(
                f"Frame rate changed during compression: {source_fps:.6f} -> {output_fps:.6f}"
            )

        source_duration = self._duration(original_metadata)
        output_duration = self._duration(compressed_metadata)
        if source_duration > 0 and output_duration > 0:
            tolerance = max(1.0, source_duration * 0.01)
            if abs(source_duration - output_duration) > tolerance:
                raise RuntimeError(
                    f"Duration changed during compression: {source_duration:.3f} -> {output_duration:.3f}"
                )

        source_format = str(original_metadata.get("format", {}).get("format_name", ""))
        output_format = str(compressed_metadata.get("format", {}).get("format_name", ""))
        if "mp4" not in output_format and "mov" not in output_format:
            raise RuntimeError(f"Compressed output is not MP4: {output_format or 'unknown'}")

        source_audio = self._find_stream(original_metadata, "audio")
        output_audio = self._find_stream(compressed_metadata, "audio")
        if source_audio is not None and output_audio is None:
            raise RuntimeError("Source audio stream was lost during compression")
        if output_audio is not None and output_audio.get("codec_name") != "aac":
            raise RuntimeError("Compressed audio stream is not AAC")

        if output_video.get("codec_name") != "h264":
            raise RuntimeError("Compressed video stream is not H.264")

        # Source format is only referenced here to keep validation evidence explicit.
        if not source_format:
            raise RuntimeError("Source format metadata is unavailable")

    @staticmethod
    def _find_stream(metadata: dict[str, Any], codec_type: str) -> dict[str, Any] | None:
        for stream in metadata.get("streams", []):
            if stream.get("codec_type") == codec_type:
                return stream
        return None

    @staticmethod
    def _frame_rate(stream: dict[str, Any]) -> float:
        value = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
        if not value or value == "0/0":
            return 0.0
        try:
            return float(Fraction(str(value)))
        except (ValueError, ZeroDivisionError):
            return 0.0

    @staticmethod
    def _normalize_audio_bitrate(value: str) -> str:
        value = value.strip().lower()
        if value.isdigit():
            return f"{value}k"
        return value

    @staticmethod
    def _duration(metadata: dict[str, Any]) -> float:
        format_duration = metadata.get("format", {}).get("duration")
        if format_duration:
            try:
                return float(format_duration)
            except (TypeError, ValueError):
                pass
        durations = [
            float(stream["duration"])
            for stream in metadata.get("streams", [])
            if stream.get("duration")
            and str(stream["duration"]).replace(".", "", 1).isdigit()
        ]
        return max(durations, default=0.0)
