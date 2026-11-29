"""Unit tests for video upload validation helpers."""

from __future__ import annotations

from io import BytesIO

import pytest

from app.domain.exceptions import ValidationError
from app.services.video.staging import _matches_container, sanitize_filename


def test_sanitize_filename_removes_client_path() -> None:
    assert sanitize_filename(r"C:\\private\\lecture.mp4") == "lecture.mp4"


def test_sanitize_filename_rejects_empty_name() -> None:
    with pytest.raises(ValidationError):
        sanitize_filename("../")


def test_container_signature_must_match_extension_type() -> None:
    valid_mp4_header = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"
    assert _matches_container(BytesIO(valid_mp4_header), "iso-bmff", len(valid_mp4_header))
    assert not _matches_container(BytesIO(b"not a video file"), "iso-bmff", 16)


def test_mpeg_transport_stream_accepts_192_byte_packets() -> None:
    transport_stream = b"\x00\x00\x00\x00\x47" + (b"\x00" * 187)
    transport_stream += b"\x00\x00\x00\x00\x47" + (b"\x00" * 187)
    assert _matches_container(BytesIO(transport_stream), "mpeg-ts", len(transport_stream))