"""Job and uploaded video API response schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class VideoUploadResponse(BaseModel):
    """Metadata returned after a video is safely staged on local storage."""

    video_id: str
    filename: str
    file_size: int
    status: Literal["uploaded"]
