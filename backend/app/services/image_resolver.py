"""Secure local image resolution for validated Phase 10 evidence chunks."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath

from PIL import Image, UnidentifiedImageError

from app.core.config import Settings
from app.domain.exceptions import ImageResolverError
from app.schemas.openai_phase10 import (
    Phase10ChunkResolvedImages,
    Phase10InputValidation,
    Phase10ResolvedImage,
    Phase10ResolvedImageManifest,
)

SUPPORTED_IMAGE_FORMATS = {"JPEG", "JPG", "PNG", "WEBP"}


class Phase10ImageResolver:
    """Resolve Phase 9.1 frame references safely inside one video directory."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def video_directory(self, video_id: str) -> Path:
        return (Path(self._settings.upload_directory).expanduser().resolve() / video_id).resolve()

    def resolve(
        self,
        validated_input: Phase10InputValidation,
    ) -> Phase10ResolvedImageManifest:
        """Resolve every frame reference in the validated input deterministically."""
        if not isinstance(validated_input, Phase10InputValidation):
            raise ImageResolverError("Expected a validated Phase 10.1 input package.")

        video_directory = self.video_directory(validated_input.video_id)
        if not video_directory.is_dir():
            raise ImageResolverError(
                f"Video artifact directory not found for '{validated_input.video_id}'."
            )

        resolved_chunks: list[Phase10ChunkResolvedImages] = []
        successfully_resolved = 0
        missing = 0
        invalid = 0
        manifest_by_frame = {
            entry.frame_id: entry
            for entry in validated_input.manifest.images
        }

        for chunk in sorted(
            validated_input.chunks,
            key=lambda item: (
                self._parse_timestamp(item.time_range.split(" - ", 1)[0]),
                item.chunk_id,
            ),
        ):
            resolved_images: list[Phase10ResolvedImage] = []
            seen_frame_ids: set[str] = set()

            visual_evidence = sorted(
                chunk.visual_evidence,
                key=lambda item: (
                    self._parse_timestamp(item.timestamp),
                    int(item.frame_id.split("-")[-1])
                    if item.frame_id.split("-")[-1].isdigit()
                    else 0,
                    item.frame_id,
                ),
            )

            for visual in visual_evidence:
                if visual.frame_id in seen_frame_ids:
                    continue
                seen_frame_ids.add(visual.frame_id)

                manifest_entry = manifest_by_frame.get(visual.frame_id)
                relative_path = visual.image.relative_path
                if manifest_entry is not None:
                    relative_path = manifest_entry.relative_path

                outcome = self._resolve_one_frame(
                    video_directory=video_directory,
                    chunk_id=chunk.chunk_id,
                    frame_id=visual.frame_id,
                    frame_timestamp=visual.timestamp,
                    relative_path=relative_path,
                    manifest_available=manifest_entry.available
                    if manifest_entry is not None
                    else visual.image.available,
                )

                resolved_images.append(outcome)
                if outcome.validation_status == "resolved":
                    successfully_resolved += 1
                elif outcome.validation_status == "missing":
                    missing += 1
                else:
                    invalid += 1

            resolved_chunks.append(Phase10ChunkResolvedImages(
                video_id=validated_input.video_id,
                chunk_id=chunk.chunk_id,
                time_range=chunk.time_range,
                images=resolved_images,
            ))

        return Phase10ResolvedImageManifest(
            schema_version="10.3",
            video_id=validated_input.video_id,
            successfully_resolved=successfully_resolved,
            missing=missing,
            invalid=invalid,
            chunks=resolved_chunks,
        )

    def resolve_chunk(
        self,
        validated_input: Phase10InputValidation,
        chunk_id: str,
    ) -> Phase10ChunkResolvedImages:
        """Resolve only one chunk, reusable by a later request builder."""
        manifest = self.resolve(validated_input)
        for chunk in manifest.chunks:
            if chunk.chunk_id == chunk_id:
                return chunk
        raise ImageResolverError(f"Chunk '{chunk_id}' was not found in validated Phase 10.1 input.")

    def _resolve_one_frame(
        self,
        video_directory: Path,
        chunk_id: str,
        frame_id: str,
        frame_timestamp: str,
        relative_path: str | None,
        manifest_available: bool,
    ) -> Phase10ResolvedImage:
        if not relative_path:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                None,
                "missing",
                "IMAGE_NOT_FOUND",
                "Frame has no usable image reference.",
            )

        normalized = relative_path.replace("\\", "/")
        pure_posix = PurePosixPath(normalized)
        pure_windows = PureWindowsPath(normalized)
        if (
            pure_posix.is_absolute()
            or pure_windows.is_absolute()
            or pure_windows.drive
            or ".." in pure_posix.parts
        ):
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                None,
                "unsafe",
                "IMAGE_PATH_UNSAFE",
                "Relative image path is unsafe or escapes the video directory.",
            )

        try:
            resolved_directory = video_directory.resolve(strict=True)
        except (FileNotFoundError, OSError):
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                None,
                "missing",
                "IMAGE_NOT_FOUND",
                "Video artifact directory is missing.",
            )

        candidate = (resolved_directory / PurePosixPath(normalized)).resolve(strict=False)
        try:
            candidate.relative_to(resolved_directory)
        except ValueError:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                None,
                "unsafe",
                "IMAGE_PATH_UNSAFE",
                "Resolved image path escapes the video artifact directory.",
            )

        if candidate.is_symlink():
            try:
                candidate_target = candidate.resolve(strict=True)
                candidate_target.relative_to(resolved_directory)
                candidate = candidate_target
            except (FileNotFoundError, OSError, ValueError):
                return self._outcome(
                    video_directory,
                    chunk_id,
                    frame_id,
                    frame_timestamp,
                    None,
                    "unsafe",
                    "IMAGE_PATH_UNSAFE",
                    "Symbolic link resolution escapes or cannot resolve inside the video directory.",
                )

        if not candidate.exists():
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "missing",
                "IMAGE_NOT_FOUND",
                "Image file does not exist.",
            )

        if not candidate.is_file():
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "missing",
                "IMAGE_NOT_FOUND",
                "Image reference is not a regular file.",
            )

        try:
            file_size = candidate.stat().st_size
        except OSError:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "read_error",
                "IMAGE_READ_ERROR",
                "Image file metadata could not be read.",
            )

        if file_size <= 0:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "empty",
                "IMAGE_EMPTY",
                "Image file is empty.",
            )

        suffix = candidate.suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "unsupported",
                "IMAGE_FORMAT_UNSUPPORTED",
                f"Unsupported image extension '{suffix or '(none)'}'.",
            )

        try:
            with Image.open(candidate) as image:
                image_format = image.format
                width, height = image.size
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "corrupted",
                "IMAGE_CORRUPTED",
                "Image file is unreadable or corrupted.",
            )

        if image_format not in {"JPEG", "PNG", "WEBP"}:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "unsupported",
                "IMAGE_FORMAT_UNSUPPORTED",
                f"Unsupported image format '{image_format or 'unknown'}'.",
            )

        if width <= 0 or height <= 0:
            return self._outcome(
                video_directory,
                chunk_id,
                frame_id,
                frame_timestamp,
                normalized,
                "corrupted",
                "IMAGE_CORRUPTED",
                "Image dimensions are invalid.",
            )

        relative_result = candidate.relative_to(resolved_directory).as_posix()
        return Phase10ResolvedImage(
            video_id=resolved_directory.name,
            chunk_id=chunk_id,
            frame_id=frame_id,
            frame_timestamp=frame_timestamp,
            resolved_local_path=str(candidate),
            relative_path=relative_result,
            image_format=image_format.lower() if image_format else None,
            file_size_bytes=file_size,
            width=width,
            height=height,
            validation_status="resolved",
        )

    @staticmethod
    def _outcome(
        video_directory: Path,
        chunk_id: str,
        frame_id: str,
        frame_timestamp: str,
        relative_path: str | None,
        status: str,
        warning_code: str,
        warning_message: str,
    ) -> Phase10ResolvedImage:
        return Phase10ResolvedImage(
            video_id=video_directory.name,
            chunk_id=chunk_id,
            frame_id=frame_id,
            frame_timestamp=frame_timestamp,
            resolved_local_path=None,
            relative_path=relative_path,
            validation_status=status,
            warning_code=warning_code,
            warning_message=warning_message,
        )

    @staticmethod
    def _parse_timestamp(timestamp: str) -> float:
        try:
            parts = timestamp.split(":")
            if len(parts) != 3:
                return 0.0
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        except (TypeError, ValueError):
            return 0.0
