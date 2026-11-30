"""Unit tests for Phase 5 faster-whisper transcription."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.integrations.transcription.whisper import FasterWhisperAdapter
from app.services.video.transcription import TranscriptionService

VIDEO_ID = "b" * 32


class FakeAdapter:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def transcribe(self, audio_path: str, language: str, beam_size: int, vad_filter: bool):
        if self.fail:
            raise RuntimeError("model initialization failed")
        segments = [
            SimpleNamespace(start=1.25, end=3.50, text=" First segment ", avg_logprob=-0.2),
            SimpleNamespace(start=4.0, end=5.0, text="Second segment", avg_logprob=-0.4),
        ]
        info = SimpleNamespace(language="en", language_probability=0.99)
        return iter(segments), info, "cpu", "int8"


@pytest.fixture
def transcription_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, object]:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    directory = tmp_path / "uploads" / VIDEO_ID
    audio_directory = directory / "audio"
    audio_directory.mkdir(parents=True)
    audio_path = audio_directory / f"{VIDEO_ID}_extracted_audio.wav"
    audio_path.write_bytes(b"RIFF" + (b"\x00" * 100))
    yield directory, get_settings()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_success_persists_json_and_srt(transcription_environment: tuple[Path, object]) -> None:
    directory, settings = transcription_environment
    service = TranscriptionService(settings, adapter=FakeAdapter())

    status = await service.transcribe(VIDEO_ID)

    assert status.status == "completed"
    assert status.segment_count == 2
    assert status.device == "cpu"
    assert status.compute_type == "int8"
    assert (directory / "transcript.json").is_file()
    assert (directory / "subtitles.srt").is_file()

    transcript = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    assert transcript["segments"][0]["segment_id"] == "T-000001"
    assert transcript["segments"][0]["start_seconds"] == 1.25
    assert transcript["segments"][0]["text"] == "First segment"

    srt = (directory / "subtitles.srt").read_text(encoding="utf-8")
    assert "00:00:01,250 --> 00:00:03,500" in srt


@pytest.mark.asyncio
async def test_missing_audio_returns_domain_error(transcription_environment: tuple[Path, object]) -> None:
    directory, settings = transcription_environment
    (directory / "audio" / f"{VIDEO_ID}_extracted_audio.wav").unlink()

    from app.domain.exceptions import NotFoundError

    with pytest.raises(NotFoundError, match="Extracted audio not found"):
        await TranscriptionService(settings, adapter=FakeAdapter()).transcribe(VIDEO_ID)


@pytest.mark.asyncio
async def test_engine_failure_persists_failed_status(transcription_environment: tuple[Path, object]) -> None:
    directory, settings = transcription_environment

    from app.domain.exceptions import TranscriptionError

    with pytest.raises(TranscriptionError, match="model initialization failed"):
        await TranscriptionService(settings, adapter=FakeAdapter(fail=True)).transcribe(VIDEO_ID)

    status = TranscriptionService(settings).load_status(VIDEO_ID)
    assert status is not None
    assert status.status == "failed"
    assert status.error == "model initialization failed"
    assert not (directory / "transcript.tmp.json").exists()
    assert not (directory / "subtitles.tmp.srt").exists()


def test_srt_formatting_handles_long_times() -> None:
    text = TranscriptionService._format_srt_time(3661.123)
    assert text == "01:01:01,123"


def test_adapter_detects_cpu_without_cuda(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.integrations.transcription.whisper.importlib.import_module",
        lambda name: SimpleNamespace(get_cuda_device_count=lambda: 0),
    )
    adapter = FasterWhisperAdapter("small", "auto", "auto", "int8")
    assert adapter.resolve_device() == "cpu"
    assert adapter.resolve_compute_type("cpu") == "int8"
