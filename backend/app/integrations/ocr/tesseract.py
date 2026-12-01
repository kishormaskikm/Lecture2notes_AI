"""CPU-friendly Tesseract OCR adapter."""

from __future__ import annotations

import importlib
import os
import shutil
from pathlib import Path


class TesseractAdapter:
    """Run Tesseract through pytesseract and return word/line region data."""

    def __init__(
        self,
        executable: str = "tesseract",
        language: str = "eng",
        confidence_threshold: float = 0,
    ) -> None:
        self.executable = self._resolve_executable(executable)
        self.language = language
        self.confidence_threshold = confidence_threshold

    @staticmethod
    def _resolve_executable(executable: str) -> str:
        if Path(executable).is_file():
            return str(Path(executable).resolve())
        resolved = shutil.which(executable)
        if resolved:
            return resolved

        program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        candidates = [
            program_files / "Tesseract-OCR" / "tesseract.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        return executable

    def process_image(self, image_path: Path) -> tuple[list[dict], str]:
        try:
            pytesseract = importlib.import_module("pytesseract")
        except ImportError as exc:
            raise RuntimeError(
                "pytesseract is not installed. Install the OCR dependency and Tesseract executable."
            ) from exc

        pytesseract.pytesseract.tesseract_cmd = self.executable
        try:
            data = pytesseract.image_to_data(
                str(image_path),
                lang=self.language,
                config="--psm 6",
                output_type=pytesseract.Output.DICT,
            )
        except Exception as exc:
            raise RuntimeError(f"Tesseract OCR failed: {exc}") from exc

        regions: list[dict] = []
        text_parts: list[str] = []
        count = len(data.get("text", []))
        for index in range(count):
            text = str(data["text"][index]).strip()
            if not text:
                continue
            try:
                confidence = float(data["conf"][index])
            except (TypeError, ValueError, KeyError, IndexError):
                confidence = -1.0
            if confidence >= 0 and confidence < self.confidence_threshold:
                continue

            left = int(data["left"][index])
            top = int(data["top"][index])
            width = int(data["width"][index])
            height = int(data["height"][index])
            regions.append({
                "text": text,
                "confidence": confidence if confidence >= 0 else None,
                "bounding_box": {
                    "x1": left,
                    "y1": top,
                    "x2": left + width,
                    "y2": top + height,
                },
            })
            text_parts.append(text)

        detected_text = " ".join(text_parts).strip()
        return regions, detected_text
