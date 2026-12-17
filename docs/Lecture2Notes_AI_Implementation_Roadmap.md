# Lecture2Notes AI — Implementation Roadmap

**Current progress:** Phases 1–9.1 completed; optimized simplified Phase 10 is implemented. Historical chunk analysis, Phase 11 synthesis, and the original Phase 12 renderer remain in the repository but are bypassed by the default workflow.

This is a granular implementation roadmap derived from the PRD, not the same numbering as the PRD's five broad delivery phases.

## Project goal
Turn locally stored technical lecture videos into structured learning material using local audio/video processing and selective AI analysis. The original video stays local; only selected transcript, OCR, and visual evidence is sent to the configured AI provider when AI analysis is implemented.

**Status:** Optimized simplified backend handoff implemented; manual follow-on workflow remains.
**Prerequisite:** Phases 1–9.1 completed  
**Default workflow:** Phase 9.1 evidence → one complete OpenAI multimodal analysis with actual selected images → classified, deduplicated textual context → text-only Claude handoff → manual Excalidraw workflow.

## Roadmap principles

- Implement one phase at a time and validate before proceeding.
- Do not redo or modify completed Phases 1–9.1.
- Inspect the actual code and Phase 9.1 artifact schema before implementation.
- Use OpenAI for lecture understanding; do not integrate Claude APIs.
- Send actual selected frame images as image inputs, not just paths or OCR.
- Associate transcript and images by timestamps.
- Keep Phase 9.1 source artifacts unchanged. The optimized default produces two primary Claude handoff files and internal status metadata; source images remain in Phase 9.1 storage.
- Preserve technical depth; optimize duplication before reducing detail.
- Keep model, image detail and the full-lecture request budget configurable.
- For the simplified default workflow, block over-budget lectures rather than splitting or truncating evidence.
- Verify current model capabilities and pricing before selecting a model.

---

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

## Detailed phase history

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

## Simplified Phase 10 — Optimized Direct Lecture Analysis and Text-Only Claude Handoff ✅

**Status:** Implemented and used by the default `claude-handoff` API. This is an optimization of existing Phase 10, not a new phase or pipeline.

**Goal:** Read Phase 9.1 directly, make exactly one chronological OpenAI Responses API request with the complete transcript/OCR and actual selected frames, then produce compact, evidence-classified text for Claude. No chunk-analysis artifacts, second LLM call, lecture synthesis or Claude API is required.

```text
Phase 9.1 ai_input_chunks.json + image_manifest.json + selected frame files
    → one OpenAI multimodal request with actual image bytes
    → explained / mentioned / supplementary classification
    → structured visual-to-text descriptions + deterministic deduplication
    → claude_handoff/lecture_context.md
      claude_handoff/claude_prompt.md
      claude_handoff/handoff_status.json
    → manual Claude Web + Excalidraw
```

### Input, request and size
- Reuse the Phase 10.1 validator, safe image resolver, chronological multimodal request builder, configured Responses API client and existing model/image-detail settings.
- Validate the Phase 9.1 preview, chunk JSON, image manifest and actual selected files. Preflight reports transcript/OCR character counts, source/resolved image counts, estimated OpenAI input size and the configured budget without calling OpenAI.
- Deduplicate overlap transcript segments and frames while preserving chunk IDs/timestamps. The single request contains complete timestamped transcript/OCR and actual selected image bytes; it never sends the original video or local paths.
- `OPENAI_LECTURE_INPUT_TOKEN_BUDGET` defaults to `128000`. The estimate covers prompt/schema text and image-detail cost with a safety margin; it is not the provider tokenizer or exact model context limit. Over-budget requests fail before OpenAI without truncating, dropping images or splitting the lecture.

### Classification and visual understanding
- Classify every topic and concept as `explained`, `mentioned` or `supplementary`. Transcript and instructor teaching take priority over OCR/slide headings; uncertain evidence is not promoted to an explanation.
- Preserve technical detail and examples for explained topics. Keep mentioned topics brief. Label supplementary clarification as AI-generated and keep it minimal.
- OpenAI describes meaningful slides, diagrams, code, tables and UI as structured text: visible content, layout, relationships/flow, instructional value, uncertainty, source frames and timestamps.
- Consolidate repeated visuals using model duplicate references and deterministic exact-content deduplication. Retain unique labels/details and authoritative Phase 9.1 timestamps. Do not copy raw OCR inventories into the final context.
- Render chronology, explained concepts, mentioned topics, visual descriptions, demonstrated examples, supported relationships, minimal supplementary notes, uncertainties and a source index. Repeated content is removed deterministically after response validation.

### Output, metrics and regeneration
- Generate exactly `lecture_context.md`, `claude_prompt.md` and internal `handoff_status.json`. Do not create a default `images/` directory or copy source frames; the textual descriptions and frame/timestamp references are the Claude visual handoff.
- Aim for 2,000–3,500 context words when evidence supports it. This is measured, not enforced: short lectures may be shorter and important content is never truncated or padded.
- Status retains actual OpenAI usage and reports context word/character counts, an approximate Claude text-token estimate (`ceil(characters / 4)`), source/analyzed/retained image-description counts, duplicate consolidations, evidence classification counts and optimization flags. Claude estimates remain separate from actual OpenAI token usage.
- Stage and validate both Markdown files and status before replacing the output. Failed generation preserves the previous valid handoff. Existing Phase 12 output is archived under `claude_handoff_legacy_phase12_<id>/` when replaced.
- Regenerate directly from current Phase 9.1 evidence; do not rerun Phases 1–9.1. Frontend remains unchanged and normal automated tests mock OpenAI.

### API and manual test
The existing `/api/v1/jobs/{video_id}/claude-handoff` endpoints are unchanged:
preflight, generate, status, context, prompt and regenerate. Run preflight
first; then generate (or regenerate an existing handoff), inspect status/context/
prompt, and manually upload the two Markdown files to Claude. Preflight makes no
provider request.

### Simplified Phase 10 acceptance checklist
- [x] Complete Phase 9.1 lecture evidence is the direct source.
- [x] Exactly one chronological OpenAI multimodal request includes the actual selected images.
- [x] No chunk-analysis, second compression call or separate synthesis stage is required.
- [x] Exactly two primary Markdown files and internal status are generated; no images are attached to the Claude handoff.
- [x] Topics/concepts are evidence-classified and meaningful visual information is converted to text.
- [x] Duplicate explanations/visuals are consolidated while unique details remain traceable.
- [x] Timestamps, frame IDs and chunk references are preserved without internal paths or repeated raw OCR.
- [x] Context size and separate OpenAI/Claude token metrics are recorded without silent truncation.
- [x] Request-size preflight blocks oversized input without splitting or truncating.
- [x] Regeneration uses Phase 9.1 only and failure preserves the previous valid handoff.
- [x] Mocked service/API tests cover success, failure, image handling, and persistence.

## Historical Phase 10 — OpenAI Multimodal Chunk Analysis (bypassed by the simplified default)

**Historical goal:** Analyze optimized Phase 9.1 chunks independently using timestamped transcript, OCR and actual frame images. The validator, safe resolver, multimodal request builder and configured OpenAI client remain reused by simplified Phase 10; the chunk-analysis pipeline and its artifacts are not part of the default handoff.

### 10.1 Inspect input contract ✅
- Inspect Phase 9.1 JSON, image manifest and actual image storage.
- Document exact schema and safe path-resolution behavior.
- Define versioned chunk-analysis schema.
- Define timestamp matching, chunk boundaries and overlap behavior.

**Deliverables:** Input contract, schema and test fixtures.

### 10.2 OpenAI service foundation ✅
- Add modular OpenAI client/service.
- Load API key securely from environment configuration.
- Make model identifier configurable.
- Add timeout, bounded retry and rate-limit handling.
- Never expose secrets in logs or responses.

**Deliverables:** OpenAI service, configuration and unit tests.

### 10.3 Safe image resolution ✅
- Resolve image references through the manifest.
- Restrict resolved paths to the relevant video artifact directory.
- Validate existence and supported image format.
- Report missing images as warnings.
- Do not embed base64 data in persistent Phase 9.1 JSON.


**Deliverables:** Image resolver and path/security tests.

### 10.4 Multimodal request builder ✅
- Prepare timestamped transcript and relevant consolidated OCR.
- Load actual JPEG content for selected frames.
- Associate each image with frame ID and timestamp in the request.
- Group frames with corresponding transcript time ranges.
- Support configurable image batch size and image detail.
- Preserve readability for diagrams, code and slide text.
- Record frame IDs included in each request.

**Deliverables:** Request builder and request fixtures.

### Historical 10.5 Chunk analysis — **Completed; bypassed by default**
- Analyze chunks independently with manageable image batches.
- Generate detailed explanations, examples, internals, visual analysis, relationships, trade-offs and best practices.
- Distinguish lecture evidence from supplementary model explanations.
- Preserve timestamp/frame references for important claims.
- Validate responses against the versioned schema.
- Handle malformed or incomplete responses.

**Deliverables:** Chunk analysis service and validated analysis artifacts.

### Historical 10.6 Resumability and cost visibility — **Completed; bypassed by default**
- Persist each successful chunk immediately.
- Track pending, processing, completed and failed states.
- Resume without repeating successful chunks.
- Retry only eligible failures.
- Record model and usage/cost metadata when available.
- Provide preflight counts of chunks, images and requests.
- Avoid claiming exact costs when image usage is uncertain.

**Deliverables:** Processing manifest, retry/resume support and usage summary.

### Historical 10.7 Backend API integration ✅ (not used by the default handoff)
- Expose preflight, start, status, chunk status, retry, resume, usage and chunk retrieval endpoints.
- Reuse the existing resumable `OpenAIChunkAnalysisService`.
- Keep large image payloads and secrets out of API responses.
- Frontend implementation is deferred.

**Deliverables:** Backend API routes and mocked integration tests.

### Historical chunk-pipeline acceptance checklist
- [x] Actual image content is sent to a vision-capable model.
- [x] Transcript, OCR and images are associated by timestamps.
- [x] Image batching and detail are configurable.
- [x] Missing images are reported without corrupting usable analysis.
- [x] Chunk results validate against a versioned schema.
- [x] Successful chunks are persisted and reused.
- [x] Retry/resume works.
- [x] Original video is never uploaded.
- [x] Phases 1–9.1 artifacts remain unchanged.

---

## Historical Phase 11 — Lecture-Level Synthesis ✅ (deprecated/bypassed by default)

**Historical goal:** Combine chunk analyses into one coherent and comprehensive lecture understanding. The simplified default handoff no longer consumes this synthesis or requires these routes/artifacts. The implementation and previously generated artifacts are retained for history.

### 11.1 Gather and validate
- Load chunk analyses in chronological order.
- Identify missing/failed chunks.
- Verify video identity and schema versions.
- Report incomplete evidence before synthesis.

### 11.2 Consolidate concepts
- Merge repeated concepts caused by overlap without losing unique details.
- Preserve instructor explanations, examples and technical nuance.
- Normalize terminology without changing meaning.
- Build topic hierarchy and concept dependencies.
- Keep uncertainty and contradictions visible.

### 11.3 Consolidate visual knowledge
- Inventory instructor diagrams and visual explanations.
- Preserve frame IDs and timestamps.
- Identify diagrams to recreate faithfully.
- Recommend improved diagrams only where they add clarity.
- Label original and improved diagrams distinctly.

### 11.4 Generate lecture synthesis
Include:
- Lecture overview and ordered topic outline.
- Very detailed concept explanations and technical internals.
- Examples, code and commands.
- Architecture and data-flow explanations.
- Concept relationships.
- Original diagram inventory and recommended improved diagrams.
- Use cases, trade-offs, limitations and best practices.
- Interview/revision material as supplementary study aids.
- Timestamp/frame source index.
- Uncertainties and evidence gaps.

### 11.5 Validate and persist
- Validate synthesis structure and source references.
- Save a versioned synthesis artifact, manifest and status under `phase11_synthesis/`.
- Use atomic file replacement and retain the previous valid artifact if a new generation fails.
- Allow regeneration without rerunning Phase 10.

### 11.6 Backend API and execution
- `POST /api/v1/jobs/{video_id}/synthesis/preflight` validates evidence and estimates single-request versus hierarchical synthesis.
- `POST /api/v1/jobs/{video_id}/synthesis` starts background synthesis and returns `202 Accepted`.
- `GET /api/v1/jobs/{video_id}/synthesis/status` returns persisted status.
- `GET /api/v1/jobs/{video_id}/synthesis` retrieves the validated versioned artifact.
- `POST /api/v1/jobs/{video_id}/synthesis/regenerate` creates a new generation from existing Phase 10 analyses.
- Accept `{"allow_partial": true}` only when partial synthesis is explicitly requested; otherwise block incomplete input.
- Use a persisted per-video lock on the shared local filesystem. Background execution is in-process; this is not a distributed job queue.
- Configure the synthesis request budget with `OPENAI_SYNTHESIS_INPUT_TOKEN_BUDGET` (default `32000`); oversized input is handled hierarchically or rejected rather than silently truncated.

### Phase 11 acceptance checklist
- [x] All available valid chunk analyses are considered and ordered chronologically.
- [x] Missing, failed, invalid and incomplete evidence is detected; partial synthesis is opt-in and discloses gaps.
- [x] Overlap duplication is consolidated without losing unique technical details.
- [x] Topic progression, concept relationships and technical details are represented in structured output.
- [x] Original instructor diagrams and AI-recommended improvements are distinguished.
- [x] Source references are checked against Phase 9 chunk, transcript and frame evidence.
- [x] A validated, versioned synthesis, manifest and persisted status are generated.
- [x] Regeneration reuses Phase 10 analyses; a failed generation preserves the previous valid artifact.
- [x] Mocked service/API tests cover synthesis, persistence, errors, concurrency and restart recovery.

**Implementation note:** Background jobs use an in-process asyncio task plus a persisted local-filesystem lock. An interrupted job is reported as failed on status retrieval and must be started again; automatic resume and distributed queueing are not implemented.

---

## Historical Phase 12 — Two-File Claude Handoff ✅ (deprecated/bypassed by default)

**Historical goal:** Render the Phase 11 artifact into Markdown for manual use with Claude. The default `/claude-handoff` routes now perform direct Phase 10 analysis from Phase 9.1 and include selected images. Historical implementation details and artifacts are retained.

### 12.1 Handoff structure

Create exactly two primary files:

```text
claude_handoff/
├── lecture_context.md
└── claude_prompt.md
```

Intermediate JSON, manifests and logs remain internal and are not required Claude uploads.

### 12.2 Generate `lecture_context.md`
Include:
- Lecture overview and topic hierarchy.
- Very detailed explanations and internals.
- Examples, code and commands.
- Instructor diagram descriptions with timestamps/frame IDs.
- Improved diagram recommendations, clearly labelled.
- Component relationships and architecture/data flows.
- Use cases, trade-offs, limitations and best practices.
- Takeaways and revision/interview questions.
- Source traceability and uncertainty notes.

Remove repeated explanations, filler and duplicated chunk content. Do not remove essential technical detail merely to meet a size target.

### 12.3 Generate `claude_prompt.md`
Generate lecture-specific instructions telling Claude to:
- Treat `lecture_context.md` as the primary source.
- Produce comprehensive technical study notes, not a shallow summary.
- Recreate instructor diagrams faithfully.
- Create improved diagrams where useful and label them as improvements.
- Use the Excalidraw connector for editable diagrams.
- Place diagrams near the concepts they explain.
- Preserve labels, relationships, sequence and data flow.
- Include timestamps/source references where useful.
- Avoid inventing lecture content.
- Distinguish supplementary explanations from instructor material.
- Avoid duplication and unnecessary decorative diagrams.

### 12.4 Context-size management
- Show character counts, UTF-8 byte counts and approximate token counts per file and combined.
- Label token counts as estimates, not exact Claude token counts.
- Do not impose an arbitrary size limit or silently truncate content.
- Preserve technical detail; Phase 11 has already consolidated source material.
- Keep exactly two primary Claude handoff Markdown files.

### 12.5 Preview and regeneration
- Retrieve both generated Markdown files through backend endpoints.
- Regenerate both files from the existing Phase 11 artifact without rerunning Phases 9–11.
- Persist internal generation status and file-size metadata; do not make metadata a third primary handoff document.
- Stage both files before replacing either and restore prior files if pair replacement fails.

### 12.6 Backend API and artifacts

Generated files live under `uploads/<video-id>/claude_handoff/`:

```text
claude_handoff/
├── lecture_context.md
├── claude_prompt.md
└── handoff_status.json  # internal status/size metadata, not a Claude handoff file
```

All routes are under `/api/v1/jobs/{video_id}/claude-handoff`:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/preflight` | Check valid Phase 11 synthesis readiness. |
| `POST` | `/generate` | Generate the two Markdown files. |
| `GET` | `/status` | Retrieve status and per-file/combined size metadata. |
| `GET` | `/context` | Retrieve `lecture_context.md`. |
| `GET` | `/prompt` | Retrieve `claude_prompt.md`. |
| `POST` | `/regenerate` | Regenerate both files using the current Phase 11 synthesis. |

The renderer is deterministic; it makes no AI calls. Approximate tokens use `ceil(characters / 4)` and are labelled estimates. A missing or invalid Phase 11 artifact blocks generation with an error explaining that Phase 11 must be completed first.

### Phase 12 acceptance checklist
- [x] Exactly two primary handoff Markdown files are generated.
- [x] Context renders all structured Phase 11 knowledge fields, including technical detail, usage metadata and evidence gaps.
- [x] Original instructor diagrams and AI-recommended diagrams are clearly distinguished.
- [x] Prompt is lecture-specific and instructs faithful Excalidraw recreation/editable diagrams.
- [x] Source chunk IDs, timestamps, frame IDs and uncertainty notes are retained.
- [x] Per-file and combined character, byte and approximate token counts are available.
- [x] No configured size cap or silent truncation is used.
- [x] Regeneration reuses the Phase 11 artifact and preserves old files if replacement fails.
- [x] Mocked/deterministic tests cover generation, API retrieval, validation, size counts and failure rollback.

---

## Phase 13 — Manual Claude + Excalidraw Workflow

**Goal:** Make the manual handoff repeatable without Claude API integration.

### 13.1 Instructions
- Explain how to open Claude.
- Explain how to provide `lecture_context.md`.
- Explain how to paste/use `claude_prompt.md`.
- Remind the user to enable the Excalidraw connector if available in their Claude environment.
- Explain that connector access and usage limits depend on their Claude account/environment.

### 13.2 Review checklist
Help the user verify:
- Major lecture topics are covered.
- Technical explanations are detailed.
- Instructor diagrams are faithfully represented.
- Improved diagrams are differentiated.
- Code, examples and relationships are accurate.
- Unsupported details are not presented as lecture facts.
- Notes are readable and diagrams editable.

### Phase 13 acceptance checklist
- [ ] Manual workflow instructions are available.
- [ ] No Claude API key or backend integration is required.
- [ ] No browser or connector automation is attempted.
- [ ] User can complete handoff with the two files.

---

## Phase 14 — Final Artifact Management and Export

**Goal:** Organize final notes and editable diagrams the user chooses to bring into the application.

### 14.1 Final artifact organization
- Define a per-video destination for final artifacts.
- Support Markdown notes and Excalidraw JSON where supplied.
- Validate file types and safe paths.
- Preserve source evidence and analysis artifacts.
- Keep original and improved diagrams distinguishable where practical.

### 14.2 Export
- Support PDF export of application-managed Markdown notes if compatible with existing architecture.
- Preserve editable Excalidraw JSON as a first-class artifact.
- Do not make flattened images the only retained diagram format.
- Report missing or unsupported files clearly.

### Phase 14 acceptance checklist
- [ ] Final artifacts can be organized by video.
- [ ] Markdown notes and Excalidraw JSON remain accessible.
- [ ] Source evidence is unchanged.
- [ ] Supported PDF export works.
- [ ] Editable diagram source is preserved.

---

## Cross-phase quality gates

Apply throughout Phases 10–14:

1. **Traceability:** Important content can be traced to transcript timestamps, chunk IDs and/or frame IDs.
2. **Evidence separation:** Instructor material is distinguishable from model-added explanations and recommendations.
3. **No silent loss:** Missing chunks, images, OCR or failed requests are visible.
4. **Resumability:** Completed work is reused when a later step fails.
5. **Cost awareness:** Model, image detail, batch size and usage are visible/configurable.
6. **Local-first:** Original video and unrelated local files are never sent to OpenAI.
7. **Immutability:** Completed Phases 1–9.1 artifacts are not overwritten.
8. **Security:** API keys and filesystem paths are handled safely.
9. **Testing:** Success and failure paths are covered.
10. **Documentation:** Update implementation status and architecture documents after each phase.

## Recommended implementation order

1. Phase 10.1–10.4: Input contract, OpenAI foundation, image resolver and multimodal request builder.
2. Phase 10.5–10.7: Chunk analysis, persistence/resume, API and minimal UI.
3. Validate Phase 10 on one already processed lecture.
4. Phase 11: Lecture-level synthesis.
5. Phase 12: Two-file handoff and size reporting.
6. Phase 13: Manual Claude workflow instructions.
7. Phase 14: Final artifact organization and export.

Do not begin the next phase until the current phase's acceptance checklist has been reviewed and its outputs validated.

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
| 10 | Direct Phase 9.1 lecture analysis and Claude handoff | **Implemented (default)** |
| 10 legacy | Chunk-level analysis pipeline | Retained; bypassed by default |
| 11 | Lecture-Level Context Synthesis | Deprecated/bypassed by default; retained |
| 12 | Claude Context & Prompt Generation | Deprecated/bypassed by default; retained |
| 13 | Manual Claude + Excalidraw Notes Generation | Pending |
| 14 | Final Notes & Artifact Management | Pending |

## Recommended workflow for every phase
1. Refer to the PRD and implementation roadmap inside `/docs`; the System Design document is out of scope for this workflow.
2. Implement only the current phase.
3. Avoid unnecessary refactoring of completed phases.
4. Keep frontend and backend separated.
5. Add automated tests.
6. Run tests and manually verify.
7. Review edge cases and implementation.
8. Commit changes before moving to the next phase.