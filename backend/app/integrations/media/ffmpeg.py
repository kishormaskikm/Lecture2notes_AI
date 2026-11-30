"""FFmpeg subprocess adapter."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path


class FFmpegAdapter:
    """Run FFmpeg file-to-file transcoding without buffering media in memory."""

    def __init__(self, executable: str = "ffmpeg") -> None:
        self._executable = self._resolve_executable(executable)

    @staticmethod
    def _resolve_executable(executable: str) -> str:
        if Path(executable).is_file():
            return str(Path(executable).resolve())

        resolved = shutil.which(executable)
        if resolved:
            return resolved

        if not executable.lower().endswith((".exe", ".cmd", ".bat")):
            resolved = shutil.which(f"{executable}.exe")
            if resolved:
                return resolved

        package_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if package_root.exists():
            candidates = package_root.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe")
            for candidate in sorted(candidates, reverse=True):
                if candidate.is_file():
                    return str(candidate)

        return executable

    async def compress(
        self,
        source: Path,
        destination: Path,
        crf: int,
        preset: str,
        audio_bitrate: str,
    ) -> None:
        def run_ffmpeg() -> None:
            try:
                process = subprocess.run(
                    [
                        self._executable,
                        "-y",
                        "-v",
                        "error",
                        "-i",
                        str(source),
                        "-map",
                        "0:v:0",
                        "-map",
                        "0:a:0?",
                        "-map_metadata",
                        "0",
                        "-c:v",
                        "libx264",
                        "-crf",
                        str(crf),
                        "-preset",
                        preset,
                        "-pix_fmt",
                        "yuv420p",
                        "-fps_mode",
                        "passthrough",
                        "-c:a",
                        "aac",
                        "-b:a",
                        audio_bitrate,
                        "-movflags",
                        "+faststart",
                        "-f",
                        "mp4",
                        str(destination),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise RuntimeError(
                    f"FFmpeg executable not found: '{self._executable}'. "
                    "Install FFmpeg/FFprobe and restart the backend server."
                ) from exc

            if process.returncode != 0:
                message = process.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    f"FFmpeg compression failed: {message or 'unknown error'}"
                )

        await asyncio.to_thread(run_ffmpeg)

    async def extract_audio(
        self,
        source: Path,
        destination: Path,
        sample_rate: int,
        channels: int,
    ) -> None:
        """Extract the primary audio stream to 16-bit PCM mono/stereo WAV."""
        def run_extract() -> None:
            try:
                process = subprocess.run(
                    [
                        self._executable,
                        "-y",
                        "-v",
                        "error",
                        "-i",
                        str(source),
                        "-vn",
                        "-map",
                        "0:a:0",
                        "-ac",
                        str(channels),
                        "-ar",
                        str(sample_rate),
                        "-c:a",
                        "pcm_s16le",
                        "-f",
                        "wav",
                        str(destination),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise RuntimeError(
                    f"FFmpeg executable not found: '{self._executable}'. "
                    "Install FFmpeg and restart the backend server."
                ) from exc

            if process.returncode != 0:
                message = process.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    f"FFmpeg audio extraction failed: {message or 'unknown error'}"
                )

        await asyncio.to_thread(run_extract)

    async def extract_frames(
        self,
        source: Path,
        output_directory: Path,
        interval_seconds: float,
        output_format: str,
        jpeg_quality: int,
    ) -> None:
        """Extract periodic frames in a single file-to-directory FFmpeg process."""
        output_directory.mkdir(parents=True, exist_ok=True)

        normalized_format = output_format.lower().lstrip(".")
        if normalized_format not in {"jpg", "jpeg", "png"}:
            raise RuntimeError(f"Unsupported frame output format: {output_format}")

        suffix = ".jpg" if normalized_format in {"jpg", "jpeg"} else ".png"
        pattern = output_directory / f"frame_%06d{suffix}"

        def run_extract() -> None:
            try:
                args = [
                    self._executable,
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(source),
                    "-vf",
                    f"fps=1/{interval_seconds:g}:start_time={interval_seconds:g}",
                ]
                if suffix == ".jpg":
                    args.extend(["-q:v", str(jpeg_quality)])
                else:
                    args.extend(["-compression_level", "6"])
                args.append(str(pattern))

                process = subprocess.run(
                    args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise RuntimeError(
                    f"FFmpeg executable not found: '{self._executable}'. "
                    "Install FFmpeg and restart the backend server."
                ) from exc

            if process.returncode != 0:
                message = process.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    f"FFmpeg frame extraction failed: {message or 'unknown error'}"
                )

        await asyncio.to_thread(run_extract)
