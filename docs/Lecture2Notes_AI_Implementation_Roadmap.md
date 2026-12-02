# Lecture2Notes AI — Implementation Roadmap

**Current progress:** Phases 1–9 and 9.1 completed. Phase 10 is next.

This is a granular implementation roadmap derived from the PRD, not the same numbering as the PRD's five broad delivery phases.

## Project goal
Turn locally stored technical lecture videos into structured learning material using local audio/video processing and selective AI analysis. The original video stays local; only selected transcript, OCR, and visual evidence is sent to the configured AI provider when AI analysis is implemented.

## Completed phases

### Phase 1 — Backend Foundation ✅
- Modular FastAPI backend, settings/environment configuration.
- API routing and health endpoint.
- Logging, centralized exception handling, CORS, Pydantic schemas, tests.

### Phase 2 — Video Upload & Validation ✅
- Efficient upload of large files; validate supported formats, size and integrity.
- Safe unique filenames, local storage, path-traversal protection.
- Persist video ID and upload metadata.

### Phase 3 — Video Metadata Extraction (FFprobe) ✅
- Metadata from original video: duration, size, container, codecs, stream details, resolution, FPS and frame count where available.
- Persist and expose metadata; handle FFprobe errors.

### Phase 4 — Audio Extraction (FFmpeg) ✅
- Local audio extraction from original video to transcription-friendly audio (`<video-id>_extracted_audio.wav`).
- No original-video modification or compression.
- Store extraction metadata; handle missing audio and failures.

## Remaining phases

### Phase 5 — Audio Transcription (faster-whisper) ✅
- Integrate faster-whisper locally; detect GPU and use it where supported, with CPU fallback.
- Transcribe extracted audio (not the video); configure model/device appropriately.
- Preserve timestamped English transcript segments and confidence information if available.
- Generate valid SRT; persist outputs and metadata.
- Handle long audio, retries/cancellation where practical; add tests.
- **No visual scanning, OCR, AI API calls, notes or diagrams in this phase.**
- **Exit:** persisted transcript and valid SRT from a test video.

### Phase 6 — Video Visual Scanning ✅
- Use OpenCV or an appropriate local approach to scan at configurable intervals/resolution.
- Detect candidate screen changes; record timestamps and frame paths/references.
- Avoid processing/retaining every frame; handle long videos efficiently.
- Add tests and manual validation.
- **Exit:** timestamped candidate frames/screen changes.

### Phase 7 — Frame Deduplication & Important-Frame Selection ✅
- Implement configurable perceptual hashing/image similarity or another suitable method.
- Filter near-duplicates and retain meaningful diagram, whiteboard, slide, code-editor, terminal and browser states.
- Preserve timestamps and provenance; keep thresholds configurable.
- Add tests.
- **Exit:** useful, reduced frame set with timestamps.

### Phase 8 — OCR Processing ✅
- Integrate PaddleOCR or Tesseract as a modular local service.
- OCR selected frames only; associate text with frame/timestamp.
- Save useful crops with full-frame references.
- Flag unreadable or partial text rather than fabricate it; add tests.
- **Exit:** selected frames have traceable OCR results.

### Phase 9 — Evidence Alignment & Chunking ✅
- Align transcript, selected frames and OCR by timestamp.
- Divide lecture into overlapping ~5–10-minute windows; preserve original time offsets and context across boundaries.
- Define stable segment IDs and structured contracts containing transcript, visuals, OCR, timestamps and uncertainty.
- Persist segment data; test alignment and boundaries.
- **Exit:** timestamp-aligned segments ready for AI analysis.

### Phase 9.1 — AI Evidence Optimization ✅
- Deterministically transform Phase 9 evidence chunks into compact AI-ready chunk JSON.
- Preserve timestamped transcript wording and selected-frame/OCR associations.
- Remove duplicate transcript representations and detailed OCR regions/bounding boxes from the AI-ready package.
- Generate a safe image manifest that references local Phase 6/7 frames without base64 or absolute paths.
- Generate a readable Markdown preview and validate missing, unsafe or unreadable evidence.
- This phase does not use an LLM or external AI API and does not modify Phase 9 artifacts.
- **Exit:** validated AI-ready chunk JSON, Markdown preview and image manifest prepared for Phase 10.

### Phase 10 — Claude API Integration
- Modular Claude API service/provider; configurable model/settings.
- Keep API keys server-side, out of frontend, logs and artifacts.
- Bounded retries/backoff; handle rate limits and errors.
- Track usage/cost where available.
- Send only selected transcript, OCR, context and images—not the original video.
- Add mock-provider and integration tests.
- **Exit:** backend safely submits structured evidence and receives responses.

### Phase 11 — Segment-Level AI Analysis
Analyze each segment for topics, concepts, definitions, mechanisms, workflows, architecture, examples/use cases, selective code and explanations, visual evidence, diagram events, trade-offs, limitations, best practices, uncertainties and cross-segment context.
- Use structured schemas; preserve source timestamps and references.
- Distinguish lecture-derived content from supplemental explanations.
- Persist results and retry failed segments.
- **Exit:** structured segment analyses ready for synthesis.

### Phase 12 — Whole-Lecture Note Synthesis
Generate comprehensive topic-based notes including:
- Lecture metadata and high-level summary.
- Topic table of contents with timestamps.
- Concepts, why/how/when, internals, workflows, architecture and failure paths.
- Examples/use cases; important code snippets and explanations (not a full code dump).
- Comparisons, alternatives, limitations and trade-offs.
- Best practices, common mistakes, interview questions/answers and revision checklist.
- Merge repeated explanations, avoid contradictions/unsupported claims, label supplemental material and persist Markdown.
- **Exit:** complete topic-based notes in Markdown.

### Phase 13 — Diagram Generation
- Create two variants where evidence permits: instructor-style recreation and improved technical diagram.
- Generate editable Excalidraw JSON; preserve supported labels, components, relationships and flows.
- Do not silently invent details; flag inferred/uncertain content.
- Link diagrams to timestamps and source frames; validate JSON and test opening in Excalidraw.
- **Exit:** valid editable diagram files.

### Phase 14 — Export Generation
- Generate Markdown, local PDF, SRT and Excalidraw exports.
- Validate formats and output organization/naming.
- Handle export failures independently where practical; expose output artifacts.
- **Exit:** validated complete output package.

### Phase 15 — Processing Dashboard & Reliability
- Stage-level progress/status, elapsed time, errors and artifact access.
- Retry failed stages; checkpoint state in SQLite; resume after restart.
- Safe cancellation where practical; preserve completed stages.
- Track artifacts, API usage/cost where available.
- Improve secure key configuration/storage and performance/memory/storage.
- Test interruption/recovery and large-video workflows.
- **Exit:** monitored, retryable and resumable MVP pipeline.

## Phase tracker

| Phase | Description | Status |
|---|---|---|
| 1 | Backend Foundation | Completed |
| 2 | Video Upload & Validation | Completed |
| 3 | Metadata Extraction (FFprobe) | Completed |
| 4 | Audio Extraction (FFmpeg) | Completed |
| 5 | Audio Transcription | Completed |
| 6 | Video Visual Scanning | Completed |
| 7 | Frame Deduplication & Selection | Completed |
| 8 | OCR Processing | Completed |
| 9 | Evidence Alignment & Chunking | Completed |
| 9.1 | AI Evidence Optimization | Completed |
| 10 | Claude API Integration | **Next** |
| 11 | Segment-Level AI Analysis | Pending |
| 12 | Whole-Lecture Note Synthesis | Pending |
| 13 | Diagram Generation | Pending |
| 14 | Export Generation | Pending |
| 15 | Processing Dashboard & Reliability | Pending |

## Recommended workflow for every phase
1. Refer to the PRD and System Design documents inside `/docs`.
2. Implement only the current phase.
3. Avoid unnecessary refactoring of completed phases.
4. Keep frontend and backend separated.
5. Add automated tests.
6. Run tests and manually verify.
7. Review edge cases and implementation.
8. Commit changes before moving to the next phase.

## Mapping to the PRD's broad delivery phases
- **PRD Phase 0 — Technical spike:** validate approach with a short sample incrementally during implementation/testing.
- **PRD Phase 1 — Reliable local extraction:** granular Phases 1–9.
- **PRD Phase 2 — AI analysis and learning notes:** granular Phases 10–12.
- **PRD Phase 3 — Diagrams and export:** granular Phases 13–14.
- **PRD Phase 4 — Reliability and polish:** granular Phase 15.

Later enhancements (diagram evolution timeline, advanced manual frame selection, batch processing, transcript editing and desktop packaging) are intentionally excluded from these MVP phases.
