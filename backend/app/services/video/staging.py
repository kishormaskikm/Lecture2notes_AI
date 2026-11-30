"""Streaming video upload staging and basic container validation."""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path
from typing import BinaryIO

from fastapi import UploadFile

from app.core.config import Settings
from app.domain.exceptions import PayloadTooLargeError, ValidationError

CHUNK_SIZE = 1024 * 1024
MINIMUM_FILE_SIZE = 12
SUPPORTED_VIDEO_TYPES: dict[str, str] = {
    ".mp4": "iso-bmff",
    ".m4v": "iso-bmff",
    ".mov": "iso-bmff",
    ".3gp": "iso-bmff",
    ".3g2": "iso-bmff",
    ".mkv": "ebml",
    ".webm": "ebml",
    ".avi": "avi",
    ".wmv": "asf",
    ".asf": "asf",
    ".flv": "flv",
    ".mpg": "mpeg",
    ".mpeg": "mpeg",
    ".ts": "mpeg-ts",
    ".mts": "mpeg-ts",
    ".m2ts": "mpeg-ts",
}


def sanitize_filename(filename: str) -> str:
    """Return a safe display filename without trusting client path components."""
    basename = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    basename = re.sub(r"[^A-Za-z0-9._ -]", "_", basename).strip(" .")
    if not basename or basename in {".", ".."}:
        raise ValidationError("A valid video filename is required.")
    return basename


def _matches_container(file_obj: BinaryIO, container: str, file_size: int) -> bool:
    """Check container signatures without loading the complete upload."""
    file_obj.seek(0)
    header = file_obj.read(16)
    if container == "iso-bmff":
        if len(header) < 12 or header[4:8] != b"ftyp":
            return False
        box_size = int.from_bytes(header[:4], "big")
        return box_size >= 16 and box_size <= file_size
    if container == "ebml":
        return header.startswith(b"\x1a\x45\xdf\xa3")
    if container == "avi":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"AVI "
    if container == "asf":
        return header.startswith(bytes.fromhex("3026B2758E66CF11A6D900AA0062CE6C"))
    if container == "flv":
        return header.startswith(b"FLV")
    if container == "mpeg":
        return header.startswith(b"\x00\x00\x01\xba") or header.startswith(b"\x00\x00\x01\xb3")
    if container == "mpeg-ts":
        for packet_size, sync_offset in ((188, 0), (192, 4)):
            if header[sync_offset : sync_offset + 1] != b"\x47":
                continue
            file_obj.seek(packet_size + sync_offset)
            if file_obj.read(1) == b"\x47":
                return True
        return False
    return False


class VideoUploadService:
    """Validates and stages one large video upload using bounded memory."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def upload(self, upload: UploadFile) -> dict[str, str | int]:
        """Stream, validate, and atomically store one uploaded video."""
        filename = sanitize_filename(upload.filename or "")
        extension = Path(filename).suffix.lower()
        container = SUPPORTED_VIDEO_TYPES.get(extension)
        if container is None:
            raise ValidationError(
                f"Unsupported video format '{extension or '(no extension)'}'."
            )

        video_id = uuid.uuid4().hex
        storage_root = Path(self._settings.upload_directory).expanduser().resolve()
        video_directory = storage_root / video_id
        temp_path = video_directory / "upload.part"
        stored_filename = f"{video_id}{extension}"
        destination = video_directory / stored_filename
        size = 0
        directory_created = False

        try:
            video_directory.mkdir(parents=True, exist_ok=False)
            directory_created = True
            with temp_path.open("xb") as output:
                while chunk := await upload.read(CHUNK_SIZE):
                    size += len(chunk)
                    if size > self._settings.max_upload_size_bytes:
                        raise PayloadTooLargeError(
                            "Uploaded video exceeds the configured maximum size."
                        )
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())

            if size < MINIMUM_FILE_SIZE:
                raise ValidationError("The uploaded file is empty or too small to be a video.")

            with temp_path.open("rb") as staged_file:
                if not _matches_container(staged_file, container, size):
                    raise ValidationError(
                        "The file contents do not match a supported video container."
                    )

            # Video compression is temporarily disabled. Staging keeps the
            # validated original upload and does not create a compressed copy.
            destination = video_directory / f"{video_id}{extension}"
            temp_path.replace(destination)
        except Exception:
            if directory_created and video_directory.exists():
                for child in video_directory.iterdir():
                    child.unlink(missing_ok=True)
                video_directory.rmdir()
            raise
        finally:
            await upload.close()

        return {
            "video_id": video_id,
            "filename": filename,
            "file_size": size,
            "status": "uploaded",
        }
