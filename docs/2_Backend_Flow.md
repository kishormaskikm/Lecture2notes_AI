# Backend Flow

Step-by-step guide to the current backend lifecycle, intended to help a
frontend developer coordinate requests, display progress and retrieve outputs.
For exact routes, inputs and response contracts, see [1_API.md](./1_API.md).

## 1. Start the backend

From the repository root:

```powershell
Set-Location backend
python -m scripts.run_api
```

The default server is `http://127.0.0.1:8000`; development Swagger is at
`http://127.0.0.1:8000/docs`. The API allows the configured
`CORS_ALLOWED_ORIGIN` (default `http://localhost:5173`). Settings and provider
credentials are read by the backend from environment variables / the root
`.env`; the frontend should never receive provider keys.

## 2. Check service and upload a video

1. Optionally request `GET /api/v1/health` to confirm that the backend is
   responding.
2. Upload one video with `POST /api/v1/jobs` as `multipart/form-data`, with the
   file field named `file`.
3. Keep the returned `video_id`; it identifies the local job directory and is
   the path parameter for subsequent operations.
4. The backend validates and stages the upload locally, then attempts FFprobe
   metadata extraction. A metadata-probe failure does not invalidate an
   accepted upload; summary values in the upload response may be null.
5. Use `GET /api/v1/jobs/{video_id}/metadata` to retrieve full media and stream
   metadata when available.

The default maximum upload size is 2 GiB. The accepted container list and
upload response are documented in [1_API.md](./1_API.md).

## 3. Prepare local evidence (Phases 4–9.1)

Each processing request reads the persisted output of its prerequisite phase.
The frontend should offer or trigger these steps in order, and show a useful
message if a prerequisite is missing.

1. **Extract audio:** `POST /jobs/{video_id}/audio/extract`; retrieve metadata
   with `GET /jobs/{video_id}/audio`.
2. **Transcribe audio:** after audio extraction, call
   `POST /jobs/{video_id}/transcribe`; retrieve run status with
   `GET /jobs/{video_id}/transcription` and timestamped segments with
   `GET /jobs/{video_id}/transcript`.
3. **Extract frames:** call `POST /jobs/{video_id}/frames/extract`. The optional
   `interval_seconds` overrides the configured extraction interval. Retrieve
   progress and the full frame index with `GET /frames` and `/frames/index`.
4. **Select representative frames:** call `POST /jobs/{video_id}/frames/select`.
   Optional query parameters control similarity threshold, hash algorithm and
   maximum selected frames. Retrieve status and selected metadata with
   `GET /frames/selection` and `/frames/selected`.
5. **Run OCR:** call `POST /jobs/{video_id}/ocr` on selected frames. Retrieve
   combined status/results with `GET /jobs/{video_id}/ocr`.
6. **Align evidence:** call `POST /jobs/{video_id}/evidence/chunks` to combine
   timestamped transcript, selected frames and OCR into overlapping chunks.
   Retrieve the resulting artifact with `GET /evidence/chunks`.
7. **Prepare Phase 9.1 input:** call `POST /jobs/{video_id}/ai-evidence`.
   Retrieve status and artifact paths with `GET /jobs/{video_id}/ai-evidence`.
   Phase 9.1 is deterministic local processing; it prepares transcript/OCR
   input and an image manifest for later multimodal analysis.

These endpoints return the operation's status/result when the request
completes. They are not separate queued jobs with a job ID. Use each
operation's GET route to reload its persisted result after navigation or a
page refresh. Most processing operations accept `retry=true` to request a
retry; only offer it when the displayed error/state makes retry appropriate.

### Local artifacts

By default, the video and generated evidence live under
`backend/Lecture2Notes_Output/uploads/<video_id>/`. The main artifacts include:

- source video and metadata;
- `audio/` extracted WAV;
- `transcript.json`, `subtitles.srt`, and `transcription.json`;
- `frames/` and `frames_metadata.json`;
- selected-frame metadata and `frame_selection.json`;
- `ocr_results.json` and `ocr_text.txt`;
- `evidence_chunks.json` and preview;
- `ai_input/ai_input_chunks.json`, `ai_input_preview.md`, and
  `image_manifest.json`.

The frontend should use API responses rather than constructing filesystem
paths. Absolute paths present in backend artifact metadata are informational;
they are local to the backend host and should not be used as browser URLs.

## 4. Choose the post-Phase-9.1 workflow

The current frontend flow uses the optimized direct Claude handoff below.
It bypasses the resumable Phase 10 chunk-analysis and Phase 11 synthesis
stages. Those endpoints remain registered as a separate, optional workflow;
they are not prerequisites for generating the optimized handoff.

### A. Current optimized direct Claude handoff

1. Call `GET /api/v1/jobs/{video_id}/claude-handoff/preflight`.
2. If `ready` is false, display `blockers` and resolve missing/invalid evidence.
   Preflight does not call OpenAI.
3. For the first generation, call
   `POST /api/v1/jobs/{video_id}/claude-handoff/generate`. If a valid prior
   handoff exists and should be replaced, call `/regenerate` instead.
4. Generation makes one logical OpenAI multimodal request using the complete
   Phase 9.1 transcript/OCR and resolved selected images. It validates source
   references, classifies topics, deduplicates and formats the result
   deterministically.
5. The call is synchronous and returns `Phase10HandoffStatus`. Display its
   status, warnings, errors and metrics. It is not an asynchronous job to poll.
6. Retrieve `GET .../status` after reload, and fetch `GET .../context` and
   `GET .../prompt` for the Markdown deliverables.
7. The generated handoff contains `lecture_context.md`, `claude_prompt.md` and
   `handoff_status.json`. Images are described in text; the default handoff
   does not copy images into an `images/` folder. Original Phase 9.1 images
   remain in their original storage.

Use the status response's actual OpenAI usage fields for provider usage.
`estimated_claude_text_tokens` is a separate approximate estimate and should
not be shown as OpenAI usage.

### B. Resumable Phase 10 chunks and Phase 11 synthesis

This is an alternate workflow, not part of the default Claude handoff path.
Use it only if the product specifically needs persisted chunk-level analyses
or a Phase 11 synthesis artifact. For the optimized Claude handoff, skip this
section and use section A.

1. Call `GET /jobs/{video_id}/openai/preflight` to validate Phase 9.1 evidence
   and show planned batches.
2. Call `POST /jobs/{video_id}/openai/start`. It returns `202` and queues
   processing in an in-process background task.
3. Poll `GET /jobs/{video_id}/openai/status`. Use
   `GET /openai/chunks` or the per-chunk status route for detailed progress.
4. On eligible failures, use the chunk/batch retry endpoint; use
   `/openai/resume` for an interrupted overall run. Retrieve usage and
   completed chunk analysis through their corresponding GET routes.
5. When chunk analyses are complete, call
   `POST /jobs/{video_id}/synthesis/preflight` with optional
   `{"allow_partial": false}`. Show evidence gaps and readiness to the user.
6. Call `POST /jobs/{video_id}/synthesis` to begin. It returns `202`; poll
   `/synthesis/status` until `completed`, `partial` or `failed`.
7. Fetch `GET /jobs/{video_id}/synthesis` only after a completed or partial
   artifact is available. To rebuild an existing artifact from current source
   analyses, call `/synthesis/regenerate`.

Phase 10 chunk analysis and Phase 11 synthesis are asynchronous in-process
tasks. Keep polling while the backend process is running. A server restart
can cancel active in-process work; the persisted status may then need resume
or retry. The optimized direct handoff in section A is a distinct flow and
does not depend on these endpoints.

## 5. Frontend state and error handling

- Store the `video_id` after upload and use it for all later requests.
- Use explicit UI states such as `not_started`, `processing`, `completed`,
  `partial` and `failed` based on each endpoint's documented status values.
- For the asynchronous `/openai/*` and `/synthesis` workflows, poll the
  corresponding status endpoint; do not infer completion from an HTTP `202`.
- For synchronous local processing and handoff generation, use the returned
  response and fetch the GET version when rehydrating a page.
- Show `warnings` without treating them as fatal; show `blockers` before
  offering generation; show `error.message` for failed requests.
- Common HTTP errors include `404` for missing video/artifact, `409` for an
  active/conflicting operation, `413` for an oversized upload, `422` for
  invalid evidence or input, and provider errors such as `401`, `429`, `502`
  or `504`. The error envelope and full status mapping are in
  [1_API.md](./1_API.md).
- There is no cancellation endpoint. Avoid starting duplicate active
  background work; the backend rejects conflicting operations.

## 6. Active route scope and limitations

- `/api/v1/settings` and `/api/v1/artifacts` are placeholders with no active
  operations yet.
- The Phase 12 router module is not mounted. The shared
  `/jobs/{video_id}/claude-handoff/*` URLs are currently implemented by the
  optimized direct Phase 10 workflow.
- `/docs` is development-only. `/openapi.json` and the API response schemas
  should be checked when updating frontend types.
- The API is local-first: response paths refer to backend storage and are not
  public download URLs. The context and prompt endpoints are the supported
  retrieval mechanism for generated Markdown.

