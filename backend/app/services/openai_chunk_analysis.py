"""Execute, validate, persist and resume Phase 10 multimodal chunk analysis."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.core.config import Settings
from app.integrations.openai.client import OpenAIService, OpenAITextResult
from app.schemas.openai_phase10 import (
    Phase10AnalysisStatus,
    Phase10BatchStatus,
    Phase10ChunkAnalysis,
    Phase10ChunkStatus,
)
from app.services.image_resolver import Phase10ImageResolver
from app.services.openai_input import Phase10InputValidator
from app.services.openai_request_builder import OpenAIMultimodalRequestBuilder


SCHEMA_VERSION = "10.5"


class OpenAIChunkAnalysisService:
    """Run prepared multimodal batches and persist resumable chunk results."""

    def __init__(
        self,
        settings: Settings,
        openai_service: OpenAIService,
        validator: Phase10InputValidator | None = None,
        resolver: Phase10ImageResolver | None = None,
        request_builder: OpenAIMultimodalRequestBuilder | None = None,
    ) -> None:
        self._settings = settings
        self._openai = openai_service
        self._validator = validator or Phase10InputValidator(settings)
        self._resolver = resolver or Phase10ImageResolver(settings)
        self._builder = request_builder or OpenAIMultimodalRequestBuilder(settings)

    def analysis_directory(self, video_id: str) -> Path:
        return self._validator.video_directory(video_id) / "openai_analysis"

    def load_status(self, video_id: str) -> Phase10AnalysisStatus | None:
        """Load persisted overall status for API polling and restart recovery."""
        path = self.analysis_directory(video_id) / "processing_status.json"
        if not path.is_file():
            return None
        return self._load_status(path, video_id)

    def load_chunk_analysis(self, video_id: str, chunk_id: str) -> dict[str, Any] | None:
        """Load and validate a completed or partial persisted chunk artifact."""
        path = self.analysis_directory(video_id) / "chunk_analyses" / f"{chunk_id}.json"
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            Phase10ChunkAnalysis.model_validate(payload)
            return payload
        except (json.JSONDecodeError, OSError, ValidationError):
            return None

    async def run(
        self,
        video_id: str,
        retry_failed: bool = True,
        chunk_id: str | None = None,
        batch_index: int | None = None,
    ) -> Phase10AnalysisStatus:
        validated = await self._validator.validate(video_id)
        resolved = self._resolver.resolve(validated)
        prepared = self._builder.build_all(validated, resolved)

        directory = self.analysis_directory(video_id)
        self._atomic_mkdir(directory)

        prepared_by_chunk: dict[str, list[Any]] = {}
        for request in prepared:
            prepared_by_chunk.setdefault(request.metadata.chunk_id, []).append(request)

        status = self._load_status(directory / "processing_status.json", video_id)
        if status.status not in {"completed", "partially_completed"}:
            status.status = "processing"
        status.total_chunks = len(validated.chunks)
        status.total_batches = sum(len(items) for items in prepared_by_chunk.values())
        status.started_at = status.started_at or self._now()

        existing_chunk_status = {item.chunk_id: item for item in status.chunks}
        status.chunks = []

        for chunk in sorted(
            validated.chunks,
            key=lambda item: (item.time_range.split(" - ", 1)[0], item.chunk_id),
        ):
            if chunk_id is not None and chunk.chunk_id != chunk_id:
                existing = existing_chunk_status.get(chunk.chunk_id)
                if existing is not None:
                    status.chunks.append(existing)
                continue
            chunk_requests = prepared_by_chunk.get(chunk.chunk_id, [])
            chunk_status = existing_chunk_status.get(chunk.chunk_id)
            if chunk_status is None:
                chunk_status = Phase10ChunkStatus(
                    chunk_id=chunk.chunk_id,
                    status="pending",
                    total_batches=len(chunk_requests),
                    batches=[
                        Phase10BatchStatus(
                            batch_index=request.metadata.batch_index,
                            status="pending",
                            frame_ids=request.metadata.frame_ids,
                        )
                        for request in chunk_requests
                    ],
                )

            chunk_status.total_batches = len(chunk_requests)
            chunk_status.started_at = chunk_status.started_at or self._now()

            if self._chunk_is_persisted(directory, chunk.chunk_id):
                chunk_status.status = "completed"
                completed_batch_count = len(chunk_requests)
                chunk_status.successful_batches = completed_batch_count
                chunk_status.failed_batches = 0
                status.chunks.append(chunk_status)
                continue

            if chunk_status.status == "completed":
                chunk_status.status = "processing"

            chunk_status.status = "processing"
            successful: list[Phase10ChunkAnalysis] = []

            resolved_chunk = next(
                (item for item in resolved.chunks if item.chunk_id == chunk.chunk_id),
                None,
            )
            allowed_frame_ids = {
                image.frame_id
                for image in resolved_chunk.images
                if resolved_chunk is not None
            } if resolved_chunk is not None else set()

            for request in chunk_requests:
                if batch_index is not None and request.metadata.batch_index != batch_index:
                    if self._batch_is_persisted(directory, chunk.chunk_id, request.metadata.batch_index):
                        persisted = self._load_batch(
                            directory,
                            chunk.chunk_id,
                            request.metadata.batch_index,
                        )
                        try:
                            successful.append(
                                Phase10ChunkAnalysis.model_validate(persisted["analysis"])
                            )
                        except (KeyError, ValidationError):
                            pass
                    continue
                batch_status = next(
                    (
                        item
                        for item in chunk_status.batches
                        if item.batch_index == request.metadata.batch_index
                    ),
                    None,
                )
                if batch_status is None:
                    batch_status = Phase10BatchStatus(
                        batch_index=request.metadata.batch_index,
                        status="pending",
                        frame_ids=request.metadata.frame_ids,
                    )
                    chunk_status.batches.append(batch_status)

                batch_status.frame_ids = request.metadata.frame_ids

                if batch_status.status == "completed" and self._batch_is_persisted(directory, chunk.chunk_id, request.metadata.batch_index):
                    persisted = self._load_batch(directory, chunk.chunk_id, request.metadata.batch_index)
                    try:
                        successful.append(
                            Phase10ChunkAnalysis.model_validate(persisted["analysis"])
                        )
                    except ValidationError:
                        batch_status.status = "pending"
                        batch_status.error_category = "invalid_persisted_batch"
                        batch_status.error_message = "Completed batch artifact was invalid and must be retried."
                    else:
                        continue

                if batch_status.status == "failed" and not retry_failed:
                    continue

                batch_status.status = "processing"
                batch_status.started_at = batch_status.started_at or self._now()
                batch_status.last_attempt_at = self._now()
                batch_status.retry_count += 1
                chunk_status.retry_count += 1
                chunk_status.last_attempt_at = batch_status.last_attempt_at
                self._save_status(directory, status, chunk_status)

                try:
                    result = self._openai.create_multimodal_response(
                        input_items=request.input_items,
                        text_format=self._text_format(),
                        model=request.metadata.model,
                    )
                    analysis = self._parse_and_validate_result(
                        result=result,
                        video_id=video_id,
                        chunk_id=chunk.chunk_id,
                        time_range=chunk.time_range,
                        allowed_frame_ids=allowed_frame_ids,
                    )

                    batch_payload = {
                        "schema_version": "10.5-batch",
                        "video_id": video_id,
                        "chunk_id": chunk.chunk_id,
                        "batch_index": request.metadata.batch_index,
                        "frame_ids": request.metadata.frame_ids,
                        "analysis": analysis.model_dump(mode="json"),
                        "usage": result.usage.model_dump(mode="json"),
                    }
                    self._atomic_json(
                        self._batch_path(directory, chunk.chunk_id, request.metadata.batch_index),
                        batch_payload,
                    )

                    batch_status.status = "completed"
                    batch_status.completed_at = self._now()
                    batch_status.error_category = None
                    batch_status.error_message = None
                    successful.append(analysis)
                    status.total_api_requests += 1
                    status.usage = self._merge_usage(status.usage, result.usage.model_dump(mode="json"))

                except Exception as exc:
                    batch_status.status = "failed"
                    batch_status.error_category = self._error_category(exc)
                    batch_status.error_message = str(exc)
                    chunk_status.last_attempt_at = self._now()

                chunk_status.successful_batches = sum(
                    1 for item in chunk_status.batches if item.status == "completed"
                )
                chunk_status.failed_batches = sum(
                    1 for item in chunk_status.batches if item.status == "failed"
                )
                self._save_status(directory, status, chunk_status)

            if len(successful) == len(chunk_requests) and chunk_requests:
                final = self._merge_chunk_analyses(chunk, successful)
                final_usage = self._usage_for_chunk(directory, chunk.chunk_id)
                final_payload = final.model_dump(mode="json")
                final_payload["successful_batches"] = len(successful)
                final_payload["failed_batches"] = 0
                final_payload["usage"] = final_usage
                self._atomic_json(
                    directory / "chunk_analyses" / f"{chunk.chunk_id}.json",
                    final_payload,
                )
                chunk_status.status = "completed"
                chunk_status.completed_at = self._now()
                chunk_status.error_category = None
                chunk_status.error_message = None
            elif successful:
                final = self._merge_chunk_analyses(chunk, successful)
                final_usage = self._usage_for_chunk(directory, chunk.chunk_id)
                final_payload = final.model_dump(mode="json")
                final_payload["successful_batches"] = len(successful)
                final_payload["failed_batches"] = chunk_status.failed_batches
                final_payload["usage"] = final_usage
                final_payload["partial"] = True
                self._atomic_json(
                    directory / "chunk_analyses" / f"{chunk.chunk_id}.json",
                    final_payload,
                )
                chunk_status.status = "partially_completed"
                chunk_status.completed_at = None
                chunk_status.error_category = "partial_chunk_analysis"
                chunk_status.error_message = "One or more batches failed; only successful batch evidence was merged."
            else:
                chunk_status.status = "failed"
                chunk_status.completed_at = None
                chunk_status.error_category = chunk_status.error_category or "batch_execution_failed"
                chunk_status.error_message = chunk_status.error_message or "No batches completed successfully."

            status.chunks.append(chunk_status)
            self._save_status(directory, status, chunk_status)

        status.completed_chunks = sum(1 for item in status.chunks if item.status == "completed")
        status.partially_completed_chunks = sum(1 for item in status.chunks if item.status == "partially_completed")
        status.failed_chunks = sum(1 for item in status.chunks if item.status == "failed")
        status.pending_chunks = sum(1 for item in status.chunks if item.status == "pending")
        status.total_batches = sum(item.total_batches for item in status.chunks)
        status.successful_batches = sum(item.successful_batches for item in status.chunks)
        status.failed_batches = sum(item.failed_batches for item in status.chunks)

        if status.completed_chunks == status.total_chunks:
            status.status = "completed"
            status.completed_at = self._now()
        elif status.completed_chunks + status.partially_completed_chunks > 0:
            status.status = "partially_completed"
            status.completed_at = None
        else:
            status.status = "failed"
            status.completed_at = None

        self._save_status(directory, status)

        manifest = {
            "schema_version": "10.6",
            "video_id": video_id,
            "analysis_status": status.status,
            "chunk_count": status.total_chunks,
            "completed_chunk_count": status.completed_chunks,
            "partially_completed_chunk_count": status.partially_completed_chunks,
            "failed_chunk_count": status.failed_chunks,
            "chunk_analyses": [
                {
                    "chunk_id": item.chunk_id,
                    "status": item.status,
                    "artifact_path": f"chunk_analyses/{item.chunk_id}.json"
                    if item.status in {"completed", "partially_completed"}
                    else None,
                }
                for item in status.chunks
            ],
            "usage": status.usage,
            "updated_at": self._now(),
        }
        self._atomic_json(directory / "analysis_manifest.json", manifest)
        return status

    def _text_format(self) -> dict[str, Any]:
        schema = Phase10ChunkAnalysis.model_json_schema()
        self._normalize_strict_schema(schema)
        return {
            "type": "json_schema",
            "name": "lecture_chunk_analysis",
            "strict": True,
            "schema": schema,
        }

    @classmethod
    def _normalize_strict_schema(cls, schema: dict[str, Any]) -> None:
        """Normalize a Pydantic schema to the strict Structured Outputs subset."""
        for key in ("$defs", "definitions"):
            definitions = schema.get(key)
            if isinstance(definitions, dict):
                for definition in definitions.values():
                    if isinstance(definition, dict):
                        cls._normalize_strict_node(definition)
        cls._normalize_strict_node(schema)

    @classmethod
    def _normalize_strict_node(cls, node: dict[str, Any]) -> None:
        if "const" in node:
            node["enum"] = [node.pop("const")]
        node.pop("default", None)

        properties = node.get("properties")
        if node.get("type") == "object" and isinstance(properties, dict):
            node["additionalProperties"] = False
            node["required"] = list(properties)
            for value in properties.values():
                if isinstance(value, dict):
                    cls._normalize_strict_node(value)

        items = node.get("items")
        if isinstance(items, dict):
            cls._normalize_strict_node(items)

        for union_key in ("anyOf", "allOf", "oneOf"):
            variants = node.get(union_key)
            if isinstance(variants, list):
                for variant in variants:
                    if isinstance(variant, dict):
                        cls._normalize_strict_node(variant)

    def _parse_and_validate_result(
        self,
        result: OpenAITextResult,
        video_id: str,
        chunk_id: str,
        time_range: str,
        allowed_frame_ids: set[str],
    ) -> Phase10ChunkAnalysis:
        try:
            payload = json.loads(result.text)
        except json.JSONDecodeError as exc:
            raise ValueError("OpenAI returned malformed JSON output.") from exc

        try:
            analysis = Phase10ChunkAnalysis.model_validate(payload)
        except ValidationError as exc:
            raise ValueError("OpenAI output failed structured Phase 10.5 validation.") from exc

        if analysis.video_id != video_id:
            raise ValueError("OpenAI output video_id does not match the requested video.")
        if analysis.chunk_id != chunk_id:
            raise ValueError("OpenAI output chunk_id does not match the requested chunk.")
        if analysis.time_range != time_range:
            raise ValueError("OpenAI output time_range does not match the requested chunk.")

        for source in analysis.timestamps_and_sources:
            unknown = [frame_id for frame_id in source.frame_ids if frame_id not in allowed_frame_ids]
            if unknown:
                raise ValueError(
                    "OpenAI output references frame IDs outside the resolved chunk evidence: "
                    + ", ".join(sorted(unknown))
                )

        return analysis

    def _merge_chunk_analyses(
        self,
        chunk: Any,
        analyses: list[Phase10ChunkAnalysis],
    ) -> Phase10ChunkAnalysis:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "video_id": chunk.video_id,
            "chunk_id": chunk.chunk_id,
            "time_range": chunk.time_range,
            "topics": self._merge_unique_strings(analyses, "topics"),
            "concepts": self._merge_unique_dicts(analyses, "concepts"),
            "lecture_evidence": self._merge_unique_dicts(analyses, "lecture_evidence"),
            "supplementary_explanation": self._merge_unique_dicts(analyses, "supplementary_explanation"),
            "technical_explanations": self._merge_unique_strings(analyses, "technical_explanations"),
            "examples_and_code": self._merge_unique_strings(analyses, "examples_and_code"),
            "visual_analysis": self._merge_unique_dicts(analyses, "visual_analysis"),
            "relationships": self._merge_unique_dicts(analyses, "relationships"),
            "tradeoffs_and_best_practices": self._merge_unique_strings(analyses, "tradeoffs_and_best_practices"),
            "timestamps_and_sources": self._merge_unique_models(analyses, "timestamps_and_sources"),
            "uncertainties": self._merge_unique_strings(analyses, "uncertainties"),
            "revision_questions": self._merge_unique_strings(analyses, "revision_questions"),
        }
        return Phase10ChunkAnalysis.model_validate(payload)

    @staticmethod
    def _merge_unique_strings(analyses: list[Phase10ChunkAnalysis], field: str) -> list[str]:
        merged: list[str] = []
        seen: set[str] = set()
        for analysis in analyses:
            for item in getattr(analysis, field):
                if item not in seen:
                    seen.add(item)
                    merged.append(item)
        return merged

    @staticmethod
    def _merge_unique_dicts(analyses: list[Phase10ChunkAnalysis], field: str) -> list[dict]:
        merged: list[dict] = []
        seen: set[str] = set()
        for analysis in analyses:
            for item in getattr(analysis, field):
                value = item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                key = json.dumps(value, sort_keys=True, ensure_ascii=False)
                if key not in seen:
                    seen.add(key)
                    merged.append(value)
        return merged

    @staticmethod
    def _merge_unique_models(analyses: list[Phase10ChunkAnalysis], field: str) -> list[Any]:
        merged: list[Any] = []
        seen: set[str] = set()
        for analysis in analyses:
            for item in getattr(analysis, field):
                key = json.dumps(item.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
                if key not in seen:
                    seen.add(key)
                    merged.append(item)
        return merged

    def _chunk_is_persisted(self, directory: Path, chunk_id: str) -> bool:
        path = directory / "chunk_analyses" / f"{chunk_id}.json"
        if not path.is_file():
            return False
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            Phase10ChunkAnalysis.model_validate(payload)
            return not payload.get("partial", False)
        except (json.JSONDecodeError, OSError, ValidationError):
            return False

    def _batch_is_persisted(self, directory: Path, chunk_id: str, batch_index: int) -> bool:
        path = self._batch_path(directory, chunk_id, batch_index)
        if not path.is_file():
            return False
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            Phase10ChunkAnalysis.model_validate(payload["analysis"])
            return True
        except (json.JSONDecodeError, KeyError, OSError, ValidationError):
            return False

    def _load_batch(self, directory: Path, chunk_id: str, batch_index: int) -> dict[str, Any]:
        path = self._batch_path(directory, chunk_id, batch_index)
        return json.loads(path.read_text(encoding="utf-8"))

    def _usage_for_chunk(self, directory: Path, chunk_id: str) -> dict[str, Any]:
        batch_directory = directory / "batch_analyses" / chunk_id
        usage: dict[str, Any] = {}
        if not batch_directory.is_dir():
            return usage
        for path in sorted(batch_directory.glob("batch_*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                usage = self._merge_usage(usage, payload.get("usage", {}))
            except (json.JSONDecodeError, OSError):
                continue
        return usage

    @staticmethod
    def _merge_usage(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
        numeric_fields = (
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "input_cached_tokens",
            "output_reasoning_tokens",
        )
        merged = dict(existing)
        merged["request_count"] = int(existing.get("request_count", 0)) + int(incoming.get("request_count", 1))
        for field in numeric_fields:
            value = incoming.get(field)
            if isinstance(value, int):
                merged[field] = int(existing.get(field, 0)) + value
        duration = incoming.get("duration_seconds")
        if isinstance(duration, (int, float)):
            merged["duration_seconds"] = float(existing.get("duration_seconds", 0.0)) + float(duration)
        if incoming.get("model"):
            merged.setdefault("models", {})
            model = str(incoming["model"])
            merged["models"][model] = int(merged["models"].get(model, 0)) + 1
            merged.setdefault("model", model)
        return merged

    def _save_status(
        self,
        directory: Path,
        status: Phase10AnalysisStatus,
        chunk_status: Phase10ChunkStatus | None = None,
    ) -> None:
        if chunk_status is not None:
            replacement = {
                item.chunk_id: item
                for item in status.chunks
            }
            replacement[chunk_status.chunk_id] = chunk_status
            status.chunks = list(replacement.values())

        status.completed_chunks = sum(1 for item in status.chunks if item.status == "completed")
        status.partially_completed_chunks = sum(1 for item in status.chunks if item.status == "partially_completed")
        status.failed_chunks = sum(1 for item in status.chunks if item.status == "failed")
        status.pending_chunks = sum(1 for item in status.chunks if item.status in {"pending", "processing"})
        status.successful_batches = sum(item.successful_batches for item in status.chunks)
        status.failed_batches = sum(item.failed_batches for item in status.chunks)
        self._atomic_json(directory / "processing_status.json", status.model_dump(mode="json"))

    def _load_status(self, path: Path, video_id: str) -> Phase10AnalysisStatus:
        if not path.is_file():
            return Phase10AnalysisStatus(video_id=video_id, status="pending")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return Phase10AnalysisStatus.model_validate(payload)
        except (json.JSONDecodeError, OSError, ValidationError):
            return Phase10AnalysisStatus(video_id=video_id, status="pending")

    def _batch_path(self, directory: Path, chunk_id: str, batch_index: int) -> Path:
        return directory / "batch_analyses" / chunk_id / f"batch_{batch_index:03d}.json"

    @staticmethod
    def _atomic_mkdir(directory: Path) -> None:
        (directory / "chunk_analyses").mkdir(parents=True, exist_ok=True)
        (directory / "batch_analyses").mkdir(parents=True, exist_ok=True)

    def _atomic_json(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}.tmp")
        temporary.write_text(
            json.dumps(
                payload,
                ensure_ascii=False,
                indent=2,
                default=lambda value: value.isoformat() if isinstance(value, datetime) else str(value),
            ),
            encoding="utf-8",
        )
        temporary.replace(path)

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _error_category(exc: Exception) -> str:
        name = exc.__class__.__name__
        if "Authentication" in name:
            return "authentication"
        if "RateLimit" in name:
            return "rate_limit"
        if "Timeout" in name:
            return "timeout"
        if "Invalid" in name:
            return "invalid_request"
        if "Temporary" in name:
            return "temporary"
        if isinstance(exc, ValueError):
            return "invalid_response"
        return "unexpected"
