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
