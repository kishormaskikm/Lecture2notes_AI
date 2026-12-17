"""Application configuration and environment loading.

Loads settings from environment variables and an optional .env file at the
project root.  Values are validated and exposed through a single ``Settings``
instance obtained via ``get_settings()``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# Resolve the .env file relative to the repository root (two levels up from
# this file: backend/app/core/config.py -> repo root).
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Centralised application settings.

    All values can be overridden through environment variables or entries in
    the ``.env`` file located at the repository root.
    """

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────────────────
    app_name: str = "Lecture2Notes AI"
    app_env: Literal["development", "production", "testing"] = "development"
    debug: bool = False

    # ── API server ───────────────────────────────────────────────────────
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # ── Database ─────────────────────────────────────────────────────────
    database_url: str = "sqlite:///./lecture2notes.db"

    # ── Workspace ────────────────────────────────────────────────────────
    workspace_root: str = "./Lecture2Notes_Output"
    upload_directory: str = "./Lecture2Notes_Output/uploads"
    max_upload_size_bytes: int = Field(default=2 * 1024 * 1024 * 1024, gt=0)

    # ── Video compression ──────────────────────────────────────────────
    # Compression is temporarily disabled until it is re-enabled explicitly.
    video_compression_enabled: bool = False
    video_compression_crf: int = Field(default=23, ge=0, le=51)
    video_compression_fallback_crf: int | None = Field(default=28, ge=0, le=51)
    video_compression_preset: str = "slow"
    video_compression_audio_bitrate: str = "128k"
    video_compression_keep_original_if_larger: bool = True
    ffmpeg_executable: str = "ffmpeg"
    ffprobe_executable: str = "ffprobe"

    # ── Audio extraction ────────────────────────────────────────────────
    audio_sample_rate: int = Field(default=16000, gt=0)
    audio_channels: int = Field(default=1, ge=1, le=2)

    # ── Transcription ────────────────────────────────────────────────────
    whisper_model: str = "small"
    whisper_device: str = "auto"
    whisper_compute_type: str = "auto"
    whisper_cpu_compute_type: str = "int8"
    whisper_language: str = "en"
    whisper_beam_size: int = Field(default=5, ge=1, le=10)
    whisper_vad_filter: bool = True

    # ── Frame extraction ─────────────────────────────────────────────────
    frame_extraction_interval_seconds: float = Field(default=5.0, gt=0)
    frame_output_format: str = "jpg"
    frame_jpeg_quality: int = Field(default=2, ge=2, le=31)

    # ── Frame selection ──────────────────────────────────────────────────
    frame_similarity_threshold: int = Field(default=8, ge=0, le=64)
    frame_hash_algorithm: str = "dhash"
    frame_max_selected: int = Field(default=0, ge=0)

    # ── OCR ──────────────────────────────────────────────────────────────
    ocr_engine: str = "tesseract"
    ocr_language: str = "eng"
    ocr_confidence_threshold: float = Field(default=0.0, ge=0, le=100)
    tesseract_executable: str = "tesseract"

    # ── Evidence alignment and chunking ──────────────────────────────────
    evidence_chunk_duration_seconds: float = Field(default=300.0, gt=0)
    evidence_chunk_overlap_seconds: float = Field(default=30.0, ge=0)

    # ── OpenAI foundation (Phase 10.2) ───────────────────────────────────
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1"
    openai_timeout: float = Field(default=60.0, gt=0)
    openai_max_retries: int = Field(default=2, ge=0, le=5)
    openai_image_batch_size: int = Field(default=4, ge=1, le=20)
    openai_image_detail: Literal["auto", "low", "high", "original"] = "high"
    openai_lecture_input_token_budget: int = Field(default=128000, gt=0)
    openai_synthesis_input_token_budget: int = Field(default=32000, gt=0)

    # ── External providers ───────────────────────────────────────────────
    anthropic_api_key: str = ""
    claude_model_alias: str = ""

    # ── CORS ─────────────────────────────────────────────────────────────
    cors_allowed_origin: str = "http://localhost:5173"

    # ── Logging ──────────────────────────────────────────────────────────
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "text"

    # ── Derived helpers ──────────────────────────────────────────────────
    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    @property
    def is_testing(self) -> bool:
        return self.app_env == "testing"

    @property
    def has_api_key(self) -> bool:
        """Return *True* when an Anthropic API key is configured (non-empty)."""
        return bool(self.anthropic_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached ``Settings`` singleton.

    The first call reads environment / .env; subsequent calls return the
    same instance.
    """
    return Settings()
