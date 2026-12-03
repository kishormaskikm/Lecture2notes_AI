"""Unit tests for deterministic Phase 12 handoff generation."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Generator
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.domain.exceptions import NotFoundError
from app.services.phase12_handoff import Phase12HandoffService
from tests.phase11_support import build_video_artifacts
from tests.phase12_support import VIDEO_ID, persist_synthesis


@pytest.fixture
def phase12_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[Phase12HandoffService, None, None]:
    upload_directory = tmp_path / "uploads"
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_directory))
    get_settings.cache_clear()
    build_video_artifacts(upload_directory)
    persist_synthesis(upload_directory)
    service = Phase12HandoffService(get_settings())
    yield service
    get_settings.cache_clear()


def test_preflight_validates_phase11_synthesis(
    phase12_service: Phase12HandoffService,
) -> None:
    result = phase12_service.preflight(VIDEO_ID)

    assert result.ready is True
    assert result.synthesis_available is True
    assert result.synthesis_schema_version == "11.0"
    assert result.synthesis_generation == 3
    assert result.existing_handoff_available is False


def test_generate_renders_full_context_and_lecture_specific_prompt(
    phase12_service: Phase12HandoffService,
) -> None:
    result = phase12_service.generate(VIDEO_ID)
    context = phase12_service.load_file(VIDEO_ID, "lecture_context.md")
    prompt = phase12_service.load_file(VIDEO_ID, "claude_prompt.md")
    handoff_dir = phase12_service.handoff_directory(VIDEO_ID)

    assert result.status == "completed"
    assert result.source_synthesis_generation == 3
    assert "Lecture Overview" in context
    assert "Technical internals and mechanisms" in context
    assert 'redis.set("course:42", "notes")' in context
    assert "Application cache flow" in context
    assert "00:00:10.000 - 00:00:20.000" in context
    assert "CHUNK-000001" in context
    assert "F-000001" in context
    assert "AI-recommended improvement: Cache invalidation lifecycle" in context
    assert "Instructor evidence" in context
    assert "Supplementary AI explanation" in context
    assert "Eviction policy" in context
    assert "Synthesis Model and Usage Metadata" in context
    assert "Contradiction" in context
    assert "Source Index" in context

    assert "Redis cache" in prompt
    assert "Application cache flow" in prompt
    assert "Cache invalidation lifecycle" in prompt
    assert "Read `lecture_context.md` completely" in prompt
    assert "Excalidraw connector" in prompt
    assert "Do not redesign instructor diagrams unnecessarily" in prompt

    assert result.size_summary is not None
    assert result.size_summary.lecture_context.character_count == len(context)
    assert result.size_summary.claude_prompt.character_count == len(prompt)
    assert result.size_summary.lecture_context.approximate_token_count == math.ceil(
        len(context) / 4
    )
    assert result.size_summary.combined_character_count == len(context) + len(prompt)
    assert result.size_summary.combined_approximate_token_count == math.ceil(
        (len(context) + len(prompt)) / 4
    )
    assert sorted(path.name for path in handoff_dir.glob("*.md")) == [
        "claude_prompt.md",
        "lecture_context.md",
    ]
    assert (handoff_dir / "handoff_status.json").is_file()


def test_missing_or_invalid_synthesis_is_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(tmp_path / "uploads"))
    get_settings.cache_clear()
    service = Phase12HandoffService(get_settings())
    preflight = service.preflight(VIDEO_ID)
    assert preflight.ready is False
    assert "Complete Phase 11 first" in (preflight.warning or "")
    with pytest.raises(NotFoundError, match="Complete Phase 11"):
        service.generate(VIDEO_ID)

    synthesis_dir = tmp_path / "uploads" / VIDEO_ID / "phase11_synthesis"
    synthesis_dir.mkdir(parents=True)
    (synthesis_dir / "lecture_synthesis.json").write_text(
        json.dumps({"schema_version": "wrong"}),
        encoding="utf-8",
    )
    assert service.preflight(VIDEO_ID).ready is False
    with pytest.raises(NotFoundError, match="Complete Phase 11"):
        service.generate(VIDEO_ID)
    get_settings.cache_clear()


def test_regeneration_reuses_phase11_and_preserves_prior_artifacts(
    phase12_service: Phase12HandoffService,
) -> None:
    phase11_path = (
        phase12_service.handoff_directory(VIDEO_ID).parent
        / "phase11_synthesis"
        / "lecture_synthesis.json"
    )
    phase11_before = phase11_path.read_bytes()
    source_directory = phase11_path.parent.parent
    phase9_and_phase10_files = [
        source_directory / "evidence_chunks.json",
        source_directory / "ai_input" / "ai_input_chunks.json",
        source_directory / "ai_input" / "image_manifest.json",
        source_directory / "openai_analysis" / "analysis_manifest.json",
        source_directory / "openai_analysis" / "processing_status.json",
        *sorted(
            (source_directory / "openai_analysis" / "chunk_analyses").glob("*.json")
        ),
    ]
    previous_phase_hashes = [
        hashlib.sha256(path.read_bytes()).hexdigest()
        for path in phase9_and_phase10_files
    ]
    status = phase12_service.generate(VIDEO_ID)
    first_context = phase12_service.load_file(VIDEO_ID, "lecture_context.md")

    regenerated = phase12_service.generate(VIDEO_ID)

    assert status.generation == 1
    assert regenerated.generation == 2
    assert regenerated.last_successful_generation == 2
    assert phase11_path.read_bytes() == phase11_before
    assert previous_phase_hashes == [
        hashlib.sha256(path.read_bytes()).hexdigest()
        for path in phase9_and_phase10_files
    ]
    assert phase12_service.load_file(VIDEO_ID, "lecture_context.md") == first_context


def test_failed_regeneration_retains_both_previous_files(
    phase12_service: Phase12HandoffService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phase12_service.generate(VIDEO_ID)
    paths = [
        phase12_service.handoff_directory(VIDEO_ID) / name
        for name in ("lecture_context.md", "claude_prompt.md")
    ]
    before = [path.read_bytes() for path in paths]

    def fail_prompt(_artifact: object) -> str:
        assert _artifact is not None
        raise RuntimeError("test generation failure")

    monkeypatch.setattr(phase12_service, "_render_prompt", fail_prompt)
    with pytest.raises(RuntimeError, match="test generation failure"):
        phase12_service.generate(VIDEO_ID)

    assert [path.read_bytes() for path in paths] == before
    status = phase12_service.load_status(VIDEO_ID)
    assert status.status == "failed"
    assert status.last_successful_generation == 1
    assert status.files["lecture_context.md"].character_count == len(
        paths[0].read_text(encoding="utf-8")
    )


def test_second_file_replace_failure_rolls_back_first_file(
    phase12_service: Phase12HandoffService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phase12_service.generate(VIDEO_ID)
    paths = [
        phase12_service.handoff_directory(VIDEO_ID) / name
        for name in ("lecture_context.md", "claude_prompt.md")
    ]
    before = [path.read_bytes() for path in paths]
    import app.services.phase12_handoff as handoff_module

    original_replace = handoff_module.os.replace
    failed_once = False

    def fail_prompt_replace(source: object, destination: object) -> None:
        nonlocal failed_once
        if Path(destination).name == "claude_prompt.md" and not failed_once:
            failed_once = True
            raise OSError("simulated second-file replacement failure")
        original_replace(source, destination)

    monkeypatch.setattr(handoff_module.os, "replace", fail_prompt_replace)
    with pytest.raises(OSError, match="simulated second-file"):
        phase12_service.generate(VIDEO_ID)

    assert failed_once
    assert [path.read_bytes() for path in paths] == before
