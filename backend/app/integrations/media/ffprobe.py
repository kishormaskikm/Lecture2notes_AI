"""FFprobe metadata adapter."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


class FFprobeAdapter:
    """Read structured media metadata with an external FFprobe process."""

    def __init__(self, executable: str = "ffprobe") -> None:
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

        if Path(executable).name.lower() == "ffprobe" or executable.lower().endswith(".exe"):
            package_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
            if package_root.exists():
                candidates = package_root.glob("Gyan.FFmpeg*/**/bin/ffprobe.exe")
                for candidate in sorted(candidates, reverse=True):
                    if candidate.is_file():
                        return str(candidate)

        return executable

    async def inspect(self, path: Path) -> dict[str, Any]:
        def run_probe() -> dict[str, Any]:
            try:
                process = subprocess.run(
                    [
                        self._executable,
                        "-v",
                        "error",
                        "-print_format",
                        "json",
                        "-show_format",
                        "-show_streams",
                        str(path),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise RuntimeError(
                    f"FFprobe executable not found: '{self._executable}'. "
                    "Install FFmpeg/FFprobe and restart the backend server."
                ) from exc

            if process.returncode != 0:
                message = process.stderr.decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"FFprobe failed: {message or 'unknown error'}")
            return json.loads(process.stdout.decode("utf-8"))

        return await asyncio.to_thread(run_probe)
