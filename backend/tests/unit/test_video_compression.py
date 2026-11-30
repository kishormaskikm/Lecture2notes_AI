"""Unit tests for local video compression success and fallback behavior."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services.video.compression import VideoCompressionService


class FakeFFprobe:
    def __init__(self, source_width: int = 1920, output_width: int = 1920) -> None:
        self.source_width = source_width
        self.output_width = output_width

    async def inspect(self, path: Path) -> dict:
        is_output = path.name == "compressed.mp4"
        width = self.output_width if is_output else self.source_width
        return {
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2", "duration": "10.0"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": width,
                    "height": 1080,
                    "avg_frame_rate": "30/1",
                    "duration": "10.0",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "duration": "10.0",
                },
            ],
        }


class FakeFFmpeg:
    def __init__(self, output_size: int = 60) -> None:
        self.output_size = output_size

    async def compress(
        self,
        source: Path,
        destination: Path,
        crf: int,
        preset: str,
        audio_bitrate: str,
    ) -> None:
        destination.write_bytes(b"x" * self.output_size)


@pytest.fixture(autouse=True)
def clear_settings() -> None:
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_compression_success(tmp_path: Path) -> None:
    source = tmp_path / "lecture.part"
    source.write_bytes(b"x" * 100)

    result = await VideoCompressionService(
        get_settings(),
        ffmpeg=FakeFFmpeg(output_size=60),
        ffprobe=FakeFFprobe(),
    ).compress(source)

    assert result.status == "compressed"
    assert result.final_path == tmp_path / "compressed.mp4"
    assert result.original_size == 100
    assert result.final_size == 60
    assert result.compression_ratio == 0.6


@pytest.mark.asyncio
async def test_compression_uses_fallback_crf_when_primary_is_larger(tmp_path: Path) -> None:
    source = tmp_path / "lecture.part"
    source.write_bytes(b"x" * 100)

    class FallbackFFmpeg:
        def __init__(self) -> None:
            self.calls = 0

        async def compress(
            self,
            source: Path,
            destination: Path,
            crf: int,
            preset: str,
            audio_bitrate: str,
        ) -> None:
            self.calls += 1
            destination.write_bytes(b"x" * (120 if self.calls == 1 else 80))

    encoder = FallbackFFmpeg()
    result = await VideoCompressionService(
        get_settings(),
        ffmpeg=encoder,
        ffprobe=FakeFFprobe(),
    ).compress(source)

    assert result.status == "compressed"
    assert result.final_path == tmp_path / "compressed.mp4"
    assert result.final_size == 80
    assert encoder.calls == 2


@pytest.mark.asyncio
async def test_compression_keeps_original_when_output_is_larger(tmp_path: Path) -> None:
    source = tmp_path / "lecture.part"
    source.write_bytes(b"x" * 100)

    result = await VideoCompressionService(
        get_settings(),
        ffmpeg=FakeFFmpeg(output_size=120),
        ffprobe=FakeFFprobe(),
    ).compress(source)

    assert result.status == "original-retained"
    assert result.final_path == source
    assert not (tmp_path / "compressed.mp4").exists()


@pytest.mark.asyncio
async def test_compression_validation_rejects_resolution_change(tmp_path: Path) -> None:
    source = tmp_path / "lecture.part"
    source.write_bytes(b"x" * 100)

    result = await VideoCompressionService(
        get_settings(),
        ffmpeg=FakeFFmpeg(output_size=60),
        ffprobe=FakeFFprobe(source_width=1920, output_width=1280),
    ).compress(source)

    assert result.status == "fallback-original"
    assert result.final_path == source
    assert not (tmp_path / "compressed.mp4").exists()


class FailingFFmpeg:
    async def compress(
        self,
        source: Path,
        destination: Path,
        crf: int,
        preset: str,
        audio_bitrate: str,
    ) -> None:
        raise RuntimeError("encoder unavailable")


@pytest.mark.asyncio
async def test_compression_failure_keeps_original(tmp_path: Path) -> None:
    source = tmp_path / "lecture.part"
    source.write_bytes(b"x" * 100)

    result = await VideoCompressionService(
        get_settings(),
        ffmpeg=FailingFFmpeg(),
        ffprobe=FakeFFprobe(),
    ).compress(source)

    assert result.status == "fallback-original"
    assert result.final_path == source
    assert source.read_bytes() == b"x" * 100
