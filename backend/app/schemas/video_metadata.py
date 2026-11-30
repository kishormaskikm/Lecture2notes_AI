"""Pydantic schemas for structured video metadata extracted by FFprobe."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class VideoStreamDetails(BaseModel):
    """Metadata for a single video stream."""

    index: int = Field(description="Stream index in the container.")
    codec_name: str | None = Field(default=None, description="Short codec name, e.g. 'h264'.")
    codec_long_name: str | None = Field(default=None, description="Human-readable codec name.")
    profile: str | None = Field(default=None, description="Codec profile, e.g. 'High'.")
    width: int | None = Field(default=None, description="Frame width in pixels.")
    height: int | None = Field(default=None, description="Frame height in pixels.")
    display_aspect_ratio: str | None = Field(default=None, description="Display aspect ratio, e.g. '16:9'.")
    pix_fmt: str | None = Field(default=None, description="Pixel format, e.g. 'yuv420p'.")
    avg_frame_rate: str | None = Field(default=None, description="Average frame rate as a rational string, e.g. '30/1'.")
    r_frame_rate: str | None = Field(default=None, description="Real base frame rate, e.g. '30/1'.")
    fps: float | None = Field(default=None, description="Parsed average frames per second.")
    nb_frames: int | None = Field(default=None, description="Total frame count reported by the container.")
    duration_seconds: float | None = Field(default=None, description="Stream duration in seconds.")
    bit_rate: int | None = Field(default=None, description="Stream bit rate in bits/s.")
    level: int | None = Field(default=None, description="Codec level.")


class AudioStreamDetails(BaseModel):
    """Metadata for a single audio stream."""

    index: int = Field(description="Stream index in the container.")
    codec_name: str | None = Field(default=None, description="Short codec name, e.g. 'aac'.")
    codec_long_name: str | None = Field(default=None, description="Human-readable codec name.")
    profile: str | None = Field(default=None, description="Codec profile, e.g. 'LC'.")
    sample_rate: int | None = Field(default=None, description="Sample rate in Hz.")
    channels: int | None = Field(default=None, description="Number of audio channels.")
    channel_layout: str | None = Field(default=None, description="Channel layout, e.g. 'stereo'.")
    bit_rate: int | None = Field(default=None, description="Stream bit rate in bits/s.")
    duration_seconds: float | None = Field(default=None, description="Stream duration in seconds.")


class FormatDetails(BaseModel):
    """Container / format-level metadata."""

    format_name: str | None = Field(default=None, description="Comma-separated container format names.")
    format_long_name: str | None = Field(default=None, description="Human-readable format name.")
    duration_seconds: float | None = Field(default=None, description="Container duration in seconds.")
    size_bytes: int | None = Field(default=None, description="File size reported by FFprobe.")
    bit_rate: int | None = Field(default=None, description="Overall bit rate in bits/s.")
    nb_streams: int | None = Field(default=None, description="Total number of streams in the container.")


class VideoMetadata(BaseModel):
    """Complete structured metadata for an uploaded video.

    Contains format-level data, per-stream details, and convenience
    fields pulled from the primary video and audio streams.
    """

    video_id: str = Field(description="Unique identifier of the uploaded video.")
    filename: str = Field(description="Original sanitised filename.")
    file_size_bytes: int = Field(description="Actual file size on disk in bytes.")

    # Format-level
    format: FormatDetails

    # Per-stream details
    video_streams: list[VideoStreamDetails] = Field(default_factory=list)
    audio_streams: list[AudioStreamDetails] = Field(default_factory=list)

    # ── Convenience top-level fields from primary streams ────────────────
    duration_seconds: float | None = Field(
        default=None,
        description="Best-available duration in seconds (format-level, then primary stream).",
    )
    video_codec: str | None = Field(default=None, description="Primary video codec name.")
    audio_codec: str | None = Field(default=None, description="Primary audio codec name.")
    width: int | None = Field(default=None, description="Primary video width in pixels.")
    height: int | None = Field(default=None, description="Primary video height in pixels.")
    fps: float | None = Field(default=None, description="Primary video FPS.")
    frame_count: int | None = Field(default=None, description="Total frame count, if reported by the container.")
    has_video: bool = Field(default=False, description="Whether the file contains at least one video stream.")
    has_audio: bool = Field(default=False, description="Whether the file contains at least one audio stream.")

    extracted_at: datetime = Field(description="UTC timestamp when metadata was extracted.")
