"""Focused tests for Phase 11 gathering, synthesis, and persistence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services.phase11_synthesis import Phase11SynthesisService
from tests.phase11_support import FakeOpenAIService, build_video_artifacts


@pytest.fixture
def phase11_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Phase11SynthesisService:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-only")
    monkeypatch.setenv("OPENAI_SYNTHESIS_INPUT_TOKEN_BUDGET", "32000")
    get_settings.cache_clear()
    yield Phase11SynthesisService(get_settings())
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_preflight_validates_and_orders_chunk_analyses(
    phase11_service: Phase11SynthesisService,
) -> None:
    build_video_artifacts(Path(phase11_service._settings.upload_directory), chunks=3)

    preflight = await phase11_service.preflight("a" * 32)
    gathered = await phase11_service._gather("a" * 32)

    assert preflight.ready is True
    assert preflight.evidence_completeness == "complete"
    assert preflight.expected_chunks == 3
    assert gathered.usable_ids == ["CHUNK-000001", "CHUNK-000002", "CHUNK-000003"]
    assert preflight.planned_strategy == "single_request"


@pytest.mark.asyncio
async def test_preflight_blocks_when_phase91_artifacts_are_missing(
    phase11_service: Phase11SynthesisService,
) -> None:
    video_directory = build_video_artifacts(
        Path(phase11_service._settings.upload_directory),
    )
    (video_directory / "ai_input" / "image_manifest.json").unlink()

    preflight = await phase11_service.preflight("a" * 32)

    assert preflight.ready is False
    assert preflight.planned_strategy == "blocked"
    assert any("Phase 9.1" in warning for warning in preflight.warnings)


@pytest.mark.asyncio
async def test_preflight_reports_missing_analysis_and_failed_chunks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    settings = get_settings()
    build_video_artifacts(
        Path(settings.upload_directory),
        chunks=3,
        missing_analysis={2},
        analysis_status="failed",
    )
    service = Phase11SynthesisService(settings)

    preflight = await service.preflight("a" * 32)

    assert preflight.ready is False
    assert "CHUNK-000001" in preflight.failed_chunk_ids
    assert "CHUNK-000002" in preflight.missing_chunk_ids
    assert preflight.usable_chunks == 1
    get_settings.cache_clear()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("invalid_analysis", "wrong_video_id"),
    [({1}, set()), (set(), {1})],
)
async def test_preflight_rejects_invalid_schema_and_video_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    invalid_analysis: set[int],
    wrong_video_id: set[int],
) -> None:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    settings = get_settings()
    build_video_artifacts(
        Path(settings.upload_directory),
        chunks=1,
        invalid_analysis=invalid_analysis,
        wrong_video_id=wrong_video_id,
    )

    preflight = await Phase11SynthesisService(settings).preflight("a" * 32)

    assert preflight.ready is False
    assert preflight.invalid_chunk_ids == ["CHUNK-000001"]
    assert preflight.source_reference_errors
    get_settings.cache_clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["chunk_identity", "frame_reference"])
async def test_preflight_rejects_invalid_chunk_and_frame_references(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    damage: str,
) -> None:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    settings = get_settings()
    video_directory = build_video_artifacts(Path(settings.upload_directory), chunks=1)
    analysis_path = (
        video_directory
        / "openai_analysis"
        / "chunk_analyses"
        / "CHUNK-000001.json"
    )
    payload = json.loads(analysis_path.read_text(encoding="utf-8"))
    if damage == "chunk_identity":
        payload["chunk_id"] = "CHUNK-999999"
    else:
        payload["timestamps_and_sources"][0]["frame_ids"] = ["F-999999"]
    analysis_path.write_text(json.dumps(payload), encoding="utf-8")

    preflight = await Phase11SynthesisService(settings).preflight("a" * 32)

    assert preflight.ready is False
    assert preflight.invalid_chunk_ids == ["CHUNK-000001"]
    assert preflight.source_reference_errors
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_partial_synthesis_discloses_missing_evidence_and_keeps_source_index(
    phase11_service: Phase11SynthesisService,
) -> None:
    build_video_artifacts(
        Path(phase11_service._settings.upload_directory),
        chunks=2,
        analysis_status="failed",
    )
    fake = FakeOpenAIService()
    phase11_service._openai = fake
    preflight = await phase11_service.preflight("a" * 32, allow_partial=True)
    status = phase11_service.begin("a" * 32, preflight, allow_partial=True)

    result = await phase11_service.run("a" * 32, allow_partial=True)
    artifact = phase11_service.load_artifact("a" * 32)

    assert status.status == "processing"
    assert result.status == "partial"
    assert artifact is not None
    assert artifact.incomplete_chunk_ids == ["CHUNK-000001"]
    assert any(
        item.category == "evidence_gap"
        for item in artifact.content.uncertainties_and_evidence_gaps
    )
    assert artifact.content.source_index[0].frame_ids == ["F-000002"]


@pytest.mark.asyncio
async def test_success_consolidates_duplicate_concepts_and_preserves_unique_details(
    phase11_service: Phase11SynthesisService,
) -> None:
    video_directory = build_video_artifacts(
        Path(phase11_service._settings.upload_directory),
        chunks=2,
    )
    source_files = [
        video_directory / "evidence_chunks.json",
        video_directory / "ai_input" / "ai_input_chunks.json",
        video_directory / "ai_input" / "image_manifest.json",
        video_directory / "openai_analysis" / "analysis_manifest.json",
        video_directory / "openai_analysis" / "processing_status.json",
        *sorted((video_directory / "openai_analysis" / "chunk_analyses").glob("*.json")),
    ]
    source_hashes_before = [_sha256(path) for path in source_files]
    fake = FakeOpenAIService()
    phase11_service._openai = fake
    preflight = await phase11_service.preflight("a" * 32)
    started = phase11_service.begin("a" * 32, preflight, allow_partial=False)

    status = await phase11_service.run("a" * 32, allow_partial=False)
    artifact = phase11_service.load_artifact("a" * 32)

    assert status.status == "completed"
    assert artifact is not None and artifact.generation == 1
    assert [concept.name for concept in artifact.content.concepts] == ["Redis"]
    assert artifact.content.concepts[0].technical_internals == [
        "Unique technical detail 1.",
        "Unique technical detail 2.",
    ]
    assert len(artifact.content.source_index) == 2
    assert artifact.content.recommended_improved_diagrams[0].classification == (
        "ai_recommended_improvement"
    )
    assert artifact.usage.api_requests == 1
    assert artifact.usage.input_tokens == 11
    assert fake.calls[0]["text_format"]["strict"] is True
    assert "Consolidate repeated explanations" in fake.calls[0]["instructions"]
    assert started.api_requests == 0

    assert source_hashes_before == [_sha256(path) for path in source_files]


@pytest.mark.asyncio
async def test_regeneration_failure_retains_previous_valid_synthesis(
    phase11_service: Phase11SynthesisService,
) -> None:
    build_video_artifacts(Path(phase11_service._settings.upload_directory))
    phase11_service._openai = FakeOpenAIService()
    preflight = await phase11_service.preflight("a" * 32)
    phase11_service.begin("a" * 32, preflight, allow_partial=False)
    first = await phase11_service.run("a" * 32, allow_partial=False)
    assert first.status == "completed"

    canonical = phase11_service.synthesis_directory("a" * 32) / "lecture_synthesis.json"
    previous_bytes = canonical.read_bytes()
    phase11_service._openai = FakeOpenAIService(invalid_response=True)
    regenerate_preflight = await phase11_service.preflight("a" * 32)
    phase11_service.begin(
        "a" * 32,
        regenerate_preflight,
        allow_partial=False,
        regenerate=True,
    )

    failed = await phase11_service.run("a" * 32, allow_partial=False)

    assert failed.status == "failed"
    assert failed.artifact_available is True
    assert canonical.read_bytes() == previous_bytes


@pytest.mark.asyncio
async def test_restart_recovers_stale_processing_status(
    phase11_service: Phase11SynthesisService,
) -> None:
    build_video_artifacts(Path(phase11_service._settings.upload_directory))
    preflight = await phase11_service.preflight("a" * 32)
    phase11_service.begin("a" * 32, preflight, allow_partial=False)
    lock_path = phase11_service._lock_path("a" * 32)
    lock_path.unlink()

    recovered = Phase11SynthesisService(phase11_service._settings).load_status("a" * 32)

    assert recovered is not None
    assert recovered.status == "failed"
    assert recovered.last_error == "Synthesis was interrupted before completion."
    assert not lock_path.exists()


@pytest.mark.asyncio
async def test_hierarchical_synthesis_keeps_all_chunk_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-only")
    monkeypatch.setenv("OPENAI_SYNTHESIS_INPUT_TOKEN_BUDGET", "8000")
    get_settings.cache_clear()
    settings = get_settings()
    video_directory = build_video_artifacts(Path(settings.upload_directory), chunks=4)
    for index in range(1, 5):
        path = (
            video_directory
            / "openai_analysis"
            / "chunk_analyses"
            / f"CHUNK-{index:06d}.json"
        )
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["technical_explanations"] = [f"Unique internals {index}. " + ("x" * 5000)]
        path.write_text(json.dumps(payload), encoding="utf-8")

    fake = FakeOpenAIService()
    service = Phase11SynthesisService(settings, fake)
    preflight = await service.preflight("a" * 32)
    status = service.begin("a" * 32, preflight, allow_partial=False)
    result = await service.run("a" * 32, allow_partial=False)
    artifact = service.load_artifact("a" * 32)

    assert preflight.planned_strategy == "hierarchical"
    assert result.status == "completed", result.last_error
    assert len(fake.calls) >= 3
    assert artifact is not None
    combined_details = " ".join(artifact.content.concepts[0].technical_internals)
    for index in range(1, 5):
        assert f"Unique internals {index}." in combined_details
    assert status.status == "processing"
    get_settings.cache_clear()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_write_json_retries_transient_windows_replace_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destination = tmp_path / "synthesis_status.json"
    destination.write_text('{"status":"processing"}\n', encoding="utf-8")
    original_replace = Path.replace
    replace_calls = 0

    def replace_once_after_lock(self: Path, target: Path) -> Path:
        nonlocal replace_calls
        replace_calls += 1
        if replace_calls == 1:
            raise PermissionError("The destination is temporarily locked.")
        return original_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace_once_after_lock)
    monkeypatch.setattr("app.services.phase11_synthesis.time.sleep", lambda _: None)

    Phase11SynthesisService._write_json(destination, {"status": "failed"})

    assert replace_calls == 2
    assert json.loads(destination.read_text(encoding="utf-8")) == {"status": "failed"}
    assert list(tmp_path.glob(".*.tmp")) == []
