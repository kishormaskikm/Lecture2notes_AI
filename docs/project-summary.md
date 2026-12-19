# Lecture2Notes AI — Technical Project Summary

## 1. Purpose and product boundary

Lecture2Notes AI is a local-first application that prepares technical lecture
videos for study-note generation. It extracts speech and visual evidence,
aligns that evidence by timestamp, and prepares a traceable text handoff for a
separate Claude session.

The application currently processes a local video through audio extraction,
transcription, frame sampling, visual deduplication, OCR, evidence alignment,
and AI-ready evidence preparation. Its active AI handoff sends the complete
prepared lecture evidence and selected frame images to OpenAI once, then
produces:

- `lecture_context.md` — classified, timestamped lecture context with textual
  descriptions of relevant visuals.
- `claude_prompt.md` — instructions tailored to the lecture context.
- `handoff_status.json` — internal status, source, usage and optimization
  metrics.

The user manually supplies the Markdown files to Claude and can use
Excalidraw there. The application does **not** call the Claude API, control the
Claude UI, or itself generate final Excalidraw files, PDF exports, or finished
study notes.

## 2. Current implementation status

The active user-facing path is:

```text
local video
  -> upload and metadata probe
  -> local audio extraction
  -> local faster-whisper transcription
  -> periodic frame extraction
  -> representative-frame selection
  -> local OCR
  -> timestamp-aligned evidence chunks
  -> deterministic Phase 9.1 AI-evidence packaging
  -> preflight
  -> one OpenAI multimodal lecture-analysis request
  -> validated/classified result and deterministic deduplication
  -> lecture_context.md + claude_prompt.md + handoff_status.json
  -> manual Claude + optional Excalidraw workflow
```

Phases 1–9.1 provide local evidence preparation. The optimized simplified Phase
10 is the active handoff generator. The older chunk-analysis workflow, Phase
11 synthesis, and the original Phase 12 renderer remain in the repository as
alternate or historical implementations; they are not prerequisites for the
active handoff.

## 3. Technology and architecture

### Frontend

- React, TypeScript, Vite, Tailwind CSS and React Router.
- Axios-based API client; frontend routes are:
  - `/` — video selection and upload.
  - `/process/:videoId` — ordered processing stages and failure/retry UI.
  - `/results/:videoId` — download context and view/copy the prompt.
- The frontend stores the returned `video_id` in the URL and rehydrates stage
  status from backend endpoints after navigation or refresh.
- Frontend code must not receive provider API keys or construct backend
  filesystem paths.

### Backend

- Python FastAPI modular application, Pydantic settings/schemas, and
  versioned APIs under `/api/v1`.
- Core code is organized under `backend/app/`:
  - `api/v1/routes/` — HTTP endpoints.
  - `core/` — configuration, errors, logging and dependencies.
  - `schemas/` — request/response and artifact contracts.
  - `services/` — processing, validation, orchestration and handoff logic.
  - `integrations/` — FFmpeg/FFprobe, faster-whisper, Tesseract and OpenAI
    wrappers.
- Environment variables and the repository-root `.env` are loaded through
  `Settings`; `get_settings()` is cached for the process lifetime.
- The backend is local-first. The original video, audio, intermediate
  artifacts and generated files are stored on the backend host.

### External processing and data boundary

- FFmpeg/FFprobe perform media extraction and metadata operations locally.
- faster-whisper transcribes audio locally. GPU is selected automatically when
  available; CPU fallback uses the configured CPU compute type.
- Tesseract performs OCR locally on selected frames.
- OpenAI receives timestamped transcript/OCR and actual selected frame image
  content for the active lecture analysis. It does not receive the original
  video, extracted audio, or local filesystem paths.
- Claude remains a manual downstream step; no Anthropic API is required by the
  active workflow.
- Credentials belong in backend environment configuration and must never be
  committed, logged, returned to the frontend, or written into artifacts.

### Persistence reality

Active pipeline artifacts and stage statuses are persisted as files beneath
the video directory. The configured `DATABASE_URL` has a SQLite default and
model/repository modules exist, but the current active processing path does not
use a database engine or SQLAlchemy persistence. Likewise, the `worker/`
entry-point files are placeholders, not a durable job queue. Do not design
against a production database or persistent worker unless those are first
implemented and wired into the runtime.

## 4. End-to-end processing flow

Each video is assigned a 32-character lowercase hexadecimal `video_id`. It
identifies the local artifact directory and is used in subsequent API paths.
The frontend runs the following stages in order, reading persisted stage
status and skipping stages already marked completed.

### 4.1 Upload and media metadata

1. The user selects or drops one video file in the frontend.
2. The browser performs basic file validation and reports upload progress.
3. `POST /api/v1/jobs` accepts the multipart `file`, validates supported
   media/container details and the upload-size limit, and stages the file
   under a generated video directory.
4. FFprobe attempts to read duration, dimensions, streams and related
   metadata. Metadata probing is best-effort; unavailable summary values can
   be `null` without invalidating an otherwise successful upload.
5. The frontend navigates to `/process/{video_id}`.

Supported media include MP4, M4V, MOV, 3GP/3G2, MKV, WebM, AVI, WMV/ASF, FLV,
MPEG and MPEG transport stream formats. The default upload size limit is
2 GiB. Video compression is disabled by default.

### 4.2 Local evidence preparation

1. **Audio extraction** — FFmpeg extracts the primary audio stream to
   Whisper-ready WAV (default 16 kHz, mono). Extraction status/metadata is
   persisted.
2. **Transcription** — faster-whisper consumes the WAV, producing ordered
   timestamped segments, `transcript.json`, `subtitles.srt`, and
   `transcription.json`. Segment records preserve IDs, start/end seconds, and
   text. A calibrated confidence score is not fabricated; it may be `null`.
3. **Frame extraction** — FFmpeg samples periodic JPEG/PNG frames and writes
   frame metadata with stable IDs, timestamps, dimensions and relative paths.
4. **Frame selection** — a dHash/luminance similarity pass filters
   near-duplicate frames and records selected-frame metadata and selection
   status. Extracted source frames are not modified. A maximum of `0` means
   unlimited; a positive cap stops selection after the first chronological
   frames reaching the cap.
5. **OCR** — Tesseract runs on selected frames. Text, word/line regions,
   confidence values and bounding boxes are stored in OCR artifacts. OCR is
   supporting evidence and does not replace the image.
6. **Evidence alignment** — transcript segments, selected frames and OCR are
   aligned by timestamps into overlapping chunks. Chunk IDs and original time
   offsets are retained.
7. **Phase 9.1 AI evidence** — deterministic preprocessing creates compact
   AI-ready chunks, a readable preview, a safe image manifest and status.
   It preserves transcript wording/timestamps, consolidates overlap
   duplicates, uses consolidated OCR text rather than detailed OCR regions,
   and does not embed base64 images or modify Phase 9 source artifacts.

These local stage endpoints execute the requested work and return the
persisted status/result; they do not return a queued job ID.

### 4.3 Active OpenAI handoff

1. The frontend calls handoff preflight. Preflight validates Phase 9.1
   artifacts, validates/resolves image references inside the video's storage
   directory, and reports evidence counts, warnings, estimated input size and
   the configured budget. It does not call OpenAI.
2. If preflight is ready, generation builds one chronological multimodal
   request containing the complete timestamped transcript/OCR and actual
   selected image bytes. Images are encoded in memory for the request; they
   are not persisted as base64.
3. The configured OpenAI Responses API model returns structured analysis. The
   backend validates the response and source references, then classifies
   topics/concepts as:
   - `explained` — supported by lecture evidence.
   - `mentioned` — present but not deeply taught.
   - `supplementary` — AI-added clarification, explicitly distinguished.
4. Visual understanding is converted to text with source frame IDs/timestamps.
   Repeated topics and visual descriptions are deterministically consolidated
   while retaining unique details and provenance.
5. The backend renders and validates the two Markdown files and status before
   installation. Output replacement is staged/atomic; failed generation
   preserves the previous valid handoff.
6. The user retrieves the context and prompt through API endpoints. The
   frontend offers the context download and prompt copy action. The user then
   manually uses these with Claude.

The configured `OPENAI_LECTURE_INPUT_TOKEN_BUDGET` is a preflight safety
estimate, not the provider tokenizer or exact model context limit. Its current
default is `128000`. Over-budget input is rejected before the provider call;
the system intentionally does not silently truncate evidence, drop images, or
split the lecture. The context output aims for roughly 2,000–3,500 words when
evidence supports it, but this is not a hard cap.

## 5. Frontend orchestration and retry semantics

- On the processing page, the frontend fetches video metadata and all stage
  statuses, then runs incomplete stages sequentially.
- Completed stages are skipped when the page rehydrates. A failed/interrupted
  stage stops the sequence and displays its error/warnings.
- **Retry Failed Stage** reloads persisted stage states, skips completed
  stages, and reruns the failed/interrupted target; it does not require
  re-uploading the video or rerunning earlier completed stages.
- The direct Claude handoff generation is synchronous from the API caller's
  perspective and can take longer than local stages. Its preflight is a
  separate request.
- The active path does not expose a general cancellation endpoint.
- If changing the processing dependency graph, update the frontend's ordered
  stage definitions, status hydration/retry behavior, backend stage contracts,
  and tests together.

## 6. API surface

Base prefix: `/api/v1`. Interactive API docs are available at `/docs` in
development mode. No application bearer-token authentication is currently
configured. Provider credentials stay on the backend.

### Core and local pipeline

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health/configuration status. `/api/health` is an unversioned alias. |
| `POST` | `/jobs` | Upload one video; returns `video_id` and media summary. |
| `GET` | `/jobs/{id}/metadata` | Retrieve full media/stream metadata. |
| `POST` / `GET` | `/jobs/{id}/audio/extract`, `/jobs/{id}/audio` | Extract audio and retrieve extraction metadata. |
| `POST` / `GET` | `/jobs/{id}/transcribe`, `/jobs/{id}/transcription` | Transcribe WAV and retrieve transcription status/metadata. |
| `GET` | `/jobs/{id}/transcript` | Retrieve complete timestamped transcript JSON. |
| `POST` / `GET` | `/jobs/{id}/frames/extract`, `/jobs/{id}/frames` | Extract periodic frames and retrieve status. |
| `GET` | `/jobs/{id}/frames/index` | Retrieve extracted frame index. |
| `POST` / `GET` | `/jobs/{id}/frames/select`, `/jobs/{id}/frames/selection` | Deduplicate/select frames and retrieve selection status. |
| `GET` | `/jobs/{id}/frames/selected` | Retrieve selected-frame metadata. |
| `POST` / `GET` | `/jobs/{id}/ocr` | Run or retrieve OCR results. |
| `POST` / `GET` | `/jobs/{id}/evidence/chunks` | Align evidence and retrieve chunk artifact. |
| `POST` / `GET` | `/jobs/{id}/ai-evidence` | Prepare/retrieve deterministic Phase 9.1 AI input. |

Most processing POST operations accept `retry=true`. Frame extraction also
supports `interval_seconds`; selection supports `threshold`,
`hash_algorithm`, and `max_selected`; evidence alignment supports chunk
duration/overlap overrides.

### Active handoff API

All paths below are under `/api/v1/jobs/{video_id}/claude-handoff`:

| Method | Suffix | Purpose |
|---|---|---|
| `GET` | `/preflight` | Validate input/budget without an OpenAI call. |
| `POST` | `/generate` | Generate first handoff from complete Phase 9.1 evidence. |
| `GET` | `/status` | Retrieve generation state, usage and output metrics. |
| `GET` | `/context` | Return `lecture_context.md` as Markdown text. |
| `GET` | `/prompt` | Return `claude_prompt.md` as Markdown text. |
| `POST` | `/regenerate` | Replace an existing handoff from current Phase 9.1 input. |

Use `/generate` for a first output; a valid prior handoff is replaced through
`/regenerate`. The generated status includes model/prompt version, actual
OpenAI usage where returned, estimated input tokens, source chunk/frame IDs,
context/visual/evidence/optimization metrics, warnings and artifact
availability. The approximate Claude text-token estimate is not OpenAI usage.

### Error contract

Domain errors use an envelope similar to:

```json
{
  "error": {
    "type": "ErrorType",
    "message": "Human-readable description"
  }
}
```

Common statuses include `400` (domain/request error), `401` (provider
authentication/configuration), `404` (video or prerequisite missing), `409`
(conflicting/running operation or invalid lifecycle), `413` (upload too
large), `422` (invalid input/evidence or preflight blocker), `429` (rate
limit), `502` (provider failure), `504` (provider timeout), and `500`
(unexpected error). Exact schemas are in the running OpenAPI document.

## 7. Filesystem artifact layout

Default upload root is `backend/Lecture2Notes_Output/uploads/`; it can be
overridden with `UPLOAD_DIRECTORY`. A typical video directory contains:

```text
<video_id>/
  <staged source video>
  source_metadata.json
  audio_extraction.json
  audio/
    <video_id>_extracted_audio.wav
  transcript.json
  subtitles.srt
  transcription.json
  frames/
    frames_metadata.json
    frame_*.jpg
    selected_frames_metadata.json
  frame_selection.json
  ocr_results.json
  ocr_text.txt
  evidence_chunks.json
  evidence_chunks_preview.md
  ai_input/
    ai_input_chunks.json
    ai_input_preview.md
    image_manifest.json
  ai_evidence_status.json
  claude_handoff/
    lecture_context.md
    claude_prompt.md
    handoff_status.json
```

Exact optional files depend on which stages ran and on legacy artifacts.
Artifact paths in API metadata are backend-local paths, not browser download
URLs. Use the supported API retrieval endpoints. The handoff does not copy
selected image files into its output directory; source images remain in the
Phase 9.1 storage tree.

## 8. Configuration

Settings are loaded from environment variables and the repository-root
`.env`; environment variables override defaults. Do not include secret values
in project summaries or source control.

Important settings (current code defaults unless stated otherwise):

| Variable | Current default / behavior | Role |
|---|---|---|
| `UPLOAD_DIRECTORY` | `./Lecture2Notes_Output/uploads` | Local video/artifact root. |
| `MAX_UPLOAD_SIZE_BYTES` | 2 GiB | Upload size limit. |
| `VIDEO_COMPRESSION_ENABLED` | `false` | Video compression is off by default. |
| `AUDIO_SAMPLE_RATE` / `AUDIO_CHANNELS` | 16000 / 1 | Extracted audio format. |
| `WHISPER_MODEL` | `small` | Local transcription model. |
| `WHISPER_DEVICE` / `WHISPER_COMPUTE_TYPE` | `auto` / `auto` | GPU auto-detection and compute selection. |
| `WHISPER_CPU_COMPUTE_TYPE` | `int8` | CPU fallback compute type. |
| `WHISPER_LANGUAGE` / `WHISPER_BEAM_SIZE` | `en` / `5` | Transcription language and decoding. |
| `WHISPER_VAD_FILTER` | `true` | Voice activity filtering. |
| `FRAME_EXTRACTION_INTERVAL_SECONDS` | Code default `5` seconds | Periodic frame sampling. |
| `FRAME_SIMILARITY_THRESHOLD` / `FRAME_HASH_ALGORITHM` | `8` / `dhash` | Duplicate-frame selection. |
| `FRAME_MAX_SELECTED` | `0` (unlimited) | Optional selected-frame cap. |
| `OCR_ENGINE` / `OCR_LANGUAGE` | `tesseract` / `eng` | Local OCR backend/language. |
| `OCR_CONFIDENCE_THRESHOLD` | `0` | Minimum OCR region confidence. |
| `EVIDENCE_CHUNK_DURATION_SECONDS` / `EVIDENCE_CHUNK_OVERLAP_SECONDS` | `300` / `30` | Timestamped evidence windows. |
| `OPENAI_API_KEY` | Empty | Backend-only provider credential. |
| `OPENAI_MODEL` | `gpt-4.1` | Active multimodal model. |
| `OPENAI_TIMEOUT` / `OPENAI_MAX_RETRIES` | `60` / `2` | Provider request controls. |
| `OPENAI_IMAGE_BATCH_SIZE` / `OPENAI_IMAGE_DETAIL` | `4` / `high` | Image request configuration. |
| `OPENAI_LECTURE_INPUT_TOKEN_BUDGET` | `128000` | Active full-lecture preflight estimate/budget. |
| `OPENAI_SYNTHESIS_INPUT_TOKEN_BUDGET` | `32000` | Alternate Phase 11 workflow only. |
| `ANTHROPIC_API_KEY` | Empty | Not required by the active workflow. |
| `CORS_ALLOWED_ORIGIN` | `http://localhost:5173` | Allowed local frontend origin. |

Configuration note: the current `.env.example` specifies a 60-second frame
interval and 400/40-second evidence chunks, while `config.py` code defaults
remain 5 seconds and 300/30 seconds. The root `.env` or process environment is
the effective runtime configuration; resolve this discrepancy deliberately
when revising defaults or setup docs.

## 9. Alternate and legacy implementation

- `/api/v1/jobs/{video_id}/openai/*` exposes the retained resumable
  chunk-analysis workflow. It uses persisted batch/chunk state and its own
  in-process background execution. It is not called by the active frontend
  handoff.
- `/api/v1/jobs/{video_id}/synthesis/*` exposes retained Phase 11 lecture
  synthesis. It consumes historical chunk-analysis artifacts and is not an
  active handoff prerequisite.
- The Phase 12 route module exists but is not mounted by the active API
  router. The shared `claude-handoff` URL is served by optimized Phase 10.
- `settings` and `artifacts` routers are mounted but currently contain no
  useful endpoints.
- The `worker/` runner is currently a placeholder, not a queue consumer.

Do not treat retained code or historical docs as the active product path
unless the design explicitly selects that path and updates routing, frontend
orchestration, persisted artifact contracts, and tests.

## 10. Current constraints and design considerations

1. **Evidence preservation:** Phase 9 and Phase 9.1 artifacts are source
   inputs. Keep them immutable during handoff generation and retain chunk,
   segment, frame and timestamp references.
2. **No silent loss:** The active handoff must not silently truncate transcript
   or OCR evidence, discard selected images, or split the request. Over-budget
   input currently fails preflight.
3. **External data minimization:** Send only evidence required for analysis;
   never send the original video, audio, secrets or local filesystem paths.
4. **Provider boundary:** OpenAI integration is behind the backend service and
   uses the Responses API. Claude is not a backend provider integration.
5. **Filesystem durability:** Persist status/artifacts atomically and retain
   previous valid handoff files on failure. Do not assume multi-host storage,
   a database-backed job queue, or distributed locks.
6. **Synchronous handoff:** Active handoff generation is synchronous and can
   exceed typical short HTTP request durations. Any async redesign should
   account for status persistence, restart recovery, duplicate generation,
   retries and UI progress.
7. **Compatibility:** Keep video IDs, stage status contracts, artifact
   schemas, source references and frontend status types aligned. Use
   `backend/tests` and `frontend` checks for behavior changes.
8. **Versioned workflows:** Chunk analysis/Phase 11 and simplified Phase 10
   have different inputs, outputs and lifecycle semantics. Avoid mixing their
   artifacts or assuming they form one active chain.
9. **Security:** Validate video IDs and keep resolved image paths inside the
   corresponding video directory. Keep CORS limited to the intended frontend
   origin and avoid returning absolute paths or payloads unnecessarily.
10. **Configuration truth:** Code defaults, `.env.example`, and each
    developer's root `.env` can differ. Check the effective setting before
    attributing behavior to a default.

## 11. Development and validation

Backend (from `backend/`):

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
python -m scripts.run_api
python -m pytest
```

Frontend (from `frontend/`):

```powershell
npm install
npm run dev
npm test
npm run lint
npm run build
```

The frontend runs at `http://localhost:5173`; the API defaults to
`http://127.0.0.1:8000`. Automated backend tests normally mock faster-whisper,
Tesseract, and OpenAI behavior as needed; a live OpenAI test is optional and
can consume API credits. Use the running backend's `/openapi.json` as the
authoritative route/schema source.

## 12. Useful source and documentation map

- [`../backend/app/core/config.py`](../backend/app/core/config.py) — runtime
  settings and defaults.
- [`../backend/app/api/v1/router.py`](../backend/app/api/v1/router.py) — active
  router registration.
- [`../backend/app/api/v1/routes/jobs.py`](../backend/app/api/v1/routes/jobs.py)
  — upload and local processing routes.
- [`../backend/app/services/video/`](../backend/app/services/video/) — local
  media/evidence processing.
- [`../backend/app/services/phase10_handoff.py`](../backend/app/services/phase10_handoff.py)
  — active optimized handoff flow.
- [`../frontend/src/services/lectureService.ts`](../frontend/src/services/lectureService.ts)
  and [`../frontend/src/hooks/useJobStatus.ts`](../frontend/src/hooks/useJobStatus.ts)
  — API calls, stage order, hydration and retry behavior.
- [`1_API.md`](./1_API.md) — frontend-facing API reference.
- [`2_Backend_Flow.md`](./2_Backend_Flow.md) — current backend lifecycle.
- [`implementation.md`](./implementation.md) — active handoff implementation
  details and retained workflow history.
- [`Lecture2Notes_AI_Implementation_Roadmap.md`](./Lecture2Notes_AI_Implementation_Roadmap.md)
  — phase status and design principles.
- [`Updated_PRD_Phase_10_to_Final.md`](./Updated_PRD_Phase_10_to_Final.md)
  — revised post-Phase-9.1 requirements and active-flow clarification.
