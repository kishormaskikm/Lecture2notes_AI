"""Unit tests for secure Phase 10.3 image resolution."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from app.core.config import get_settings
from app.schemas.openai_phase10 import (
    Phase10ImageManifest,
    Phase10ImageManifestEntry,
    Phase10InputChunk,
    Phase10InputValidation,
    Phase10ImageReference,
    Phase10VisualEvidence,
)
from app.services.image_resolver import Phase10ImageResolver

VIDEO_ID = "1" * 32


@pytest.fixture
def resolver_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    video_directory = tmp_path / "uploads" / VIDEO_ID
    (video_directory / "frames").mkdir(parents=True)
    yield video_directory, get_settings()
    get_settings.cache_clear()


def make_input(chunks: list[dict], manifest_entries: list[dict]) -> Phase10InputValidation:
    from app.schemas.openai_phase10 import Phase10TranscriptSegment

    validated_chunks = []
    for raw_chunk in chunks:
        visual = []
        for raw_frame in raw_chunk["frames"]:
            visual.append(Phase10VisualEvidence(
                frame_id=raw_frame["frame_id"],
                timestamp=raw_frame["timestamp"],
                ocr_text=raw_frame.get("ocr_text", ""),
                image=Phase10ImageReference(
                    available=raw_frame["available"],
                    relative_path=raw_frame.get("relative_path"),
                ),
            ))
        validated_chunks.append(Phase10InputChunk(
            video_id=VIDEO_ID,
            chunk_id=raw_chunk["chunk_id"],
            time_range=raw_chunk["time_range"],
            transcript=[Phase10TranscriptSegment(start="00:00:00", end="00:00:01", text="test")],
            visual_evidence=visual,
        ))

    manifest = Phase10ImageManifest(
        video_id=VIDEO_ID,
        images=[Phase10ImageManifestEntry(**entry) for entry in manifest_entries],
    )
    return Phase10InputValidation(
        video_id=VIDEO_ID,
        chunk_count=len(validated_chunks),
        total_frames=sum(len(chunk.visual_evidence) for chunk in validated_chunks),
        chunks=validated_chunks,
        manifest=manifest,
    )


def test_valid_jpeg_resolution(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    Image.new("RGB", (1920, 1080), "white").save(video_directory / "frames" / "one.jpg")
    validated = make_input([{
        "chunk_id": "CHUNK-000001",
        "time_range": "00:00:00 - 00:05:00",
        "frames": [{"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
                    "relative_path": "frames/one.jpg"}],
    }], [{"frame_id": "F-000001", "timestamp": "00:00:30",
          "relative_path": "frames/one.jpg", "available": True}])

    result = Phase10ImageResolver(settings).resolve(validated)

    assert result.successfully_resolved == 1
    outcome = result.chunks[0].images[0]
    assert outcome.validation_status == "resolved"
    assert outcome.image_format == "jpeg"
    assert outcome.width == 1920
    assert outcome.height == 1080
    assert outcome.file_size_bytes is not None


def test_missing_image(resolver_environment: tuple[Path, object]) -> None:
    _, settings = resolver_environment
    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00",
        "frames": [{"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
                    "relative_path": "frames/missing.jpg"}],
    }], [{"frame_id": "F-000001", "timestamp": "00:00:30",
          "relative_path": "frames/missing.jpg", "available": True}])

    result = Phase10ImageResolver(settings).resolve(validated)
    outcome = result.chunks[0].images[0]

    assert outcome.validation_status == "missing"
    assert outcome.warning_code == "IMAGE_NOT_FOUND"


def test_empty_image(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    (video_directory / "frames" / "empty.jpg").write_bytes(b"")
    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00",
        "frames": [{"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
                    "relative_path": "frames/empty.jpg"}],
    }], [{"frame_id": "F-000001", "timestamp": "00:00:30",
          "relative_path": "frames/empty.jpg", "available": True}])

    outcome = Phase10ImageResolver(settings).resolve(validated).chunks[0].images[0]
    assert outcome.validation_status == "empty"
    assert outcome.warning_code == "IMAGE_EMPTY"


def test_corrupted_and_unsupported_formats(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    (video_directory / "frames" / "corrupt.jpg").write_bytes(b"not a jpeg")
    (video_directory / "frames" / "text.txt").write_text("text", encoding="utf-8")
    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00",
        "frames": [
            {"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
             "relative_path": "frames/corrupt.jpg"},
            {"frame_id": "F-000002", "timestamp": "00:01:30", "available": True,
             "relative_path": "frames/text.txt"},
        ],
    }], [
        {"frame_id": "F-000001", "timestamp": "00:00:30", "relative_path": "frames/corrupt.jpg", "available": True},
        {"frame_id": "F-000002", "timestamp": "00:01:30", "relative_path": "frames/text.txt", "available": True},
    ])

    result = Phase10ImageResolver(settings).resolve(validated)
    outcomes = result.chunks[0].images

    assert outcomes[0].validation_status == "corrupted"
    assert outcomes[0].warning_code == "IMAGE_CORRUPTED"
    assert outcomes[1].validation_status == "unsupported"
    assert outcomes[1].warning_code == "IMAGE_FORMAT_UNSUPPORTED"


@pytest.mark.parametrize("unsafe_path", [
    "../../outside.jpg",
    "C:/outside.jpg",
    "/outside.jpg",
])
def test_unsafe_paths_are_rejected(resolver_environment: tuple[Path, object], unsafe_path: str) -> None:
    _, settings = resolver_environment
    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00",
        "frames": [{"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
                    "relative_path": unsafe_path}],
    }], [{"frame_id": "F-000001", "timestamp": "00:00:30",
          "relative_path": unsafe_path, "available": True}])

    outcome = Phase10ImageResolver(settings).resolve(validated).chunks[0].images[0]
    assert outcome.validation_status == "unsafe"
    assert outcome.warning_code == "IMAGE_PATH_UNSAFE"


@pytest.mark.skipif(os.name != "nt", reason="Windows symbolic link test")
def test_symlink_escape_is_rejected(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    outside = video_directory.parent / "outside.jpg"
    Image.new("RGB", (32, 32), "blue").save(outside)
    link = video_directory / "frames" / "link.jpg"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Symbolic link creation is not permitted")

    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00",
        "frames": [{"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
                    "relative_path": "frames/link.jpg"}],
    }], [{"frame_id": "F-000001", "timestamp": "00:00:30",
          "relative_path": "frames/link.jpg", "available": True}])

    outcome = Phase10ImageResolver(settings).resolve(validated).chunks[0].images[0]
    assert outcome.validation_status == "unsafe"


def test_duplicate_frames_and_chronological_order(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    for name in ("one.jpg", "two.jpg"):
        Image.new("RGB", (32, 32), "white").save(video_directory / "frames" / name)

    validated = make_input([
        {"chunk_id": "CHUNK-000002", "time_range": "00:05:00 - 00:10:00", "frames": [
            {"frame_id": "F-000002", "timestamp": "00:06:00", "available": True,
             "relative_path": "frames/two.jpg"},
        ]},
        {"chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00", "frames": [
            {"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
             "relative_path": "frames/one.jpg"},
            {"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
             "relative_path": "frames/one.jpg"},
        ]},
    ], [
        {"frame_id": "F-000002", "timestamp": "00:06:00", "relative_path": "frames/two.jpg", "available": True},
        {"frame_id": "F-000001", "timestamp": "00:00:30", "relative_path": "frames/one.jpg", "available": True},
    ])

    result = Phase10ImageResolver(settings).resolve(validated)

    assert [chunk.chunk_id for chunk in result.chunks] == ["CHUNK-000001", "CHUNK-000002"]
    assert len(result.chunks[0].images) == 1


def test_real_phase91_manifest_resolves(resolver_environment: tuple[Path, object]) -> None:
    import asyncio

    from app.services.openai_input import Phase10InputValidator

    settings = get_settings()
    settings.upload_directory = str(
        Path(__file__).resolve().parents[2] / "Lecture2Notes_Output" / "uploads"
    )
    video_id = "12da828bc60e4d8fb9c9ed54320e2b53"

    validated = asyncio.run(Phase10InputValidator(settings).validate(video_id))
    result = Phase10ImageResolver(settings).resolve(validated)

    assert result.schema_version == "10.3"
    assert result.successfully_resolved == 21
    assert result.missing == 0
    assert result.invalid == 0


def test_resolve_single_chunk(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    Image.new("RGB", (32, 32), "white").save(video_directory / "frames" / "one.jpg")
    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00",
        "frames": [{"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
                    "relative_path": "frames/one.jpg"}],
    }], [{"frame_id": "F-000001", "timestamp": "00:00:30",
          "relative_path": "frames/one.jpg", "available": True}])

    chunk = Phase10ImageResolver(settings).resolve_chunk(validated, "CHUNK-000001")

    assert chunk.chunk_id == "CHUNK-000001"
    assert len(chunk.images) == 1


def test_partially_missing_images_remain_usable(resolver_environment: tuple[Path, object]) -> None:
    video_directory, settings = resolver_environment
    Image.new("RGB", (32, 32), "white").save(video_directory / "frames" / "valid.jpg")
    validated = make_input([{
        "chunk_id": "CHUNK-000001", "time_range": "00:00:00 - 00:05:00", "frames": [
            {"frame_id": "F-000001", "timestamp": "00:00:30", "available": True,
             "relative_path": "frames/valid.jpg"},
            {"frame_id": "F-000002", "timestamp": "00:01:30", "available": True,
             "relative_path": "frames/missing.jpg"},
        ],
    }], [
        {"frame_id": "F-000001", "timestamp": "00:00:30", "relative_path": "frames/valid.jpg", "available": True},
        {"frame_id": "F-000002", "timestamp": "00:01:30", "relative_path": "frames/missing.jpg", "available": True},
    ])

    result = Phase10ImageResolver(settings).resolve(validated)

    assert result.successfully_resolved == 1
    assert result.missing == 1
