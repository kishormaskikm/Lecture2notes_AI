"""Local faster-whisper transcription service for extracted WAV audio."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.domain.exceptions import NotFoundError, TranscriptionError
from app.integrations.transcription.whisper import FasterWhisperAdapter
from app.schemas.transcription import TranscriptMetadata, TranscriptSegment

logger = logging.getLogger(__name__)
_TRANSCRIPT_FILENAME = "transcript.json"
_SRT_FILENAME = "subtitles.srt"
_STATUS_FILENAME = "transcription.json"


class TranscriptionService:
    """Transcribe a Phase 4 WAV and persist timestamped JSON and SRT files."""

    def __init__(
        self,
        settings: Settings,
        adapter: FasterWhisperAdapter | None = None,
    ) -> None:
        self._settings = settings
        self._adapter = adapter

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    def load_status(self, video_id: str) -> TranscriptMetadata | None:
        status_path = self.video_directory(video_id) / _STATUS_FILENAME
        if not status_path.is_file():
            return None
        try:
            return TranscriptMetadata.model_validate_json(status_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load transcription status video_id=%s", video_id, exc_info=True)
            return None

    def load_transcript(self, video_id: str) -> dict[str, Any] | None:
        transcript_path = self.video_directory(video_id) / _TRANSCRIPT_FILENAME
        if not transcript_path.is_file():
            return None
        try:
            return json.loads(transcript_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load transcript JSON video_id=%s", video_id, exc_info=True)
            return None

    async def transcribe(self, video_id: str) -> TranscriptMetadata:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        audio_path = directory / "audio" / f"{video_id}_extracted_audio.wav"
        if not audio_path.is_file():
            raise NotFoundError(
                f"Extracted audio not found for video '{video_id}'. "
                "Run POST /api/v1/jobs/{video_id}/audio/extract first."
            )

        started_at = datetime.now(timezone.utc)
        adapter = self._adapter or FasterWhisperAdapter(
            self._settings.whisper_model,
            self._settings.whisper_device,
            self._settings.whisper_compute_type,
            self._settings.whisper_cpu_compute_type,
        )

        transcript_temp = directory / "transcript.tmp.json"
        srt_temp = directory / "subtitles.tmp.srt"

        try:
            result = await asyncio.to_thread(
                adapter.transcribe,
                str(audio_path),
                self._settings.whisper_language,
                self._settings.whisper_beam_size,
                self._settings.whisper_vad_filter,
            )
            segments, info, device, compute_type = result

            transcript_segments: list[TranscriptSegment] = []
            for index, segment in enumerate(segments, start=1):
                text = str(getattr(segment, "text", "")).strip()
                if not text:
                    continue
                start = float(getattr(segment, "start", 0.0) or 0.0)
                end = float(getattr(segment, "end", start) or start)
                if end < start:
                    end = start

                # faster-whisper exposes avg_logprob, but not a calibrated
                # confidence score.  Do not fabricate a 0-1 confidence value.
                confidence: float | None = None

                transcript_segments.append(
                    TranscriptSegment(
                        segment_id=f"T-{index:06d}",
                        start_seconds=start,
                        end_seconds=end,
                        text=text,
                        confidence=confidence,
                    )
                )

            transcript_payload = {
                "video_id": video_id,
                "language": getattr(info, "language", self._settings.whisper_language),
                "language_probability": getattr(info, "language_probability", None),
                "model": self._settings.whisper_model,
                "device": device,
                "compute_type": compute_type,
                "segments": [segment.model_dump() for segment in transcript_segments],
            }

            transcript_temp.write_text(
                json.dumps(transcript_payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            srt_temp.write_text(
                self._format_srt(transcript_segments),
                encoding="utf-8",
            )

            if not transcript_temp.is_file() or not srt_temp.is_file():
                raise RuntimeError("Transcript output files were not created")

            transcript_temp.replace(directory / _TRANSCRIPT_FILENAME)
            srt_temp.replace(directory / _SRT_FILENAME)

            completed_at = datetime.now(timezone.utc)
            status = TranscriptMetadata(
                video_id=video_id,
                language=str(transcript_payload["language"]),
                model=self._settings.whisper_model,
                device=device,
                compute_type=compute_type,
                status="completed",
                segment_count=len(transcript_segments),
                transcript_path=str((directory / _TRANSCRIPT_FILENAME).resolve()),
                srt_path=str((directory / _SRT_FILENAME).resolve()),
                started_at=started_at,
                completed_at=completed_at,
                error=None,
            )
            self._persist_status(directory, status)

            logger.info(
                "Transcription completed video_id=%s segments=%d device=%s compute_type=%s",
                video_id,
                status.segment_count,
                device,
                compute_type,
            )
            return status
        except Exception as exc:
            transcript_temp.unlink(missing_ok=True)
            srt_temp.unlink(missing_ok=True)

            status = TranscriptMetadata(
                video_id=video_id,
                language=self._settings.whisper_language,
                model=self._settings.whisper_model,
                device=self._settings.whisper_device,
                compute_type=self._settings.whisper_compute_type,
                status="failed",
                segment_count=0,
                transcript_path=None,
                srt_path=None,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error=str(exc) or type(exc).__name__,
            )
            self._persist_status(directory, status)
            logger.exception("Transcription failed video_id=%s", video_id)
            raise TranscriptionError(str(exc) or "Transcription failed") from exc

    def _persist_status(self, directory: Path, status: TranscriptMetadata) -> None:
        (directory / _STATUS_FILENAME).write_text(
            status.model_dump_json(indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _format_srt(segments: list[TranscriptSegment]) -> str:
        blocks: list[str] = []
        for index, segment in enumerate(segments, start=1):
            blocks.append(
                f"{index}\n"
                f"{TranscriptionService._format_srt_time(segment.start_seconds)} --> "
                f"{TranscriptionService._format_srt_time(segment.end_seconds)}\n"
                f"{segment.text}\n"
            )
        return "\n".join(blocks)

    @staticmethod
    def _format_srt_time(seconds: float) -> str:
        total_milliseconds = max(0, round(seconds * 1000))
        hours, remainder = divmod(total_milliseconds, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        secs, milliseconds = divmod(remainder, 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"
