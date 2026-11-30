"""Unit tests for Phase 6 frame extraction service."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app.core.config import get_settings
from app.domain.exceptions import FrameExtractionError, ValidationError
from app.services.video.frames import FrameExtractionService

VIDEO_ID = "f" * 32


class FakeFFmpeg:
    def __init__(self, fail: bool = False, frame_count: int = 3) -> None:
        self.fail = fail
        self.frame_count = frame_count

    async def extract_frames(
        self,
        source: Path,
        output_directory: Path,
        interval_seconds: float,
        output_format: str,
        jpeg_quality: int,
    ) -> None:
        if self.fail:
            raise RuntimeError("decoder failure")
        suffix = ".jpg" if output_format in {"jpg", "jpeg"} else ".png"
        for index in range(1, self.frame_count + 1):
            Image.new("RGB", (1920, 1080), color=(index * 40, 80, 120)).save(
                output_directory / f"frame_{index:06d}{suffix}",
                quality=90,
            )


@pytest.fixture
def frame_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("FRAME_EXTRACTION_INTERVAL_SECONDS", "5")
    get_settings.cache_clear()
    directory = tmp_path / "uploads" / VIDEO_ID
    directory.mkdir(parents=True)
    (directory / f"{VIDEO_ID}.mp4").write_bytes(b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00")
    yield directory, get_settings()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_extracts_frames_with_metadata_and_relative_paths(frame_environment: tuple[Path, object]) -> None:
    directory, settings = frame_environment
    service = FrameExtractionService(settings, ffmpeg=FakeFFmpeg())

    status = await service.extract(VIDEO_ID)

    assert status.status == "completed"
    assert status.total_frames == 3
    index = service.load_index(VIDEO_ID)
    assert index is not None
    assert len(index.frames) == 3
    assert index.frames[0].frame_id == "F-000001"
    assert index.frames[0].timestamp_seconds == 5.0
    assert index.frames[0].timestamp_formatted == "00:00:05"
    assert index.frames[0].file_path.endswith("frame_000001_00-00-05.jpg")
    assert index.frames[0].width == 1920
    assert index.frames[0].height == 1080
    assert (directory / index.frames[0].file_path).is_file()


@pytest.mark.asyncio
async def test_completed_scan_is_not_duplicate_unless_retry(frame_environment: tuple[Path, object]) -> None:
    _, settings = frame_environment
    ffmpeg = FakeFFmpeg(frame_count=2)
    service = FrameExtractionService(settings, ffmpeg=ffmpeg)

    first = await service.extract(VIDEO_ID)
    second = await service.extract(VIDEO_ID)

    assert first.status == "completed"
    assert second.status == "completed"
    assert second.total_frames == 2

    retried = await service.extract(VIDEO_ID, retry=True)
    assert retried.status == "completed"


@pytest.mark.asyncio
async def test_interval_change_reextracts_completed_scan(frame_environment: tuple[Path, object]) -> None:
    _, settings = frame_environment
    service = FrameExtractionService(settings, ffmpeg=FakeFFmpeg(frame_count=2))

    await service.extract(VIDEO_ID, interval_seconds=5)
    status = await service.extract(VIDEO_ID, interval_seconds=10)

    assert status.interval_seconds == 10
    assert status.total_frames == 2


@pytest.mark.asyncio
async def test_invalid_interval_is_rejected(frame_environment: tuple[Path, object]) -> None:
    _, settings = frame_environment
    service = FrameExtractionService(settings, ffmpeg=FakeFFmpeg())

    with pytest.raises(ValidationError, match="greater than zero"):
        await service.extract(VIDEO_ID, interval_seconds=0)


@pytest.mark.asyncio
async def test_missing_video_is_rejected(frame_environment: tuple[Path, object]) -> None:
    _, settings = frame_environment
    service = FrameExtractionService(settings, ffmpeg=FakeFFmpeg())

    with pytest.raises(Exception, match="not found"):
        await service.extract("a" * 32)


@pytest.mark.asyncio
async def test_extraction_failure_is_persisted_and_preserves_existing_frames(frame_environment: tuple[Path, object]) -> None:
    directory, settings = frame_environment
    service = FrameExtractionService(settings, ffmpeg=FakeFFmpeg())
    await service.extract(VIDEO_ID)

    failing = FrameExtractionService(settings, ffmpeg=FakeFFmpeg(fail=True))
    with pytest.raises(FrameExtractionError, match="decoder failure"):
        await failing.extract(VIDEO_ID, retry=True)

    status = failing.load_status(VIDEO_ID)
    assert status is not None
    assert status.status == "failed"
    assert status.error == "decoder failure"
    assert (directory / "frames" / "frame_000001_00-00-05.jpg").is_file()
