"""Unit tests for modular Phase 4 audio extraction."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.domain.exceptions import ValidationError
from app.services.video.audio import VideoAudioService


VIDEO_ID = "a" * 32


class FakeFFmpeg:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def extract_audio(
        self,
        source: Path,
        destination: Path,
        sample_rate: int,
        channels: int,
    ) -> None:
        if self.fail:
            raise RuntimeError("FFmpeg extraction failed")
        destination.write_bytes(b"RIFF" + (b"\x00" * 100))


class FakeFFprobe:
    def __init__(self, valid: bool = True) -> None:
        self.valid = valid

    async def inspect(self, path: Path) -> dict:
        if not self.valid:
            return {"streams": []}
        return {
            "streams": [
                {
                    "codec_type": "audio",
                    "codec_name": "pcm_s16le",
                    "sample_rate": "16000",
                    "channels": 1,
                }
            ]
        }


@pytest.fixture
def audio_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    directory = tmp_path / "uploads" / VIDEO_ID
    directory.mkdir(parents=True)
    video = directory / f"{VIDEO_ID}.mp4"
    video.write_bytes(b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00")
    (directory / "source_metadata.json").write_text(
        json.dumps({"has_audio": True}),
        encoding="utf-8",
    )
    yield directory, get_settings()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_extracts_and_persists_16khz_mono_wav(audio_environment: tuple[Path, object]) -> None:
    directory, settings = audio_environment
    service = VideoAudioService(settings, ffmpeg=FakeFFmpeg(), ffprobe=FakeFFprobe())

    result = await service.extract(VIDEO_ID)

    assert result.status == "extracted"
    assert result.format == "wav"
    assert result.sample_rate == 16000
    assert result.channels == 1
    assert result.file_size_bytes > 0
    assert (directory / "audio" / f"{VIDEO_ID}_extracted_audio.wav").is_file()
    assert (directory / "audio_extraction.json").is_file()
    assert service.load(VIDEO_ID) is not None


@pytest.mark.asyncio
async def test_missing_audio_stream_is_rejected(audio_environment: tuple[Path, object]) -> None:
    directory, settings = audio_environment
    (directory / "source_metadata.json").write_text(
        json.dumps({"has_audio": False}),
        encoding="utf-8",
    )

    with pytest.raises(ValidationError, match="no audio stream"):
        await VideoAudioService(settings, ffmpeg=FakeFFmpeg(), ffprobe=FakeFFprobe()).extract(VIDEO_ID)


@pytest.mark.asyncio
async def test_ffmpeg_failure_removes_only_temp_output(audio_environment: tuple[Path, object]) -> None:
    directory, settings = audio_environment
    audio_directory = directory / "audio"
    audio_directory.mkdir()
    final_wav = audio_directory / f"{VIDEO_ID}_extracted_audio.wav"
    final_wav.write_bytes(b"previous-valid-audio")

    with pytest.raises(RuntimeError, match="FFmpeg extraction failed"):
        await VideoAudioService(settings, ffmpeg=FakeFFmpeg(fail=True), ffprobe=FakeFFprobe()).extract(VIDEO_ID)

    assert final_wav.read_bytes() == b"previous-valid-audio"
    assert not (audio_directory / f"{VIDEO_ID}_extracted_audio.part.wav").exists()


@pytest.mark.asyncio
async def test_output_validation_failure_removes_temp(audio_environment: tuple[Path, object]) -> None:
    _, settings = audio_environment

    with pytest.raises(RuntimeError, match="no audio stream"):
        await VideoAudioService(settings, ffmpeg=FakeFFmpeg(), ffprobe=FakeFFprobe(valid=False)).extract(VIDEO_ID)
