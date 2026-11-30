"""Unit tests for the VideoMetadataService extraction and persistence logic."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.core.config import get_settings
from app.schemas.video_metadata import VideoMetadata
from app.services.video.metadata import (
    VideoMetadataService,
    _parse_frame_rate,
    _safe_float,
    _safe_int,
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _full_ffprobe_output() -> dict[str, Any]:
    """Realistic FFprobe JSON for a 1080p H.264/AAC MP4."""
    return {
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "format_long_name": "QuickTime / MOV",
            "duration": "120.500",
            "size": "50000000",
            "bit_rate": "3320000",
            "nb_streams": "2",
        },
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "h264",
                "codec_long_name": "H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10",
                "profile": "High",
                "width": 1920,
                "height": 1080,
                "display_aspect_ratio": "16:9",
                "pix_fmt": "yuv420p",
                "avg_frame_rate": "30/1",
                "r_frame_rate": "30/1",
                "nb_frames": "3615",
                "duration": "120.500",
                "bit_rate": "3000000",
                "level": 41,
            },
            {
                "index": 1,
                "codec_type": "audio",
                "codec_name": "aac",
                "codec_long_name": "AAC (Advanced Audio Coding)",
                "profile": "LC",
                "sample_rate": "44100",
                "channels": 2,
                "channel_layout": "stereo",
                "bit_rate": "128000",
                "duration": "120.500",
            },
        ],
    }


def _video_only_ffprobe_output() -> dict[str, Any]:
    """FFprobe JSON for a video with no audio stream."""
    return {
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "format_long_name": "QuickTime / MOV",
            "duration": "60.0",
            "size": "10000000",
            "bit_rate": "1333333",
            "nb_streams": "1",
        },
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1280,
                "height": 720,
                "avg_frame_rate": "24000/1001",
                "nb_frames": "1440",
                "duration": "60.0",
            },
        ],
    }


def _empty_streams_output() -> dict[str, Any]:
    """FFprobe JSON for a container with no streams."""
    return {
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "duration": "0",
            "nb_streams": "0",
        },
        "streams": [],
    }


def _malformed_values_output() -> dict[str, Any]:
    """FFprobe JSON with unparseable / edge-case values."""
    return {
        "format": {
            "format_name": "matroska,webm",
            "duration": "not_a_number",
            "size": "abc",
            "bit_rate": "",
            "nb_streams": "1",
        },
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "vp9",
                "width": -1,
                "height": "nope",
                "avg_frame_rate": "0/0",
                "r_frame_rate": "garbage",
                "nb_frames": "N/A",
                "duration": "",
                "bit_rate": None,
                "profile": "unknown",
            },
        ],
    }


class FakeFFprobe:
    """Test double that returns a canned FFprobe result or raises."""

    def __init__(
        self,
        result: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._result = result
        self._error = error

    async def inspect(self, path: Path) -> dict[str, Any]:
        if self._error:
            raise self._error
        assert self._result is not None
        return self._result


# ── Safe parser unit tests ──────────────────────────────────────────────────

class TestSafeParsers:
    def test_safe_int_valid(self) -> None:
        assert _safe_int("42") == 42
        assert _safe_int(0) == 0

    def test_safe_int_invalid(self) -> None:
        assert _safe_int(None) is None
        assert _safe_int("abc") is None
        assert _safe_int(-5) is None

    def test_safe_float_valid(self) -> None:
        assert _safe_float("3.14") == pytest.approx(3.14)
        assert _safe_float(0) == 0.0

    def test_safe_float_invalid(self) -> None:
        assert _safe_float(None) is None
        assert _safe_float("nope") is None
        assert _safe_float(-1.0) is None

    def test_parse_frame_rate_rational(self) -> None:
        assert _parse_frame_rate("30/1") == pytest.approx(30.0)
        assert _parse_frame_rate("24000/1001") == pytest.approx(23.976, abs=0.01)

    def test_parse_frame_rate_invalid(self) -> None:
        assert _parse_frame_rate("0/0") is None
        assert _parse_frame_rate("") is None
        assert _parse_frame_rate(None) is None
        assert _parse_frame_rate("garbage") is None


# ── Extraction tests ────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _clear_settings() -> None:
    get_settings.cache_clear()


def _make_video_file(tmp_path: Path) -> Path:
    """Create a minimal dummy file to satisfy the is_file() check."""
    video_dir = tmp_path / "uploads" / ("deadbeef" * 4)
    video_dir.mkdir(parents=True)
    vid = "deadbeef" * 4
    video_file = video_dir / f"{vid}.mp4"
    video_file.write_bytes(b"\x00" * 64)
    return video_file


@pytest.mark.asyncio
async def test_extract_full_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Full FFprobe output should produce a complete VideoMetadata."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)
    video_id = "deadbeef" * 4

    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_full_ffprobe_output()))
    metadata = await svc.extract(video_file, video_id, "lecture.mp4")

    assert metadata.video_id == video_id
    assert metadata.filename == "lecture.mp4"
    assert metadata.file_size_bytes == 64
    assert metadata.duration_seconds == pytest.approx(120.5)
    assert metadata.video_codec == "h264"
    assert metadata.audio_codec == "aac"
    assert metadata.width == 1920
    assert metadata.height == 1080
    assert metadata.fps == pytest.approx(30.0)
    assert metadata.frame_count == 3615
    assert metadata.has_video is True
    assert metadata.has_audio is True

    assert metadata.format.format_name == "mov,mp4,m4a,3gp,3g2,mj2"
    assert metadata.format.nb_streams == 2

    assert len(metadata.video_streams) == 1
    assert metadata.video_streams[0].profile == "High"
    assert metadata.video_streams[0].pix_fmt == "yuv420p"
    assert metadata.video_streams[0].display_aspect_ratio == "16:9"

    assert len(metadata.audio_streams) == 1
    assert metadata.audio_streams[0].sample_rate == 44100
    assert metadata.audio_streams[0].channels == 2
    assert metadata.audio_streams[0].channel_layout == "stereo"


@pytest.mark.asyncio
async def test_extract_video_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A video without audio should still parse correctly."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)
    video_id = "deadbeef" * 4

    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_video_only_ffprobe_output()))
    metadata = await svc.extract(video_file, video_id, "silent.mp4")

    assert metadata.has_video is True
    assert metadata.has_audio is False
    assert metadata.audio_codec is None
    assert len(metadata.audio_streams) == 0
    assert metadata.width == 1280
    assert metadata.height == 720
    assert metadata.fps == pytest.approx(23.976, abs=0.01)


@pytest.mark.asyncio
async def test_extract_no_streams(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file with no streams should produce a valid but empty metadata object."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)
    video_id = "deadbeef" * 4

    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_empty_streams_output()))
    metadata = await svc.extract(video_file, video_id, "empty.mp4")

    assert metadata.has_video is False
    assert metadata.has_audio is False
    assert metadata.video_codec is None
    assert metadata.audio_codec is None
    assert metadata.width is None
    assert metadata.height is None


@pytest.mark.asyncio
async def test_extract_malformed_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unparseable values should be handled gracefully, not raise."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)
    video_id = "deadbeef" * 4

    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_malformed_values_output()))
    metadata = await svc.extract(video_file, video_id, "odd.mkv")

    assert metadata.has_video is True
    assert metadata.video_codec == "vp9"
    # Malformed width/height/fps should be None
    assert metadata.width is None
    assert metadata.height is None
    assert metadata.fps is None
    assert metadata.frame_count is None
    assert metadata.duration_seconds is None
    # Profile "unknown" should be treated as None
    assert metadata.video_streams[0].profile is None


@pytest.mark.asyncio
async def test_extract_ffprobe_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A RuntimeError from FFprobe should propagate cleanly."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)

    svc = VideoMetadataService(
        get_settings(),
        ffprobe=FakeFFprobe(error=RuntimeError("ffprobe not found")),
    )
    with pytest.raises(RuntimeError, match="ffprobe not found"):
        await svc.extract(video_file, "deadbeef" * 4, "lecture.mp4")


@pytest.mark.asyncio
async def test_extract_file_not_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Extracting from a nonexistent path should raise ValidationError."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    missing = tmp_path / "no_such_file.mp4"

    from app.domain.exceptions import ValidationError
    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_full_ffprobe_output()))
    with pytest.raises(ValidationError, match="not found"):
        await svc.extract(missing, "deadbeef" * 4, "gone.mp4")


# ── Persistence tests ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_extract_and_persist_writes_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """extract_and_persist should create source_metadata.json beside the video."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)
    video_id = "deadbeef" * 4

    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_full_ffprobe_output()))
    metadata = await svc.extract_and_persist(video_file, video_id, "lecture.mp4")

    metadata_path = video_file.parent / "source_metadata.json"
    assert metadata_path.is_file()

    persisted = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert persisted["video_id"] == video_id
    assert persisted["duration_seconds"] == pytest.approx(120.5)


@pytest.mark.asyncio
async def test_load_returns_persisted_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """load() should return metadata from a previously persisted JSON file."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_file = _make_video_file(tmp_path)
    video_id = "deadbeef" * 4

    svc = VideoMetadataService(get_settings(), ffprobe=FakeFFprobe(_full_ffprobe_output()))
    original = await svc.extract_and_persist(video_file, video_id, "lecture.mp4")

    loaded = svc.load(video_id)
    assert loaded is not None
    assert loaded.video_id == original.video_id
    assert loaded.duration_seconds == original.duration_seconds
    assert loaded.width == original.width


def test_load_returns_none_when_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """load() should return None for a nonexistent video_id."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    svc = VideoMetadataService(get_settings())
    assert svc.load("0000000000000000" * 2) is None
