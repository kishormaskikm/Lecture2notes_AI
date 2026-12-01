"""Unit tests for Phase 7 dHash frame selection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import get_settings
from app.domain.exceptions import FrameSelectionError, NotFoundError
from app.services.video.frame_selection import FrameSelectionService

VIDEO_ID = "7" * 32


@pytest.fixture
def selection_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("FRAME_SIMILARITY_THRESHOLD", "8")
    monkeypatch.setenv("FRAME_HASH_ALGORITHM", "dhash")
    monkeypatch.setenv("FRAME_MAX_SELECTED", "0")
    get_settings.cache_clear()

    directory = tmp_path / "uploads" / VIDEO_ID
    frames_directory = directory / "frames"
    frames_directory.mkdir(parents=True)

    yield directory, get_settings()
    get_settings.cache_clear()


def write_frame_index(directory: Path, names: list[str]) -> None:
    frames = []
    for index, name in enumerate(names, start=1):
        frames.append({
            "video_id": VIDEO_ID,
            "frame_id": f"F-{index:06d}",
            "frame_index": index,
            "timestamp_seconds": float(index * 5),
            "timestamp_formatted": f"00:00:{index * 5:02d}",
            "file_path": f"frames/{name}",
            "width": 64,
            "height": 64,
        })
    payload = {
        "video_id": VIDEO_ID,
        "interval_seconds": 5.0,
        "output_format": "jpg",
        "frames": frames,
    }
    (directory / "frames" / "frames_metadata.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


@pytest.mark.asyncio
async def test_identical_frames_are_deduplicated(selection_environment: tuple[Path, object]) -> None:
    directory, settings = selection_environment
    for name in ("one.jpg", "two.jpg"):
        Image.new("RGB", (64, 64), color=(120, 120, 120)).save(directory / "frames" / name)
    write_frame_index(directory, ["one.jpg", "two.jpg"])

    result = await FrameSelectionService(settings).select(VIDEO_ID)

    assert result.status == "completed"
    assert result.total_extracted_frames == 2
    assert result.total_selected_frames == 1
    assert result.total_skipped_frames == 1


@pytest.mark.asyncio
async def test_visually_different_frames_are_retained(selection_environment: tuple[Path, object]) -> None:
    directory, settings = selection_environment
    Image.new("RGB", (64, 64), color=(0, 0, 0)).save(directory / "frames" / "one.jpg")
    Image.new("L", (64, 64), color=255).save(directory / "frames" / "two.jpg")
    write_frame_index(directory, ["one.jpg", "two.jpg"])

    result = await FrameSelectionService(settings).select(VIDEO_ID, threshold=8)

    assert result.total_selected_frames == 2
    index = FrameSelectionService(settings).load_index(VIDEO_ID)
    assert index is not None
    assert index.frames[0].selection_reason == "initial frame"
    assert index.frames[1].selection_reason == "significant visual change"


@pytest.mark.asyncio
async def test_corrupt_and_missing_frames_are_skipped(selection_environment: tuple[Path, object]) -> None:
    directory, settings = selection_environment
    (directory / "frames" / "corrupt.jpg").write_bytes(b"not an image")
    write_frame_index(directory, ["corrupt.jpg", "missing.jpg"])

    result = await FrameSelectionService(settings).select(VIDEO_ID)

    assert result.status == "completed"
    assert result.total_extracted_frames == 2
    assert result.total_selected_frames == 0
    assert result.total_skipped_frames == 2


@pytest.mark.asyncio
async def test_max_selected_limit_is_applied(selection_environment: tuple[Path, object]) -> None:
    directory, settings = selection_environment
    for index, name in enumerate(("one.jpg", "two.jpg", "three.jpg"), start=1):
        Image.new("RGB", (64, 64), color=(index * 80, 0, 0)).save(directory / "frames" / name)
    write_frame_index(directory, ["one.jpg", "two.jpg", "three.jpg"])

    result = await FrameSelectionService(settings).select(VIDEO_ID, threshold=0, max_selected=2)

    assert result.total_selected_frames == 2
    assert result.total_skipped_frames == 1


@pytest.mark.asyncio
async def test_missing_phase6_metadata_returns_not_found(selection_environment: tuple[Path, object]) -> None:
    _, settings = selection_environment

    with pytest.raises(NotFoundError, match="frame metadata"):
        await FrameSelectionService(settings).select(VIDEO_ID)


@pytest.mark.asyncio
async def test_invalid_hash_algorithm_is_rejected(selection_environment: tuple[Path, object]) -> None:
    _, settings = selection_environment

    with pytest.raises(FrameSelectionError, match="dhash"):
        await FrameSelectionService(settings).select(VIDEO_ID, hash_algorithm="phash")


@pytest.mark.asyncio
async def test_retry_recomputes_selection_metadata(selection_environment: tuple[Path, object]) -> None:
    directory, settings = selection_environment
    Image.new("RGB", (64, 64), color=(100, 100, 100)).save(directory / "frames" / "one.jpg")
    write_frame_index(directory, ["one.jpg"])
    service = FrameSelectionService(settings)

    first = await service.select(VIDEO_ID)
    second = await service.select(VIDEO_ID, retry=True)

    assert first.status == "completed"
    assert second.status == "completed"
    assert service.load_index(VIDEO_ID) is not None
