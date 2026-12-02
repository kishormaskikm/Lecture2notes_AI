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
