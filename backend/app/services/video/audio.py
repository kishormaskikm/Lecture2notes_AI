"""Modular audio extraction service for uploaded lecture videos."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import Settings
from app.domain.exceptions import NotFoundError, ValidationError
from app.integrations.media.ffmpeg import FFmpegAdapter
from app.integrations.media.ffprobe import FFprobeAdapter
from app.schemas.audio import AudioExtractionMetadata

logger = logging.getLogger(__name__) 
_AUDIO_METADATA_FILENAME = "audio_extraction.json"


class VideoAudioService:
    """Extract and persist mono 16 kHz PCM WAV audio from one uploaded video."""

    def __init__(
        self,
        settings: Settings,
        ffmpeg: FFmpegAdapter | None = None,
        ffprobe: FFprobeAdapter | None = None,
    ) -> None:
        self._settings = settings
        self._ffmpeg = ffmpeg or FFmpegAdapter(settings.ffmpeg_executable)
        self._ffprobe = ffprobe or FFprobeAdapter(settings.ffprobe_executable)

    def video_directory(self, video_id: str) -> Path:
        return (Path(self._settings.upload_directory).expanduser().resolve() / video_id)

    def find_original_video(self, video_id: str) -> Path:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        candidates = [
            path
            for path in directory.iterdir()
            if path.is_file()
            and path.name != "upload.part"
            and path.suffix.lower() in {
                ".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm",
                ".avi", ".wmv", ".asf", ".flv", ".mpg", ".mpeg", ".ts", ".mts", ".m2ts",
            }
        ]
        if not candidates:
            raise NotFoundError(f"Original video not found for '{video_id}'.")
        return candidates[0]

    async def extract(self, video_id: str) -> AudioExtractionMetadata:
        video_path = self.find_original_video(video_id)
        directory = video_path.parent

        metadata_path = directory / "source_metadata.json"
        if metadata_path.is_file():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if metadata.get("has_audio") is False:
                    raise ValidationError("The uploaded video has no audio stream.")
            except json.JSONDecodeError:
                logger.warning("Could not parse source_metadata.json for video_id=%s", video_id)

        audio_directory = directory / "audio"
        audio_directory.mkdir(parents=True, exist_ok=True)
        final_path = audio_directory / f"{video_id}_extracted_audio.wav"
        temp_path = audio_directory / f"{video_id}_extracted_audio.part.wav"

        try:
            temp_path.unlink(missing_ok=True)
            await self._ffmpeg.extract_audio(
                video_path,
                temp_path,
                self._settings.audio_sample_rate,
                self._settings.audio_channels,
            )

            if not temp_path.is_file() or temp_path.stat().st_size == 0:
                raise RuntimeError("Extracted WAV output is missing or empty")

            output_metadata = await self._ffprobe.inspect(temp_path)
            audio_stream = next(
                (
                    stream
                    for stream in output_metadata.get("streams", [])
                    if stream.get("codec_type") == "audio"
                ),
                None,
            )
            if audio_stream is None:
                raise RuntimeError("Extracted WAV has no audio stream")
            if int(audio_stream.get("sample_rate", 0)) != self._settings.audio_sample_rate:
                raise RuntimeError("Extracted WAV sample rate validation failed")
            if int(audio_stream.get("channels", 0)) != self._settings.audio_channels:
                raise RuntimeError("Extracted WAV channel validation failed")

            if final_path.exists():
                backup_path = audio_directory / f"{video_id}_extracted_audio.previous.wav"
                final_path.replace(backup_path)
                try:
                    temp_path.replace(final_path)
                except Exception:
                    backup_path.replace(final_path)
                    raise
                backup_path.unlink(missing_ok=True)
            else:
                temp_path.replace(final_path)
            result = AudioExtractionMetadata(
                video_id=video_id,
                audio_path=str(final_path.resolve()),
                format="wav",
                sample_rate=self._settings.audio_sample_rate,
                channels=self._settings.audio_channels,
                file_size_bytes=final_path.stat().st_size,
                status="extracted",
                extracted_at=datetime.now(timezone.utc),
            )
            self._persist(directory, result)

            logger.info(
                "Audio extracted video_id=%s path=%s size=%d sample_rate=%d channels=%d",
                video_id,
                final_path,
                result.file_size_bytes,
                result.sample_rate,
                result.channels,
            )
            return result
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    def load(self, video_id: str) -> AudioExtractionMetadata | None:
        path = self.video_directory(video_id) / _AUDIO_METADATA_FILENAME
        if not path.is_file():
            return None
        try:
            return AudioExtractionMetadata.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load audio extraction metadata video_id=%s", video_id, exc_info=True)
            return None

    def _persist(self, directory: Path, result: AudioExtractionMetadata) -> None:
        path = directory / _AUDIO_METADATA_FILENAME
        path.write_text(result.model_dump_json(indent=2), encoding="utf-8")
