# Lecture2Notes AI - Next-Account Context

**Purpose:** Resume this project with another GitHub Copilot account without losing architecture, implementation or quality context.

**Current scope boundary:** Phases 1–9.1 and Phase 10.1–10.6 are implemented. Phase 10.7, Phase 11+, Claude API integration and frontend work are not complete.

## 1. Project Summary

Lecture2Notes AI is a FastAPI backend for converting a local lecture video into timestamped lecture evidence and, later, a detailed study package.

The revised workflow is:

1. OpenAI performs multimodal chunk-level analysis.
2. A later phase synthesizes all chunk analyses into lecture context.
3. The backend generates exactly two Claude handoff files:
   - `lecture_context.md`
   - `claude_prompt.md`
4. The user manually uses Claude and Excalidraw.
5. Claude API integration remains intentionally out of scope.

The primary revised requirements are in:

- `docs/Updated_PRD_Phase_10_to_Final.md`
- `docs/Lecture2Notes_AI_Implementation_Roadmap.md`
- `docs/Lecture2Notes_AI_System_Design.md`
- `docs/ARCHITECTURE.md`

If these documents differ, the revised PRD and current code win. `docs/implementation.md` and `docs/SETUP.md` still contain older Phase 10 notes and should be reviewed before using them as status references.

## 2. Environment

- Platform: Windows
- Backend: Python 3.10 FastAPI
- Interpreter known to pass tests: `C:\Python310\python.exe`
- API default: `http://127.0.0.1:8000`
- SDK: official `openai` Python package, currently constrained to `openai>=2.32,<3`
- Media: FFmpeg/FFprobe, faster-whisper, Pillow, Tesseract/pytesseract
- Storage: local filesystem under `Lecture2Notes_Output/`
- Database: placeholder SQLAlchemy/SQLite models currently exist, but current video processing status is primarily filesystem-backed

Repository root:

```text
C:\Users\kisho\OneDrive\Desktop\Code_Lyf\Lecture2Notes AI
```

Backend root:

```text
C:\Users\kisho\OneDrive\Desktop\Code_Lyf\Lecture2Notes AI\backend
```

## 3. Secrets and Configuration

Never commit or log API keys.

Relevant environment variables:

```env
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4.1
OPENAI_TIMEOUT=60
OPENAI_MAX_RETRIES=2
OPENAI_IMAGE_BATCH_SIZE=4
OPENAI_IMAGE_DETAIL=high
```

The configuration is centralized in:

- `backend/app/core/config.py`

The repository `.env` and `.env` variants are ignored. `.env.example` should remain the trackable template.

Live OpenAI tests consume credits and must be explicitly enabled. Normal test suites use mocks and should not call OpenAI.

## 4. Completed Phases

### Phases 1–9.1

- 1: backend foundation
- 2: upload and validation
- 3: FFprobe metadata
- 4: FFmpeg audio extraction
- 5: faster-whisper transcription
- 6: visual frame extraction
- 7: frame deduplication and representative frame selection
- 8: Tesseract OCR
- 9: evidence alignment and logical chunking
- 9.1: deterministic AI evidence optimization

Compression is implemented but disabled because it previously caused playback/usability and `.part` issues. Do not enable or treat compression as part of the next task without an explicit request.

### Phase 10.1 — Input Contract

Implemented in:

- `backend/app/services/openai_input.py`
- `backend/app/schemas/openai_phase10.py`

It validates `ai_input_chunks.json` and `image_manifest.json`, including IDs, time ranges, frame references and image paths.

### Phase 10.2 — OpenAI Foundation

Implemented in:

- `backend/app/integrations/openai/client.py`
- `backend/app/integrations/openai/prompts.py`
- `backend/app/domain/exceptions.py`

It initializes the official SDK, calls the Responses API, extracts text/usage/request metadata and maps authentication, rate limit, timeout, connection, server and invalid-request failures.

Existing text-only methods are retained for compatibility. Phase 10.5 added a multimodal method for SDK-compatible `input_items`.

### Phase 10.3 — Secure Image Resolution

Implemented in:

- `backend/app/services/image_resolver.py`

It restricts resolution to the video artifact directory and rejects traversal, absolute paths, escaping symlinks and unsupported/corrupt/empty images.

### Phase 10.4 — Multimodal Request Builder

Implemented in:

- `backend/app/services/openai_request_builder.py`

It associates transcript segments and OCR with frames, loads image bytes in memory, builds chronological base64 data URLs and creates SDK-compatible request batches. Persistent JSON does not contain base64 payloads.

### Phase 10.5 — Chunk Analysis

Implemented in:

- `backend/app/services/openai_chunk_analysis.py`
- `backend/app/schemas/openai_phase10.py`
- `backend/app/integrations/openai/client.py`

Behavior:

- Executes one prepared batch independently through the Responses API.
- Requests strict structured JSON output using the Pydantic-derived JSON schema.
- Validates `video_id`, `chunk_id`, `time_range`, required fields and source frame references.
- Separates `lecture_evidence` from `supplementary_explanation`.
- Merges successful batch analyses into a versioned Phase 10.5 chunk result.
- Rejects malformed JSON, schema failures and frame references outside the chunk evidence.

### Phase 10.6 — Persistence and Resumability

Implemented in:

- `backend/app/services/openai_chunk_analysis.py`

Behavior:

- Writes batch/chunk/status/manifest artifacts atomically.
- Persists successful batch analyses immediately.
- Tracks pending, processing, completed, partially completed and failed states.
- Skips completed chunks and completed batches on reruns.
- Retries only according to `retry_failed` and provider status behavior.
- Aggregates usage metadata without claiming exact cost.
- Stores datetime values in ISO format in JSON.

## 5. Real Processed Artifact

The main real test video ID is:

```text
12da828bc60e4d8fb9c9ed54320e2b53
```

It has:

- 3 Phase 9 evidence chunks
- 21 Phase 9.1 frame images
- 6 prepared image batches at the default batch size of 4

Expected source artifacts:

```text
Lecture2Notes_Output/uploads/12da828bc60e4d8fb9c9ed54320e2b53/
  transcript.json
  audio_extraction.json
  source_metadata.json
  frames/
  ocr_results.json
  evidence_chunks.json
  evidence_chunks_preview.md
  ai_input/
    ai_input_chunks.json
    ai_input_preview.md
    image_manifest.json
  ai_evidence_status.json
```

Phase 10.5/10.6 outputs should be stored at:

```text
Lecture2Notes_Output/uploads/<video-id>/openai_analysis/
  chunk_analyses/<chunk-id>.json
  batch_analyses/<chunk-id>/batch_<NNN>.json
  processing_status.json
  analysis_manifest.json
```

No Phase 10.5/10.6 API route is implemented. The orchestration service is currently the internal integration surface pending Phase 10.7.

## 6. Important Files

Core Phase 10 files:

- `backend/app/schemas/openai_phase10.py`
- `backend/app/services/openai_input.py`
- `backend/app/services/image_resolver.py`
- `backend/app/services/openai_request_builder.py`
- `backend/app/services/openai_chunk_analysis.py`
- `backend/app/integrations/openai/client.py`
- `backend/app/integrations/openai/prompts.py`
- `backend/app/core/config.py`
- `backend/app/domain/exceptions.py`

Tests:

- `backend/tests/unit/test_phase10_contract.py`
- `backend/tests/unit/test_phase10_image_resolver.py`
- `backend/tests/unit/test_openai_foundation.py`
- `backend/tests/unit/test_openai_request_builder.py`
- `backend/tests/unit/test_openai_chunk_analysis.py`
- `backend/tests/integration/test_openai_integration_optional.py`

API routes currently stop at existing upload/media/evidence routes. There is no Phase 10.5/10.6 route yet.

## 7. Verification

Run from the backend directory using Python 3.10:

```powershell
cd "C:\Users\kisho\OneDrive\Desktop\Code_Lyf\Lecture2Notes AI\backend"
C:\Python310\python.exe -m pytest -q
```

The suite should pass with only optional live integrations skipped.

Run the focused Phase 10 suite:

```powershell
C:\Python310\python.exe -m pytest -q tests/unit/test_phase10_contract.py tests/unit/test_phase10_image_resolver.py tests/unit/test_openai_foundation.py tests/unit/test_openai_request_builder.py tests/unit/test_openai_chunk_analysis.py
```

Do not enable `RUN_OPENAI_INTEGRATION=1` unless the user explicitly requests a live OpenAI call and understands that it consumes API credits.

Start the API on the existing Python 3.10 environment:

```powershell
C:\Python310\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload=false
```

Interactive docs:

```text
http://127.0.0.1:8000/docs
```

## 8. Current Git State

As of the handoff, implementation changes include:

- Modified OpenAI client and prompt modules
- Modified Phase 10 schemas
- Added `backend/app/services/openai_chunk_analysis.py`
- Added orchestrator unit tests
- Updated the implementation roadmap

There may also be generated egg-info modifications and unrelated editor/worktree changes. Preserve existing user changes; do not revert or clean unrelated files.

Before starting work in a new account/session:

```powershell
git --no-pager status --short
git --no-pager diff --stat
```

Do not commit automatically unless the user explicitly asks.

## 9. Known Constraints and Risks

- Phase 10.5/10.6 does not expose API routes; it is implemented only as an internal service.
- The orchestration tests use mocked OpenAI responses.
- No real OpenAI credit-consuming request is required to validate implementation quality.
- Structured Outputs support may depend on the selected model and SDK payload shape. Validate against an actual provider response before billing work.
- Usage metadata is provider-returned metadata; exact cost is not calculated.
- The status manifest can contain partial chunks. Resume must retry eligible failed batches and preserve completed batches.
- Chunk merging must remain source-preserving and must not invent evidence.
- Do not upload the original video or persist base64 image payloads.
- No Claude API or automated Claude UI integration.
- `docs/implementation.md` may still describe Phase 10.4 as the newest implemented phase. Use the revised roadmap and code for current status.

## 10. Resume Point

Resume with **Phase 10.7 — API and frontend integration**, unless the user explicitly changes scope.

Phase 10.7 should add:

- FastAPI endpoints for start, status, retry and resume operations
- Existing JSON/error envelope conventions
- `retry=true` behavior consistent with earlier phases
- Progress/status responses that exclude base64, API keys and private paths
- Integration tests for start/status/retry/resume behavior
- Minimal UI only if explicitly requested in a later phase

Do not implement this early. Recommended implementation order:

1. Read `backend/app/api/v1/routes/jobs.py` and existing route patterns.
2. Add a Phase 10.7 service entry point if needed, but reuse `OpenAIChunkAnalysisService`.
3. Add route-level mocked tests before live provider tests.
4. Validate status and resumability through HTTP with no API key where possible.
5. Mark 10.7 complete only after tests pass.

After 10.7, resume only when explicitly requested:

- Phase 11: lecture-level synthesis
- Phase 12: exactly two-file Claude handoff
- Phase 13: manual Claude plus Excalidraw workflow documentation/workflow support
- Phase 14: final notes/artifact management

## 11. Quality Rules for the Next Session

- Inspect the workspace before assuming every file from the transcript is still unchanged.
- Follow existing local patterns before adding abstractions.
- Keep changes narrowly scoped.
- Preserve unrelated dirty changes.
- Run a focused test after substantive edits.
- Run the full suite before reporting completion.
- Do not place API keys in source or documentation.
- Do not present unverified AI output as instructor-provided fact.
- Do not modify original Phase 9 or 9.1 artifacts.
- Keep evidence timestamps and frame IDs.
- Keep Claude and Anthropic APIs out of the implementation until explicitly required.
