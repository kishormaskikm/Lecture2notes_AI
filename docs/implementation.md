# Lecture2Notes AI Implementation Record

## Phase 9.1 — AI Evidence Optimization

Status: Completed

Phase 9.1 is deterministic preprocessing. It reads the completed Phase 9 `evidence_chunks.json` artifact and produces compact evidence packages for a future LLM processing phase.

### Outputs

For each video under `Lecture2Notes_Output/uploads/<video-id>/`:

- `evidence_chunks.json` — existing Phase 9 source, unchanged
- `evidence_chunks_preview.md` — existing Phase 9 preview, unchanged
- `ai_input/ai_input_chunks.json` — compact timestamped transcript and visual evidence chunks
- `ai_input/ai_input_preview.md` — readable evidence preview with image references
- `ai_input/image_manifest.json` — stable frame references and local availability
- `ai_evidence_status.json` — processing status, warnings and artifact paths

### Behavior

- Preserves timestamped transcript wording and segment boundaries.
- Removes duplicate transcript IDs and does not add `transcript_text` duplication.
- Uses only consolidated OCR text, excluding OCR regions and bounding boxes.
- Maps visual evidence by Phase 9 frame IDs and timestamps.
- Validates relative image paths inside the video artifact directory.
- Never embeds base64 image data.
- Records missing or unsafe images as warnings.
- Uses no LLM, external AI API or paid service.

### API

- `POST /api/v1/jobs/{video_id}/ai-evidence`
- `GET /api/v1/jobs/{video_id}/ai-evidence`

`POST` accepts `retry=true` to regenerate the AI-ready artifacts.

## Phase 10.1 — OpenAI Input Contract

Status: Completed

- Reads the existing `ai_input/ai_input_chunks.json` and `ai_input/image_manifest.json` artifacts.
- Validates video and chunk IDs, time ranges, transcript timestamps, visual evidence and image references.
- Reports unavailable/unsafe images as warnings and keeps optional evidence non-fatal.
- Defines schema version `10.1` for validation input and `10.0` for future chunk-analysis output.
- Uses real generated Phase 9.1 artifacts for sample validation.

## Phase 10.2 — OpenAI Service Foundation

Status: Completed

- Uses official `openai` Python SDK `>=2.32,<3` with the Responses API.
- Configures `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_TIMEOUT` and `OPENAI_MAX_RETRIES`.
- Provides text-only response execution, sanitized authentication/request/timeout/rate-limit errors and bounded transient retries.
- Extracts SDK-returned model, token usage and request ID metadata without inventing costs.
- Includes a skipped-by-default live integration test to avoid accidental API credit use.
- Does not implement image resolution, multimodal request building, chunk analysis, persistence/resume or frontend/API analysis endpoints.

## Phase 10.4 — Multimodal Request Builder

Status: Completed

- Builds SDK-compatible Responses API text/image input batches in memory.
- Associates transcript segments and OCR text with frames by timestamp and frame ID.
- Splits resolved frames into configurable chronological batches.
- Loads actual supported image bytes and prepares official `input_image` data URLs for future execution.
- Never persists base64 payloads or exposes them in dry-run previews.
- Uses `OPENAI_IMAGE_BATCH_SIZE` and `OPENAI_IMAGE_DETAIL` configuration.
- Uses versioned prompt template `10.4-v1`.
- Does not execute an OpenAI request and does not implement chunk analysis, persistence or API/frontend integration.

## Phase 10.3 — Safe Image Resolution

Status: Completed

- Resolves Phase 9.1 manifest frame references using `Phase10InputValidator` output.
- Restricts access to the requested video artifact directory and rejects traversal, absolute paths and escaping symbolic links.
- Validates readable JPEG/PNG/WEBP files, dimensions and file size without loading bytes into persistent JSON.
- Returns structured outcomes for resolved, missing, unsafe, unsupported, corrupted, empty and read-error frames.
- Supports whole-video and single-chunk resolution while preserving frame/timestamp/chunk associations.
- Does not modify Phase 9.1 artifacts or frame images and does not make OpenAI calls.

## Phase 10.5 — Chunk Analysis

Status: Completed

- Executes prepared multimodal batches independently through the Responses API.
- Requests structured JSON and validates the versioned `10.5` chunk schema.
- Separates lecture evidence from supplementary model explanation.
- Persists successful batch and merged chunk artifacts.
- Rejects malformed analysis and frame references outside chunk evidence.

## Phase 10.6 — Persistence and Resumability

Status: Completed

- Persists batch, chunk, status and manifest artifacts atomically.
- Skips completed chunks and batches on reruns.
- Tracks pending, processing, completed, partially completed and failed states.
- Records persisted usage metadata without claiming exact cost.

## Phase 10.7 — Backend API Integration

Status: Completed

- Exposes preflight, start, status, chunk status, retry, resume, usage and chunk retrieval APIs.
- Reuses `Phase10InputValidator`, `Phase10ImageResolver`,
  `OpenAIMultimodalRequestBuilder`, `OpenAIChunkAnalysisService` and `OpenAIService`.
- Prevents duplicate active in-process analysis tasks per video.
- Uses persisted artifacts as the status source and preserves completed work.
- Returns no API keys, private filesystem paths or image base64 payloads.
- API tests mock OpenAI execution and consume no API credits.

## Phase 11 — Lecture-Level Synthesis

Status: Completed

### Input validation and synthesis

- Reads the completed Phase 9 evidence, Phase 9.1 AI-ready chunks and image manifest, and Phase 10.6 processing status, manifest and consolidated `chunk_analyses`.
- Validates video identity, schema versions, chronological chunk ranges, chunk and frame references, and transcript timestamps against Phase 9 source evidence.
- Blocks synthesis by default when required chunks are missing, failed, incomplete or invalid. `allow_partial=true` permits synthesis only when at least one valid chunk exists; the artifact identifies evidence gaps.
- Sends structured chunk analyses to the configured OpenAI model using the existing client and strict structured output validation. It does not rerun Phases 9, 9.1 or 10.
- Uses a configurable `OPENAI_SYNTHESIS_INPUT_TOKEN_BUDGET` (default `32000`) to select a single request or hierarchical synthesis. Oversized input is grouped or fragmented without silent truncation; an individual detail that cannot fit fails explicitly.
- Separates instructor diagrams from AI-recommended improvements, retains source references, and records model, request/token usage where supplied, estimated input tokens and duration.
- Persists schema version `11.0` and uses atomic JSON replacements. Failed generation leaves the previous valid synthesis available.

### Artifacts

Stored under `uploads/<video-id>/phase11_synthesis/`:

- `lecture_synthesis.json` — canonical validated synthesis.
- `synthesis_manifest.json` — generation, source, status, model and usage metadata.
- `synthesis_status.json` — persisted job state and progress.
- `.active.lock` — local-filesystem per-video concurrency lock.

### API

All endpoints are under `/api/v1/jobs/{video_id}/synthesis`:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/preflight` | Validate source evidence and report readiness and estimated synthesis strategy. |
| `POST` | `/` | Start synthesis; returns `202 Accepted` and a persisted job status. |
| `GET` | `/status` | Retrieve persisted status; an abandoned processing job is reported as interrupted. |
| `GET` | `/` | Retrieve the validated synthesis artifact. |
| `POST` | `/regenerate` | Generate a new version from existing Phase 10 analyses. |

`POST` request bodies accept `{"allow_partial": true}`; the default is `false`. A valid existing artifact must be regenerated through `/regenerate`. OpenAI is mocked in automated tests. Background work runs as an in-process asyncio task, with a persisted local lock to prevent duplicate work across processes sharing the same filesystem; it is not a distributed queue. After an interrupted job, submit a new synthesis request (or regenerate when an artifact already exists).

The preflight response includes readiness, Phase 9/9.1 availability, evidence completeness, expected/usable chunks, gap and reference diagnostics, estimated tokens, configured budget, planned strategy, and any existing generation status. Start/regenerate return `202` with `job_id`, `video_id`, status, generation, current stage, source/gap lists, model, timestamps, and artifact availability. Status returns the persisted form of these fields plus request counts, token estimate, warnings and last error. Result retrieval returns `schema_version`, generation metadata, evidence completeness, source chunk IDs, usage, and structured synthesis content.

Errors use the shared `{"error":{"type":"…","message":"…"}}` envelope: `404` for invalid/missing video or artifact, `409` for duplicate work or an existing synthesis that requires regeneration, `422` for invalid/incomplete input, and `401` when the OpenAI key is unavailable. Errors are sanitized and do not include local paths or credentials.

Phase 11 tests cover preflight, missing/invalid evidence, partial synthesis, overlap consolidation, unique-detail retention, hierarchical synthesis, source immutability, regeneration failure, restart recovery, API status/retrieval, concurrency, and sanitized errors. The test suite does not consume live OpenAI credits.

## Phase 12 — Two-File Claude Handoff

Status: Completed

- Validates and loads the persisted `phase11_synthesis/lecture_synthesis.json` through the Phase 11 artifact loader. Missing or invalid synthesis returns a clear error directing the user to complete Phase 11.
- Deterministically renders the synthesis into exactly two primary Markdown files under `uploads/<video-id>/claude_handoff/`:
  - `lecture_context.md` — overview, hierarchy, detailed concepts, mechanisms, examples/code, architecture/data flows, relationships, original diagrams with sources, AI-recommended diagrams, use cases, trade-offs, practices, takeaways, Q&A, revision questions, source index, uncertainties/gaps, and synthesis usage metadata.
  - `claude_prompt.md` — lecture-specific topic/concept and diagram inventory plus source, study-note, evidence-separation, faithful-diagram and Excalidraw connector instructions.
- Preserves chunk IDs, timestamps and frame IDs in source citations. Clearly marks supplementary AI material and recommended diagrams.
- Makes no Claude or OpenAI calls and does not rerun Phases 9–11. The two file contents are built and checked for non-empty output before replacement. If either replacement fails, previous file bytes are restored.
- Stores internal generation status in `handoff_status.json`; it is not a third handoff document. A local per-video lock prevents concurrent generation on a shared filesystem.
- Reports character count, UTF-8 byte count and approximate token count for each Markdown file and combined. Approximate tokens use `ceil(character_count / 4)`; no file-size cap or truncation is applied.

### API

All endpoints are under `/api/v1/jobs/{video_id}/claude-handoff`:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/preflight` | Report valid Phase 11 synthesis availability and existing handoff status. |
| `POST` | `/generate` | Generate or replace both Markdown files from the existing synthesis. |
| `GET` | `/status` | Retrieve generation state and file/combined size metadata. |
| `GET` | `/context` | Retrieve `lecture_context.md` as `text/markdown`. |
| `GET` | `/prompt` | Retrieve `claude_prompt.md` as `text/markdown`. |
| `POST` | `/regenerate` | Regenerate both files from the current Phase 11 synthesis. |

Generation is synchronous and deterministic. `POST /generate` and `/regenerate` return status metadata, including `generation`, `source_synthesis_generation`, `files` and `size_summary`. Approximate token counts are explicitly estimates, not Claude tokenizer results. The prompt directs the user to upload/use the context and manually enable the Excalidraw connector; the application does not operate Claude or the connector.

Automated tests use a schema-valid Phase 11 sample and do not call any AI provider. They cover rendering and section preservation, citations/diagram classification, size estimates, missing/invalid synthesis, regeneration without changing source artifacts, rollback when the second Markdown replacement fails, and API retrieval/status.
