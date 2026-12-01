"""Phase 8 local OCR processing for Phase 7 selected frames."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from app.core.config import Settings
from app.domain.exceptions import NotFoundError, OCRProcessingError
from app.integrations.ocr.tesseract import TesseractAdapter
from app.schemas.frames import FrameOCRResult, OCRResult, OCRTextRegion, SelectedFrameIndex

logger = logging.getLogger(__name__)
_OCR_METADATA_FILENAME = "ocr_results.json"
_OCR_TEXT_FILENAME = "ocr_text.txt"


class OCRService:
    """Process selected frames incrementally with a local Tesseract engine."""

    def __init__(
        self,
        settings: Settings,
        engine: TesseractAdapter | None = None,
    ) -> None:
        self._settings = settings
        if settings.ocr_engine.lower() != "tesseract":
            raise OCRProcessingError(
                f"Unsupported OCR engine '{settings.ocr_engine}'. Supported engine: tesseract"
            )
        self._engine = engine or TesseractAdapter(
            settings.tesseract_executable,
            settings.ocr_language,
            settings.ocr_confidence_threshold,
        )

    def video_directory(self, video_id: str) -> Path:
        return Path(self._settings.upload_directory).expanduser().resolve() / video_id

    def load_result(self, video_id: str) -> OCRResult | None:
        path = self.video_directory(video_id) / _OCR_METADATA_FILENAME
        if not path.is_file():
            return None
        try:
            return OCRResult.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Failed to load OCR result video_id=%s", video_id, exc_info=True)
            return None

    async def process(
        self,
        video_id: str,
        retry: bool = False,
    ) -> OCRResult:
        directory = self.video_directory(video_id)
        if not directory.is_dir():
            raise NotFoundError(f"Video '{video_id}' not found.")

        existing = self.load_result(video_id)
        if existing is not None and existing.status in {"completed", "partial"} and not retry:
            return existing

        selected_path = directory / "frames" / "selected_frames_metadata.json"
        if not selected_path.is_file():
            raise NotFoundError(
                f"Selected frame metadata not found for video '{video_id}'. "
                "Run Phase 7 frame selection first."
            )

        try:
            selected = SelectedFrameIndex.model_validate_json(
                selected_path.read_text(encoding="utf-8")
            )
        except Exception as exc:
            raise OCRProcessingError("Selected frame metadata is invalid or unreadable.") from exc

        started_at = datetime.now(timezone.utc)
        result = OCRResult(
            video_id=video_id,
            status="processing",
            ocr_engine="tesseract",
            started_at=started_at,
        )
        self._persist(directory, result)

        frame_results: list[FrameOCRResult] = []
        text_file_sections: list[str] = []

        try:
            for selected_frame in selected.frames:
                image_path = directory / selected_frame.file_path
                try:
                    if not image_path.is_file():
                        raise FileNotFoundError(f"Selected frame file missing: {selected_frame.file_path}")

                    with Image.open(image_path) as image:
                        image.verify()

                    regions_data, detected_text = await asyncio.to_thread(
                        self._engine.process_image,
                        image_path,
                    )

                    regions: list[OCRTextRegion] = []
                    for region_index, region in enumerate(regions_data, start=1):
                        text = " ".join(str(region.get("text", "")).split()).strip()
                        if not text:
                            continue
                        regions.append(
                            OCRTextRegion(
                                region_id=f"R-{region_index:06d}",
                                text=text,
                                confidence=region.get("confidence"),
                                bounding_box=region["bounding_box"],
                            )
                        )

                    detected_text = " ".join(detected_text.split()).strip()
                    frame_result = FrameOCRResult(
                        video_id=video_id,
                        frame_id=selected_frame.frame_id,
                        frame_index=selected_frame.frame_index,
                        timestamp_seconds=selected_frame.timestamp_seconds,
                        timestamp_formatted=selected_frame.timestamp_formatted,
                        image_path=selected_frame.file_path,
                        detected_text=detected_text,
                        text_regions=regions,
                    )
                    frame_results.append(frame_result)

                    if detected_text:
                        text_file_sections.append(
                            f"[{selected_frame.timestamp_formatted}] {selected_frame.frame_id}\n{detected_text}"
                        )
                except Exception as exc:
                    frame_result = FrameOCRResult(
                        video_id=video_id,
                        frame_id=selected_frame.frame_id,
                        frame_index=selected_frame.frame_index,
                        timestamp_seconds=selected_frame.timestamp_seconds,
                        timestamp_formatted=selected_frame.timestamp_formatted,
                        image_path=selected_frame.file_path,
                        detected_text="",
                        text_regions=[],
                        error=str(exc) or type(exc).__name__,
                    )
                    frame_results.append(frame_result)
                    logger.warning(
                        "OCR failed for video_id=%s frame_id=%s error=%s",
                        video_id,
                        selected_frame.frame_id,
                        exc,
                    )

            frames_with_text = sum(1 for frame in frame_results if frame.detected_text)
            total_regions = sum(len(frame.text_regions) for frame in frame_results)
            frame_errors = sum(1 for frame in frame_results if frame.error)

            result = OCRResult(
                video_id=video_id,
                status="partial" if frame_errors else "completed",
                ocr_engine="tesseract",
                total_frames_processed=len(frame_results),
                total_frames_with_text=frames_with_text,
                total_text_regions=total_regions,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                frames=frame_results,
                error=None,
            )
            self._persist(directory, result)

            (directory / _OCR_TEXT_FILENAME).write_text(
                "\n\n".join(text_file_sections),
                encoding="utf-8",
            )

            logger.info(
                "OCR completed video_id=%s processed=%d with_text=%d regions=%d errors=%d",
                video_id,
                len(frame_results),
                frames_with_text,
                total_regions,
                frame_errors,
            )
            return result
        except Exception as exc:
            result = OCRResult(
                video_id=video_id,
                status="failed",
                ocr_engine="tesseract",
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                frames=frame_results,
                error=str(exc) or type(exc).__name__,
            )
            self._persist(directory, result)
            logger.exception("OCR processing failed video_id=%s", video_id)
            raise OCRProcessingError(str(exc) or "OCR processing failed") from exc

    def _persist(self, directory: Path, result: OCRResult) -> None:
        (directory / _OCR_METADATA_FILENAME).write_text(
            result.model_dump_json(indent=2),
            encoding="utf-8",
        )
