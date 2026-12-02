"""Phase 10.4 multimodal request preparation without API execution or persistence."""

from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.integrations.openai.prompts import (
    PROMPT_TEMPLATE_VERSION,
    multimodal_evidence_instructions,
)
from app.schemas.openai_phase10 import (
    Phase10ChunkResolvedImages,
    Phase10InputChunk,
    Phase10InputValidation,
    Phase10PreparedRequest,
    Phase10RequestMetadata,
    Phase10RequestPreview,
    Phase10ResolvedImageManifest,
)


class OpenAIMultimodalRequestBuilder:
    """Build SDK-compatible text/image request batches in memory."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def build_all(
        self,
        validated_input: Phase10InputValidation,
        resolved_images: Phase10ResolvedImageManifest,
    ) -> list[Phase10PreparedRequest]:
        requests: list[Phase10PreparedRequest] = []

        resolved_by_chunk = {
            chunk.chunk_id: chunk
            for chunk in resolved_images.chunks
        }

        for chunk in sorted(
            validated_input.chunks,
            key=lambda item: (
                self._parse_timestamp(item.time_range.split(" - ", 1)[0]),
                item.chunk_id,
            ),
        ):
            resolved_chunk = resolved_by_chunk.get(chunk.chunk_id)
            requests.extend(
                self.build_chunk(chunk, resolved_chunk)
            )

        return requests

    def build_chunk(
        self,
        chunk: Phase10InputChunk,
        resolved_chunk: Phase10ChunkResolvedImages | None,
    ) -> list[Phase10PreparedRequest]:
        resolved_images = []
        if resolved_chunk is not None:
            resolved_images = [
                image
                for image in sorted(
                    resolved_chunk.images,
                    key=lambda item: (
                        self._parse_timestamp(item.frame_timestamp),
                        int(item.frame_id.split("-")[-1])
                        if item.frame_id.split("-")[-1].isdigit()
                        else 0,
                        item.frame_id,
                    ),
                )
                if image.validation_status == "resolved"
                and image.resolved_local_path
            ]

        batch_size = self._settings.openai_image_batch_size
        if resolved_images:
            image_batches = [
                resolved_images[index:index + batch_size]
                for index in range(0, len(resolved_images), batch_size)
            ]
        else:
            image_batches = [[]]

        prepared_requests: list[Phase10PreparedRequest] = []
        for batch_index, image_batch in enumerate(image_batches, start=1):
            associated_segments = self._associate_transcript(chunk, image_batch)
            transcript_range = self._batch_transcript_range(chunk, associated_segments)

            frame_ids = [image.frame_id for image in image_batch]
            frame_timestamps = [image.frame_timestamp for image in image_batch]

            text_sections = [
                "Phase 10.4 prepared lecture evidence batch.",
                f"Video ID: {chunk.video_id}",
                f"Chunk ID: {chunk.chunk_id}",
                f"Chunk time range: {chunk.time_range}",
                f"Batch transcript time range: {transcript_range}",
                f"Batch index: {batch_index}",
                "",
                "Timestamped transcript segments:",
            ]

            if associated_segments:
                for segment in associated_segments:
                    text_sections.append(
                        f"- [{segment.start} - {segment.end}] {segment.text}"
                    )
            else:
                text_sections.append("- No transcript segments associated with this batch.")

            if image_batch:
                visual_by_id = {
                    visual.frame_id: visual
                    for visual in chunk.visual_evidence
                }
                text_sections.extend(["", "Visual evidence:"])
                for image in image_batch:
                    visual = visual_by_id.get(image.frame_id)
                    ocr_text = visual.ocr_text if visual is not None else ""
                    text_sections.append(
                        f"- Frame {image.frame_id} at {image.frame_timestamp}"
                    )
                    text_sections.append(
                        f"  OCR supporting text: {ocr_text if ocr_text else 'No OCR text available.'}"
                    )

            text_sections.extend([
                "",
                "Source rule: Use these transcript, OCR and visual evidence together.",
                "Preserve frame IDs and timestamps in any analysis.",
            ])

            content: list[dict[str, Any]] = [
                {
                    "type": "input_text",
                    "text": "\n".join(text_sections),
                }
            ]

            for image in image_batch:
                base64_data = self._encode_image_data_url(image.resolved_local_path)
                content.append({
                    "type": "input_image",
                    "detail": self._settings.openai_image_detail,
                    "image_url": base64_data,
                })

            input_items: list[dict[str, Any]] = [
                {
                    "role": "developer",
                    "content": multimodal_evidence_instructions(),
                },
                {
                    "role": "user",
                    "content": content,
                },
            ]

            metadata = Phase10RequestMetadata(
                video_id=chunk.video_id,
                chunk_id=chunk.chunk_id,
                batch_index=batch_index,
                model=self._settings.openai_model,
                transcript_time_range=transcript_range,
                frame_ids=frame_ids,
                frame_timestamps=frame_timestamps,
                image_count=len(image_batch),
                image_detail=self._settings.openai_image_detail,
                prompt_template_version=PROMPT_TEMPLATE_VERSION,
            )

            prepared_requests.append(Phase10PreparedRequest(
                metadata=metadata,
                input_items=input_items,
            ))

        return prepared_requests

    def build_preview(
        self,
        prepared_requests: list[Phase10PreparedRequest],
    ) -> list[Phase10RequestPreview]:
        previews: list[Phase10RequestPreview] = []
        for prepared in prepared_requests:
            metadata = prepared.metadata

            transcript_segment_count = 0
            ocr_frame_count = 0
            for item in prepared.input_items:
                if item.get("role") != "user":
                    continue
                content_text = ""
                for content in item.get("content", []):
                    if content.get("type") == "input_text":
                        content_text = str(content.get("text", ""))
                        break
                for line in content_text.splitlines():
                    if line.startswith("- ["):
                        transcript_segment_count += 1
                    if line.startswith("- Frame "):
                        ocr_frame_count += 1

            previews.append(Phase10RequestPreview(
                video_id=metadata.video_id,
                chunk_id=metadata.chunk_id,
                batch_index=metadata.batch_index,
                model=metadata.model,
                transcript_time_range=metadata.transcript_time_range,
                frame_ids=metadata.frame_ids,
                frame_timestamps=metadata.frame_timestamps,
                image_count=metadata.image_count,
                image_detail=metadata.image_detail,
                prompt_template_version=metadata.prompt_template_version,
                transcript_segment_count=transcript_segment_count,
                ocr_frame_count=ocr_frame_count,
            ))
        return previews

    def _associate_transcript(
        self,
        chunk: Phase10InputChunk,
        image_batch: list,
    ):
        if not chunk.transcript:
            return []

        if not image_batch:
            return list(chunk.transcript)

        selected_ids: set[str] = set()
        selected = []

        for image in image_batch:
            timestamp = self._parse_timestamp(image.frame_timestamp)
            containing = None
            for segment in chunk.transcript:
                start = self._parse_timestamp(segment.start)
                end = self._parse_timestamp(segment.end)
                if start <= timestamp <= end:
                    containing = segment
                    break

            if containing is None:
                containing = min(
                    chunk.transcript,
                    key=lambda segment: min(
                        abs(timestamp - self._parse_timestamp(segment.start)),
                        abs(timestamp - self._parse_timestamp(segment.end)),
                    ),
                )

            key = (containing.start, containing.end, containing.text)
            if key not in selected_ids:
                selected_ids.add(key)
                selected.append(containing)

        selected.sort(key=lambda segment: (
            self._parse_timestamp(segment.start),
            self._parse_timestamp(segment.end),
            segment.text,
        ))
        return selected

    def _batch_transcript_range(
        self,
        chunk: Phase10InputChunk,
        segments,
    ) -> str:
        if segments:
            start = min(segment.start for segment in segments)
            end = max(segment.end for segment in segments)
            return f"{start} - {end}"
        return chunk.time_range

    @staticmethod
    def _encode_image_data_url(resolved_local_path: str) -> str:
        path = Path(resolved_local_path)
        if not path.is_file():
            raise FileNotFoundError(f"Resolved image file not found: {resolved_local_path}")

        data = path.read_bytes()
        mime_type, _ = mimetypes.guess_type(path.name)
        if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError(f"Unsupported resolved image MIME type: {mime_type}")
        encoded = base64.b64encode(data).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"

    @staticmethod
    def _parse_timestamp(timestamp: str) -> float:
        try:
            parts = timestamp.replace(",", ".").split(":")
            if len(parts) != 3:
                return 0.0
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        except (TypeError, ValueError):
            return 0.0
