"""Lazy faster-whisper adapter with GPU detection and CPU fallback."""

from __future__ import annotations

import importlib


class FasterWhisperAdapter:
    """Load faster-whisper only when transcription is requested."""

    def __init__(
        self,
        model: str,
        device: str,
        compute_type: str,
        cpu_compute_type: str,
    ) -> None:
        self.model_name = model
        self.requested_device = device
        self.requested_compute_type = compute_type
        self.cpu_compute_type = cpu_compute_type

    def resolve_device(self) -> str:
        if self.requested_device in {"cuda", "cpu"}:
            return self.requested_device

        try:
            ctranslate2 = importlib.import_module("ctranslate2")
            cuda_count = int(getattr(ctranslate2, "get_cuda_device_count", lambda: 0)())
            return "cuda" if cuda_count > 0 else "cpu"
        except (ImportError, AttributeError, RuntimeError, ValueError):
            return "cpu"

    def resolve_compute_type(self, device: str) -> str:
        if self.requested_compute_type != "auto":
            return self.requested_compute_type
        return "float16" if device == "cuda" else self.cpu_compute_type

    def transcribe(self, audio_path: str, language: str, beam_size: int, vad_filter: bool):
        try:
            faster_whisper = importlib.import_module("faster_whisper")
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Install backend dependencies with "
                "`pip install -e .[dev]`."
            ) from exc

        device = self.resolve_device()
        compute_type = self.resolve_compute_type(device)

        try:
            model = faster_whisper.WhisperModel(
                self.model_name,
                device=device,
                compute_type=compute_type,
            )
            segments, info = model.transcribe(
                audio_path,
                language=language,
                beam_size=beam_size,
                vad_filter=vad_filter,
            )
        except Exception:
            if device == "cuda":
                device = "cpu"
                compute_type = self.cpu_compute_type
                model = faster_whisper.WhisperModel(
                    self.model_name,
                    device=device,
                    compute_type=compute_type,
                )
                segments, info = model.transcribe(
                    audio_path,
                    language=language,
                    beam_size=beam_size,
                    vad_filter=vad_filter,
                )
            else:
                raise

        return segments, info, device, compute_type
