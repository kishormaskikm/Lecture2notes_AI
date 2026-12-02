---
title: "Lecture2Notes AI - System Design"
subtitle: "Local-first, multimodal lecture processing and technical note generation"
author: "Product Engineering"
date: "26 November 2026"
lang: en
---

# Document control

| Field | Value |
|---|---|
| Product | Lecture2Notes AI |
| Document | System Design Document (SDD) |
| Version | 1.0 |
| Status | Proposed implementation design |
| Source of truth | Lecture2Notes AI PRD v1.0 |
| Primary target | One English screen-recorded lecture per job |
| Primary subjects | System Design and AI Engineering |
| Expected source size | Approximately 500 MB-1 GB and up to about 2 hours |

> **Design status:** This document translates the discovery decisions and PRD into an implementable MVP architecture. Where hardware, model, thresholds, or UI packaging have not been validated, values are described as configurable defaults or open decisions rather than guaranteed constraints.

# 1. Executive summary

Lecture2Notes AI is a local-first application that converts one locally stored technical lecture video into structured, timestamp-linked study material. The lecture typically contains both spoken explanations and screen content: architecture diagrams, whiteboard sketches, code editors, terminals, or browser-based demonstrations. The source videos do not have subtitles.

The system must not upload the original video to Claude. It processes media locally, extracts an English transcript and a carefully selected set of meaningful visual frames, aligns these evidence sources on a shared timeline, and sends only the selected transcript segments, OCR text, and relevant screenshots/crops to the Claude API.

The proposed MVP is a local web application with a React + TypeScript frontend, a Python FastAPI backend, a checkpointed local worker, FFmpeg/OpenCV/faster-whisper processing, SQLite metadata storage, and a local job workspace. Claude performs segment-level understanding and final lecture synthesis. The application exports Markdown, PDF, SRT subtitles, transcript/evidence JSON, and editable Excalidraw diagrams.

The architecture intentionally separates deterministic media extraction from probabilistic AI interpretation. This makes local extraction reusable, API costs controllable, failures recoverable, and generated claims traceable to the source lecture.

# 2. Goals, non-goals, and design principles

## 2.1 Goals

1. Accept one local video per job, including a large screen recording around 1 GB and two hours long.
2. Extract English speech with usable timestamps and produce an SRT file.
3. Detect meaningful visual changes without storing or analyzing every video frame.
4. Capture whiteboard/architecture states and important live-coding evidence.
5. Align speech, screenshots, OCR, and code snippets by timestamp.
6. Create topic-based notes with links back to the original lecture timeline.
7. Create two editable diagram representations: an original-style reconstruction and a cleaner improved technical diagram.
8. Explain selected important code snippets; do not reproduce an entire application or every line of code.
9. Export Markdown, PDF, Excalidraw, SRT, and structured intermediate files.
10. Persist stage checkpoints so completed work is not repeated after an interruption.

## 2.2 Non-goals for the MVP

- Processing an entire course folder or running multiple lecture jobs concurrently.
- Uploading the original video or full extracted audio to Claude.
- Pixel-perfect recreation of hand-drawn diagrams.
- Guaranteed recovery of exact source code from low-resolution video frames.
- Full source-code reconstruction, codebase generation, or replacement application generation.
- A general-purpose video editor, LMS, collaborative note platform, or publishing integration.
- A dedicated animated/step-by-step replay of every incremental whiteboard stroke. The MVP retains timestamped visual events and explains meaningful changes; a dedicated diagram-evolution view can follow after validation.

## 2.3 Design principles

- **Local-first:** raw video, audio extraction, frame decoding, OCR, and working files remain on the user's device by default.
- **Evidence before inference:** generated notes and diagrams must be grounded in transcript and selected visual evidence.
- **Selective cloud use:** only bounded, relevant evidence is sent to Claude.
- **Checkpoint every expensive stage:** persist outputs before marking a stage complete.
- **Stream, do not buffer:** large files and media streams must not be loaded fully into application memory.
- **One job at a time:** keep initial orchestration and resource usage understandable.
- **Configurable thresholds:** sampling rates, model identifiers, chunk duration, and image limits must be configurable and benchmarked.
- **Human-readable outputs:** notes should be useful outside the application and diagrams must remain editable.

# 3. Confirmed decisions and assumptions

| Area | Decision / assumption | Status |
|---|---|---|
| Video type | Screen recordings | Confirmed |
| On-screen content | Diagrams/whiteboards and live coding | Confirmed |
| Diagram outputs | Original-style recreation plus improved diagram | Confirmed |
| Code notes | Concepts and important code parts only; no full code dump | Confirmed |
| Notes structure | Topic-based notes with source timestamps | Confirmed |
| Job selection | One video at a time | Confirmed |
| AI provider | Claude API integration | Confirmed |
| Export formats | Markdown, PDF, and Excalidraw, plus SRT/transcript artifacts | Confirmed |
| Lecture language | English | Confirmed |
| Note depth | Complete learning notes: deep concepts, practical examples, comparisons, best practices, interview questions | Confirmed |
| Local processing | Video/audio/frame processing occurs on the user's computer | Confirmed product direction |
| UI form | Local browser UI served by FastAPI | Proposed MVP choice from PRD |
| Desktop packaging | Tauri/Electron or equivalent | Deferred |
| Progressive diagram snapshots | Keep meaningful timestamped visual changes; dedicated evolution timeline deferred | Open / deferred |
| Hardware | CPU fallback; GPU acceleration when available | Required design behavior; target machine TBD |
| Claude model | Configurable model identifier | Proposed; select after API/hardware tests |
| Processing thresholds | Start with configurable defaults and tune using sample lectures | Open / benchmark required |

# 4. System context and architecture overview

## 4.1 System context

The user interacts with a local browser application. The backend stages a working copy of the selected video on local disk and coordinates the processing pipeline. A worker performs media extraction and local AI inference. The Claude API is the only external AI dependency in the MVP; raw video is never sent to it.

![Logical architecture overview](Lecture2Notes_AI_System_Design_assets/architecture.png)

### Trust boundaries

1. **Browser to local backend:** localhost-only API traffic. The browser may upload the selected file to the local backend using a streaming request.
2. **Local processing boundary:** source video, audio, frames, OCR output, transcript, SQLite database, and generated artifacts remain on the device.
3. **External provider boundary:** selected transcript segments, OCR text, selected screenshots/crops, and minimal context are transmitted to Claude after user disclosure/consent.
4. **Artifact boundary:** generated outputs are written to the job's output directory. The application must not execute generated code or open arbitrary paths received from the model.

## 4.2 High-level component responsibilities

| Component | Technology | Responsibility |
|---|---|---|
| Local UI | React + TypeScript | Video selection, settings, progress, transcript/evidence preview, export links |
| API | Python + FastAPI | Job lifecycle, settings, artifact access, progress events |
| Orchestrator | Python service | State machine, dependency management, checkpoint validation, retry/cancel/resume |
| Worker | Dedicated local process | Runs CPU/GPU-heavy media and AI stages without blocking API event loop |
| Media tools | FFmpeg + FFprobe | Metadata inspection, audio extraction, time-based frame decoding |
| Speech-to-text | faster-whisper | English transcript, timestamped segments, optional word timestamps |
| Visual analysis | OpenCV + image hashing/SSIM | Low-resolution scan, screen-change detection, deduplication, candidate frame selection |
| OCR | PaddleOCR or Tesseract | Extract visible text and code-like regions from selected frames |
| Evidence aligner | Python | Associate transcript, OCR, frames, and code evidence into time windows |
| AI reasoning | Claude API | Segment understanding, lecture synthesis, notes, and diagram specifications |
| Persistence | SQLite + local filesystem | Job state, stage runs, artifacts, evidence, usage records |
| Exporter | Pandoc/LaTeX or equivalent + Excalidraw export | Markdown, PDF, diagram render, and validation |

## 4.3 Deployment topology

The MVP runs on one user's machine:

- FastAPI serves the API and, in the final local build, can serve the compiled React frontend.
- The worker runs as a separate process managed by the local app supervisor. This prevents FFmpeg, Whisper, OCR, or Claude waits from blocking HTTP request handling.
- SQLite uses a local database file. The filesystem stores large artifacts; SQLite stores metadata and paths, not binary media.
- The browser communicates with FastAPI through `localhost` only.
- No remote database, cloud object store, or distributed task broker is required for the MVP.

A desktop shell may be added later if native file selection, startup management, or OS credential integration becomes cumbersome in a browser-first deployment.

# 5. Core processing pipeline

![Processing pipeline](Lecture2Notes_AI_System_Design_assets/pipeline.png)

## 5.1 Stage 0 - Select and stage the video

- User selects one video using the browser file picker.
- Frontend sends the file to the local backend. The backend streams it to a temporary `.part` file in fixed-size blocks; it must never call a full-file read into RAM.
- Backend validates the final size, calculates SHA-256, atomically renames the staging file, and creates the job record.
- UI displays filename, size, and duration once metadata preflight completes.

**Implementation notes**

- Use a configurable maximum file size and a preflight free-disk-space check. Do not assume every device has enough free space for source + extracted audio + selected frames + exports.
- The source is copied into the application's local workspace; the user's original file is never modified.
- A source fingerprint (hash, size, modified time) is stored to prevent stale intermediate artifacts from being reused if the file changes.
- Keep the staged source until successful completion by default; allow cleanup afterward through an explicit retention setting.

## 5.2 Stage 1 - Media preflight

Use FFprobe to inspect:

- Container, duration, file size, video codec, frame rate, frame dimensions, and available audio streams.
- Whether an audio stream exists and whether the video can be decoded.
- Whether the input is encrypted, corrupt, or unsupported.
- Estimated working-space requirements.

Fail fast with a user-readable message before starting expensive processing. Do not reject a large video solely because of file size when local disk and decoder constraints are satisfied.

## 5.3 Stage 2A - Audio extraction and transcription

### Audio extraction

FFmpeg extracts the audio stream to a local mono format suitable for speech recognition. A practical default is 16 kHz mono FLAC to preserve speech detail while avoiding uncompressed WAV growth; an optional compressed format may be used after quality benchmarking.

Example command (illustrative):

```bash
ffmpeg -i input.mp4 -vn -ac 1 -ar 16000 -c:a flac audio.flac
```

The application must detect and select the correct audio stream when a file contains multiple tracks.

### Audio chunking

- Process long audio as independently checkpointed chunks, initially around 5-10 minutes each.
- Include a small overlap (for example, 5-10 seconds) between adjacent chunks to avoid losing words at chunk boundaries.
- Reconcile overlapping transcript segments by timestamp and text similarity; do not duplicate overlap text in the final SRT.
- Chunk duration and overlap remain configurable and must be tuned on actual hardware and lecture samples.

### Transcription

Use faster-whisper with English selected initially. Detect GPU availability and choose a supported compute mode; provide CPU fallback (for example INT8 quantization) rather than requiring CUDA.

Persist each chunk's transcript as soon as it completes. Store timestamps in seconds as numeric values and render `HH:MM:SS,mmm` only when creating SRT. Word-level timestamps can be enabled for selected use cases, but segment-level timestamps are the baseline to control processing overhead.

### Output

- `transcript.json`: timestamped transcript segments, language, model/config metadata, and warnings.
- `subtitles.srt`: standard subtitle file.
- Optional transcription confidence/diagnostics where available; confidence must not be fabricated if the model does not expose it.

## 5.4 Stage 2B - Visual scanning and selective frame extraction

The video is decoded locally. The system must not save every frame or send a video clip to Claude.

### Candidate generation

1. Scan at a low resolution (for example, 640x360) at a configurable baseline sampling rate (initially about one frame per second).
2. Compute lightweight visual signatures, such as perceptual hash, histogram difference, or SSIM, between successive samples.
3. Detect meaningful screen changes: new whiteboard content, slide changes, code editor changes, terminal output, browser/dashboard state changes, and scrolling into a new relevant section.
4. Retain candidate timestamps and only persist selected full-resolution frames/crops.
5. Merge near-duplicate candidates and enforce a minimum time gap except when rapid changes are meaningful.
6. Keep periodic fallback samples for long visually stable periods so that a static screen with a changing explanation is not completely invisible to the visual pipeline.

### Selection rules

- Combine visual-change score with OCR text difference and transcript context when available.
- Capture a frame after a meaningful change stabilizes; optionally keep a nearby preceding frame when it helps show the transition.
- Prefer frames that expose an architecture diagram, code block, terminal output, or named component.
- Keep a content-density-aware selection target, not a hard-coded universal frame count. A diagram-heavy lecture may legitimately require more frames than a static slide lecture.
- Deduplicate across adjacent processing segments. A frame is stored once and referenced by multiple segments when needed.

### OCR and crops

Run OCR on selected frames, not on every decoded sample. Store recognized text, bounding boxes, and confidence values where the OCR engine provides them. Detect code-editor/terminal-like regions and create crops while retaining the original full frame for context.

OCR is supporting evidence, not ground truth. For small or blurry code, keep the source crop and label the extracted text as uncertain instead of silently completing missing characters.

### Visual output

`visual_index.json` records frame ID, timestamp, source frame dimensions, stored crop paths, OCR text, region boxes, change score, and a best-effort visual category such as `architecture_diagram`, `code_editor`, `terminal`, `slide`, or `other`.

## 5.5 Stage 3 - Timeline alignment and segment construction

The aligner joins the transcript and visual index using timestamps.

- Begin with processing windows of approximately 5-10 minutes.
- Add a modest overlap between adjacent AI segments (for example, 15-30 seconds) to retain continuity when a concept crosses a boundary.
- Attach transcript entries by start/end time and attach visual evidence by capture timestamp.
- Include a short context summary from the preceding segment when needed.
- Preserve the absolute source timestamp even when content is sent in a segment-relative payload.
- Keep each frame's evidence ID stable so final notes and diagrams can point to it.

Topic boundaries may be refined from transcript structure, but fixed windows remain the fallback. The first version should optimize for reliable data contracts, not perfect automatic topic segmentation.

## 5.6 Stage 4 - Claude segment analysis

Send one bounded segment at a time. Each request may include:

- Segment ID and absolute time range.
- Transcript text with timestamps.
- A short previous-segment context summary.
- Selected images/crops relevant to that time range.
- OCR text and evidence IDs.
- Instructions to focus on concepts, architecture, and high-value implementation details.

Claude returns structured findings, not final polished notes. Expected fields include:

- Concepts, definitions, rationale, and mechanisms.
- Important architecture components and relationships.
- Meaningful diagram changes detectable from the evidence.
- Important code excerpts only, with explanation and source timestamp.
- Examples, trade-offs, limitations, and best practices supported by the lecture.
- Uncertain speech, unreadable code, ambiguities, and inferred facts.
- References to transcript spans and visual evidence IDs.

Persist each segment result immediately. Use bounded retries with exponential backoff for transient errors. Do not indefinitely retry invalid requests or authentication failures.

## 5.7 Stage 5 - Whole-lecture synthesis

After all segment analyses complete, send their compact structured findings to Claude for a final synthesis. The synthesis stage:

1. Merges repeated concepts introduced in different segments.
2. Builds a topic-based structure while preserving source timestamps.
3. Organizes related concepts even if the instructor discussed them at different times.
4. Creates detailed technical explanations suitable for independent study.
5. Includes important code snippets only, with an explanation of why they matter.
6. Adds practical examples, comparisons, trade-offs, limitations, best practices, interview questions, and a revision checklist.
7. Distinguishes lecture-derived information from labelled supplemental technical context.
8. Flags unsupported, ambiguous, or inferred content.

Do not force a section into the notes if the lecture does not cover it and there is no clearly labelled supplemental explanation.

## 5.8 Stage 6 - Diagram generation

Generate two distinct editable Excalidraw diagrams when the lecture contains adequate diagram evidence:

- **Original-style recreation:** preserve visible components, labels, and relationships as closely as the selected source frames allow. This is a best-effort reconstruction, not a pixel-perfect copy.
- **Improved technical diagram:** use a cleaner layout, consistent shapes, labels, grouping, and readable connectors while preserving the same supported technical meaning.

Every diagram should store its source timestamps and evidence IDs in accompanying metadata or notes. Inferred nodes/edges must be called out. The improved diagram must not silently add components, protocols, or relationships that were not evidenced or explicitly labelled as supplemental.

Use a valid Excalidraw document structure and validate JSON before export. Render a preview to PNG/SVG for inclusion in Markdown/PDF where practical. Preserve the `.excalidraw` file as the editable artifact.

A dedicated step-by-step diagram evolution timeline is deferred; the visual index still keeps timestamped change events to support a future feature.

## 5.9 Stage 7 - Notes and export

The final study package contains:

- `notes.md`: topic-based technical notes with clickable/local timestamp references and relative image links.
- `notes.pdf`: rendered reading copy.
- `subtitles.srt`: timestamped English subtitles.
- `transcript.json`: structured transcript.
- `diagrams/*.excalidraw`: editable diagram files.
- `diagrams/rendered/*`: preview images for notes and PDF.
- `visual_index.json`, `segments/*.json`, and `processing_manifest.json`: traceability and recovery data.

Before marking the job complete, validate that required files exist, Markdown/PDF can be opened, SRT timestamps are valid, and Excalidraw JSON passes structural checks.

# 6. AI prompt and evidence strategy

## 6.1 Two-pass reasoning model

| Pass | Input | Output | Why |
|---|---|---|---|
| Segment analysis | One transcript/visual segment plus adjacent context | Structured segment JSON | Bounds context size and creates reusable checkpoints |
| Lecture synthesis | All compact segment findings plus metadata | Complete topic-based notes and diagram specs | Merges concepts across the full lecture |

Do not send the full transcript and every screenshot in one request. Do not assume a single two-hour prompt will fit or produce better results.

## 6.5 Phase 9.1 deterministic evidence preparation

Before a future AI phase sends evidence to a provider, Phase 9.1 converts `evidence_chunks.json` into compact `ai_input/` artifacts. It preserves timestamped transcript segments, frame IDs/timestamps, consolidated OCR text and backend-resolvable relative frame paths. It excludes detailed OCR regions and bounding boxes, never embeds image base64 data, and does not call an AI provider. Image paths are resolved only inside the video-specific artifact directory. The original Phase 9 artifact remains unchanged.

## 6.2 Evidence IDs and provenance

Every evidence item should have a stable ID, for example:

- `T-000123`: transcript segment/span.
- `F-000042`: selected frame.
- `C-000017`: crop.
- `O-000042-01`: OCR block.

Generated note sections should reference relevant evidence IDs internally. The exported notes can present readable timestamps such as `[00:12:35]`; the application can use the evidence IDs to open the corresponding frame or source video time.

## 6.3 Factuality rules

- Do not invent missing code characters, methods, class names, architecture nodes, or protocols.
- If OCR is uncertain, explain the visible concept and mark exact code as partial/unreadable.
- Label any additional background knowledge as **Supplemental explanation**.
- Keep separate the instructor's original approach and an AI-suggested improvement.
- Retain the original frame reference for each reconstructed diagram.
- Ask for human review when source evidence conflicts or is insufficient.

## 6.4 API cost controls

- Select a configurable Claude model; do not hard-code model IDs in business logic.
- Resize images and crop to useful regions without removing context.
- Deduplicate images and avoid resending a frame unless cross-segment continuity requires it.
- Prefer OCR text for readable material and reserve images for diagram/layout understanding or uncertain OCR.
- Track input/output token usage from provider responses when available, request IDs, image count, and estimated cost using a configurable pricing table.
- Do not store API keys in the frontend, SQLite, logs, or exported notes.
- Start with sequential segment requests; consider bounded parallel or batch processing only after reliability and cost are measured.

# 7. Data model and local storage

## 7.1 Job workspace

```text
Lecture2Notes_Output/
  <job-id-or-lecture-slug>/
    source/
      original_video.ext
      source_metadata.json
    audio/
      audio.flac
      chunks/
        audio_000.flac
        audio_001.flac
    transcript/
      transcript.json
      subtitles.srt
      chunks/
        transcript_000.json
    frames/
      selected/
      crops/
    visual_index.json
    segments/
      segment_000.json
      segment_001.json
    synthesis/
      lecture_findings.json
      diagram_specs.json
    diagrams/
      topic_original.excalidraw
      topic_improved.excalidraw
      rendered/
        topic_original.png
        topic_improved.png
    notes.md
    notes.pdf
    processing_manifest.json
    logs/
      job.log
```

Temporary audio can be deleted after all dependent stages complete if retention is disabled. Selected frame evidence should be retained at least until export validation because it supports provenance and diagram review. Cleanup must be explicit and must not delete the user's original source file.

## 7.2 SQLite entities

| Table | Important fields | Purpose |
|---|---|---|
| `jobs` | `job_id`, `source_name`, `source_path`, `source_hash`, `size_bytes`, `duration_ms`, `status`, `output_path`, timestamps | One lecture processing job |
| `stage_runs` | `stage_id`, `job_id`, `stage_name`, `status`, `attempt`, `input_fingerprint`, `output_path`, error, timestamps | Checkpoint and retry state |
| `segments` | `segment_id`, `job_id`, `start_ms`, `end_ms`, transcript ref, visual refs, analysis path, status | AI processing windows and findings |
| `artifacts` | `artifact_id`, `job_id`, `type`, `path`, `checksum`, `source_time_range`, created_at | Exported and intermediate outputs |
| `api_usage` | `job_id`, `segment_id`, `provider`, `model`, `request_id`, input/output usage, image_count, estimated_cost | Cost and API traceability |
| `app_settings` | non-secret configuration only | Model preference, thresholds, retention options |

Store large blobs (video, audio, images, JSON outputs) on the filesystem, not as SQLite BLOBs. Add indexes on `jobs.status`, `stage_runs.job_id`, `segments.job_id`, and `artifacts.job_id`.

## 7.3 Checkpoint and idempotency strategy

Each stage has a versioned input fingerprint formed from source hash, stage configuration, and relevant upstream artifact checksums. A stage is reusable only when the input fingerprint matches and all expected output files pass validation.

Write stage outputs to temporary paths first. Flush/close files, validate them, then atomically rename into their final paths and commit the stage as `COMPLETED`. On restart, any stage left `RUNNING` is treated as interrupted; the orchestrator verifies outputs and either resumes from the last valid checkpoint or marks the stage for retry.

Changing a model, sampling threshold, prompt version, or source file invalidates only dependent stages. For example, changing the Claude prompt should not force audio extraction and transcription to run again.

# 8. API design

All endpoints are local-only and versioned under `/api/v1`. The examples below describe proposed contracts for the MVP.

## 8.1 Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | Confirm local API and worker availability |
| `POST` | `/api/v1/jobs` | Create a job and stream one video file to local staging |
| `GET` | `/api/v1/jobs/{job_id}` | Read job status, current stage, progress, and error summary |
| `GET` | `/api/v1/jobs/{job_id}/events` | Server-Sent Events stream for progress and log events |
| `POST` | `/api/v1/jobs/{job_id}/actions` | Resume, cancel, or retry a failed stage |
| `GET` | `/api/v1/jobs/{job_id}/artifacts` | List generated/intermediate artifacts |
| `GET` | `/api/v1/jobs/{job_id}/artifacts/{artifact_id}` | Download/open an approved artifact by ID |
| `GET` | `/api/v1/settings` | Read non-secret settings and whether a key is configured |
| `PUT` | `/api/v1/settings` | Update settings and submit/update provider credentials securely |

Never accept arbitrary filesystem paths from the browser or model as artifact download targets. Resolve artifact IDs through the database and ensure the final path remains inside the configured job workspace.

## 8.2 Create job request

`POST /api/v1/jobs` uses `multipart/form-data` with:

- `file`: selected video.
- `options`: JSON settings snapshot for the job (language, model alias, chunk duration, frame sampling mode, retention choices).

Example response:

```json
{
  "job_id": "job_01J...",
  "status": "QUEUED",
  "source_name": "system-design-lecture.mp4",
  "status_url": "/api/v1/jobs/job_01J..."
}
```

The backend should reject duplicate active uploads only when the user has explicitly chosen the same source/job; identical files may still be reprocessed with different settings.

## 8.3 Job status response

```json
{
  "job_id": "job_01J...",
  "status": "TRANSCRIBING",
  "current_stage": "audio_transcription",
  "progress": {
    "completed_units": 4,
    "total_units": 12,
    "unit": "audio_chunk"
  },
  "created_at": "2026-11-26T10:00:00Z",
  "updated_at": "2026-11-26T10:18:00Z",
  "can_resume": false,
  "can_cancel": true,
  "error": null
}
```

Progress may be indeterminate for stages where a reliable total cannot be calculated. Do not show fake percentage completion. Show stage-level status and elapsed time in that case.

## 8.4 Job actions

```json
{
  "action": "retry",
  "stage": "claude_segment_analysis"
}
```

Supported actions:

- `resume`: continue from the last valid checkpoint.
- `cancel`: stop safely at a stage boundary or chunk boundary and retain completed outputs.
- `retry`: rerun a failed stage after validating dependencies. A caller cannot retry a stage while another job is actively using the single worker.

# 9. Job lifecycle and orchestration

## 9.1 Job states

`QUEUED -> PREFLIGHT -> EXTRACTING_AUDIO / SCANNING_VIDEO -> TRANSCRIBING / OCR_INDEXING -> ALIGNING -> SEGMENT_ANALYSIS -> LECTURE_SYNTHESIS -> DIAGRAM_GENERATION -> EXPORTING -> COMPLETED`

Terminal or control states: `FAILED`, `CANCELLED`, `PAUSED`, `NEEDS_ATTENTION`.

Audio and visual branches may execute sequentially or in limited parallelism after resource profiling. For the first reliable build, prefer sequential execution if GPU/CPU contention creates unpredictable performance.

## 9.2 Stage states

`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `SKIPPED`, `CANCELLED`, `INTERRUPTED`.

Each stage record includes attempt count, configuration/input fingerprint, start/end times, error category, and output references.

## 9.3 Worker policy

- Only one lecture job can be actively processed at a time in the MVP.
- Heavy media/model stages execute in a worker process.
- API endpoints remain responsive while the worker runs.
- Cancellation is cooperative: the worker checks cancellation between chunks and safe stage boundaries.
- After a crash/restart, the orchestrator reconciles database state with filesystem outputs before scheduling work.

# 10. Failure handling and recovery

| Failure | Expected behavior |
|---|---|
| Unsupported/corrupt video | Fail preflight with a useful error; do not start transcription |
| No audio stream | Offer visual-only processing or fail with a clear explanation; MVP may mark transcription unavailable |
| Insufficient disk space | Stop before heavy processing and show required/available space where measurable |
| Whisper model unavailable | Offer model download/configuration or CPU fallback; preserve staged source |
| CUDA/GPU failure | Retry using configured CPU fallback if supported; do not corrupt transcript chunks |
| OCR failure | Continue with image evidence and record OCR warning |
| Claude timeout / transient 5xx / rate limit | Bounded retry with backoff; preserve segment inputs and completed analyses |
| Claude authentication / invalid request | Stop the affected stage and show a specific settings/request error; do not loop retries |
| Claude output invalid JSON | Retry once with schema-repair instruction or mark segment for review; preserve raw response securely in job workspace if enabled |
| Excalidraw validation fails | Retry diagram generation with validation error; retain notes and other successful artifacts |
| PDF renderer unavailable | Keep Markdown and other outputs; mark PDF export failed and allow retry |
| Process/application restart | Reconcile stage checkpoints and resume from last valid output |
| User cancels | Stop at a safe boundary, retain completed work, mark job `CANCELLED` or `PAUSED` |

Retries must be bounded and stage-specific. Never erase successful upstream outputs because a downstream stage failed.

# 11. Security and privacy

1. Bind the local API to `127.0.0.1` by default, not `0.0.0.0`.
2. Restrict CORS to the exact local frontend origin. Validate Origin/Host headers where appropriate to reduce browser-based local-service abuse.
3. Keep the Claude API key on the backend. Prefer OS credential storage; environment variables are an acceptable development fallback. Never persist plaintext keys in SQLite or logs.
4. Before the first Claude request for a job, explain exactly what leaves the machine: selected transcript text, selected screenshots/crops, OCR text, and bounded context. The original video and full audio are not sent.
5. Keep all source files in the local job workspace by default. Provide a clear retention/cleanup setting.
6. Validate file extension, container signature, actual media streams, file size, and generated artifact paths. Treat video metadata and OCR/model output as untrusted input.
7. Never execute code extracted from the video or generated by Claude.
8. Sanitize filenames and use generated job IDs for workspace directories to prevent path traversal.
9. Limit logs to operational metadata; redact credentials and avoid logging full transcript or screenshot payloads by default.
10. Make artifact links local and job-scoped; do not expose arbitrary filesystem reads.

# 12. Performance, resource, and cost design

## 12.1 Memory and disk

- Stream the upload to disk in blocks.
- Decode video one frame at a time at reduced resolution for the scanning pass.
- Do not retain all decoded frames in memory.
- Persist only selected full-resolution frames and crops.
- Process audio and AI analysis in chunks; release large objects after each stage.
- Preflight required disk space and display the temporary workspace size.

## 12.2 GPU/CPU behavior

- Detect CUDA availability and compatible device/runtime at startup.
- Use a configurable GPU compute mode when available.
- Provide CPU quantized fallback; do not make GPU a hard dependency.
- Avoid running OCR, Whisper, and heavy OpenCV operations concurrently until benchmarks prove that the machine can handle them.
- Record model name, compute type, device, stage duration, and memory diagnostics for performance tuning.

## 12.3 Frame selection and model-call budget

The number of useful frames depends on lecture density. Start with low-resolution scanning at about one frame per second and tune change-detection/OCR thresholds against representative whiteboard and coding videos. Do not promise a fixed number of frames per two-hour lecture.

Store frames once and reference them from multiple segments. Use OCR for clear text; send image crops only when visual layout or uncertain text requires model interpretation. Expose the selected image count and token usage/cost estimate in the job summary.

## 12.4 Measured service targets

No fixed end-to-end processing time is committed before target hardware is known. The Phase 0 proof of concept must record:

- Upload/staging duration.
- FFprobe and audio extraction duration.
- Transcription real-time factor.
- Frame scan throughput and selected-frame ratio.
- OCR throughput.
- Claude requests, usage, latency, and estimated cost.
- Peak RAM, GPU memory (if applicable), and disk growth.
- Export duration and final artifact sizes.

# 13. Observability and diagnostics

Each job should expose:

- Current stage, stage status, elapsed time, and measurable progress units.
- Number of audio chunks completed and transcript segments created.
- Number of frames scanned, selected, deduplicated, and OCR-processed.
- Number of AI segments analyzed and failed/retried.
- Claude model alias, request IDs, token counts, image counts, and estimated cost when available.
- Warnings for low-quality audio, unreadable code, uncertain diagram interpretation, or missing visual evidence.
- Artifact paths and validation status.

Use structured logs with `job_id`, `stage_id`, `segment_id`, and correlation/request ID. Provide a sanitized diagnostic bundle that excludes API secrets and, by default, excludes full video, audio, transcript, and image payloads.

# 14. User interface behavior

| Screen | Required behavior |
|---|---|
| Home / Select video | Select a single local video; show filename, size, and duration; start or cancel upload |
| Processing job | Show ordered stage status, elapsed time, honest progress, warnings, pause/cancel/resume controls |
| Job details | Show transcript/SRT status, selected frame count, segment count, API usage, cost estimate, and artifact list |
| Results | Open Markdown/PDF; open Excalidraw files; reveal output folder; jump to timestamps/evidence |
| Settings | Claude API credential configuration, model alias, language, local model/device options, sampling/chunk controls, retention policy |

The UI should not claim that the system is extracting every visible detail. It should distinguish completed, skipped, uncertain, and failed stages and let the user inspect key extracted evidence.

# 15. Testing and quality strategy

## 15.1 Test corpus

Use representative local samples:

- 10-minute mixed lecture for end-to-end development.
- Whiteboard-heavy architecture lecture.
- Live-coding lecture with scrolling and terminal output.
- Low-resolution or blurry screen recording.
- Noisy audio with technical vocabulary.
- Two-hour, approximately 1 GB lecture for resource validation.

## 15.2 Test levels

- **Unit tests:** timestamp conversion, SRT formatting, chunk overlap reconciliation, pHash/SSIM selection, path validation, schema validation.
- **Integration tests:** FFmpeg extraction, faster-whisper output, OCR indexing, SQLite checkpoint/restart, Claude request/response parsing, Excalidraw validation, PDF rendering.
- **End-to-end tests:** select one video, process, interrupt, resume, and export the study package.
- **Quality review:** manually compare transcript, note completeness, selected frames, code snippets, diagram accuracy, and timestamps against the source lecture.

## 15.3 MVP acceptance criteria

1. A 10-minute English screen recording can be selected locally and processed end to end.
2. The source video is not sent to Claude; only selected structured evidence is transmitted.
3. A readable timestamped transcript and valid SRT file are produced.
4. Meaningful whiteboard/diagram and live-coding visual states are retained while redundant frames are reduced.
5. Transcript and visual evidence are aligned into bounded segments with absolute timestamps.
6. Claude produces topic-based technical notes and only high-value code snippets with explanations.
7. Both original-style and improved Excalidraw diagrams are produced when the source contains sufficient diagram evidence.
8. Markdown, PDF, SRT, JSON, and Excalidraw outputs pass basic validation.
9. Interrupting a job and restarting the application does not repeat already validated stages unnecessarily.
10. A two-hour / approximately 1 GB test validates memory use, storage use, resource fallback, and processing reliability on the target machine. Numerical performance targets are set only after measurement.

# 16. Implementation sequence

| Phase | Scope | Exit outcome |
|---|---|---|
| 0 - Technical spike | One 10-minute video through FFmpeg, Whisper, frame selection, OCR, Claude segment analysis, Markdown and one Excalidraw diagram | Prove data contracts and quality; record hardware/API baselines |
| 1 - Local extraction | Video staging/preflight, audio extraction, transcript/SRT, visual scan, frame deduplication, OCR, timeline alignment | Reusable local evidence package without Claude |
| 2 - AI notes | Claude segment analysis, structured findings, lecture synthesis, provenance-aware topic notes | Good-quality notes from the evidence package |
| 3 - Diagrams and exports | Original-style and improved diagrams, Excalidraw validation, PNG/SVG preview, PDF export | Complete study package |
| 4 - Reliability and polish | SQLite checkpoints, restart/resume, cancellation, retry, secure key storage, API usage view, resource tuning | Reliable two-hour lecture workflow |
| Later | Dedicated diagram evolution view, manual frame review/editing, transcript correction UI, course-folder batch processing, desktop packaging | Expanded product after MVP validation |

# 17. Key architecture decisions and trade-offs

| Decision | Chosen approach | Alternative considered | Rationale / trade-off |
|---|---|---|---|
| Processing location | Local-first | Upload full video to cloud | Preserves privacy, avoids large video upload, uses local compute |
| UI delivery | Local browser app | Desktop shell from day one | Faster MVP; native file access/startup can be added later |
| Backend | FastAPI modular monolith | Microservices | One-machine, single-user workload does not justify distributed services |
| Background work | Dedicated local worker + SQLite checkpoints | Celery/Redis queue | Avoids operating a separate broker for one active job |
| Transcription | faster-whisper locally | Cloud transcription | Keeps audio local; requires local compute/model setup |
| Visual sampling | Low-res scan + change detection + selected frames | Every frame / fixed interval screenshots only | Limits storage/API use while preserving meaningful visual states |
| AI analysis | Segment analysis then lecture synthesis | One huge Claude request | Controls context and allows partial progress/recovery |
| Storage | SQLite metadata + filesystem artifacts | Store all binaries in DB | More suitable for large media artifacts and local access |
| Output diagrams | Excalidraw JSON plus preview render | Static image only | User can edit diagrams after generation |

# 18. Open decisions to resolve during implementation

1. **Target machine:** Windows version, CPU, RAM, available disk, and NVIDIA/AMD/Intel GPU details. This determines Whisper model/compute defaults.
2. **Packaging:** browser-based localhost app for MVP is proposed; decide whether to add a native desktop shell after testing the file upload and startup experience.
3. **Whisper model:** benchmark `distil-large-v3`, `large-v3`, and smaller models on actual English technical lectures; select the best quality/speed fit.
4. **Visual thresholds:** benchmark sampling rate, pHash/SSIM threshold, OCR-delta score, minimum frame spacing, and frame resolution.
5. **Claude model and cost budget:** select a model alias after note quality, vision performance, context limits, and API cost tests.
6. **Evidence retention:** decide whether source copy, full audio, and selected frames are retained after successful export by default.
7. **Diagram count:** decide whether one pair of diagrams per lecture or one pair per major diagram topic is the preferred first UX.
8. **Progressive diagrams:** decide later whether users need a dedicated sequence/timeline showing every major diagram evolution step.
9. **Transcript correction:** decide whether manual transcript editing is required in the MVP or can be a post-MVP enhancement.

# Appendix A. Suggested segment payload

```json
{
  "segment_id": "segment_001",
  "start_seconds": 0,
  "end_seconds": 600,
  "language": "en",
  "transcript": [
    {
      "evidence_id": "T-000123",
      "start_seconds": 125.2,
      "end_seconds": 132.8,
      "text": "We add Redis between the application and database..."
    }
  ],
  "visuals": [
    {
      "evidence_id": "F-000042",
      "timestamp_seconds": 135.0,
      "frame_path": "frames/selected/frame_00135.jpg",
      "ocr_text": "Application -> Redis -> Database",
      "visual_type": "architecture_diagram"
    }
  ],
  "context_from_previous_segment": "The lecture introduced database load and caching."
}
```

# Appendix B. Suggested Claude segment result contract

```json
{
  "segment_id": "segment_001",
  "topics": [
    {
      "topic_id": "topic_redis_cache",
      "title": "Redis cache placement",
      "summary": "The instructor places Redis between the application and the database.",
      "explanation_points": [
        "The application checks the cache before reading from the database."
      ],
      "source_timestamps": ["00:02:05", "00:02:15"],
      "evidence_ids": ["T-000123", "F-000042"],
      "uncertainties": []
    }
  ],
  "important_code": [],
  "diagram_events": [],
  "supplemental_context": [],
  "warnings": []
}
```

The JSON contracts are illustrative and should be formalized as Pydantic models. Validate every model response before it is persisted or used for synthesis.

# Appendix C. Technical references

These are implementation starting points, not hard dependencies on a specific future release:

- FFmpeg / FFprobe: https://ffmpeg.org/documentation.html
- faster-whisper: https://github.com/SYSTRAN/faster-whisper
- OpenCV: https://docs.opencv.org/
- FastAPI: https://fastapi.tiangolo.com/
- SQLite: https://www.sqlite.org/docs.html
- Excalidraw: https://docs.excalidraw.com/
- Anthropic API documentation: https://docs.anthropic.com/

---

**End of document - Lecture2Notes AI System Design v1.0**
