# Lecture2Notes AI — Product Requirements Document
## Revised Scope: Phase 10 to Final Phase

**Status:** Proposed  
**Prerequisite:** Phases 1–9.1 completed  
**Current default architecture:** Phase 9.1 → one OpenAI multimodal lecture-analysis request → deterministic context optimization → text-only Claude handoff → manual Excalidraw workflow.

> **Implemented optimization:** The detailed chunk-analysis/synthesis proposal
> below is historical and is not the active default. Simplified Phase 10 reads
> Phase 9.1 directly, sends the complete transcript/OCR and actual selected
> images in one OpenAI request, classifies topics as explained/mentioned/
> supplementary, converts useful visuals to structured text, then deterministically
> deduplicates and renders `lecture_context.md`, `claude_prompt.md`, and internal
> `handoff_status.json`. The Claude handoff is text-only; selected source images
> remain in Phase 9.1 storage. There is no second LLM compression call, chunk
> analysis requirement, Phase 11 synthesis dependency, Claude API, or frontend
> change in this default path.

## 1. Purpose

This document records the revised requirements from Phase 10 onward. The current default uses one OpenAI request to understand complete timestamped transcript/OCR evidence and actual selected frame images, then creates a compact, evidence-classified text handoff for manual use with Claude and the Excalidraw connector.

Claude remains outside the application backend. No Claude/Anthropic API integration is required.

## 2. Product goals

- Produce very detailed and technically accurate lecture understanding.
- Relate spoken explanations to the visuals shown at corresponding timestamps.
- Preserve traceability to transcript timestamps, chunk IDs and frame IDs.
- Generate exactly two primary Claude handoff files: `lecture_context.md` and `claude_prompt.md`.
- Distinguish explained, mentioned and minimal AI-generated supplementary topics.
- Convert useful visual evidence into concise text and consolidate redundant descriptions.
- Keep Claude handoff text-only; do not copy source images into its output directory.
- Keep the OpenAI model, image detail and request budget configurable.
- Preserve the local-first workflow; send only selected evidence to OpenAI.

## 3. Non-goals

- No Claude API integration or automated Claude UI/connector operation.
- No upload of the original video to OpenAI.
- No re-running Phases 1–9.1 (metadata, audio, transcription, frame extraction, deduplication or OCR).
- No base64 images embedded in persistent JSON or handoff Markdown.
- No silent truncation of important technical material.
- No presentation of AI-generated assumptions as confirmed instructor statements.

## 4. Existing baseline and inputs

Phases 1–9.1 are considered completed and must remain operational. Inspect the actual code and artifact schemas before implementation; do not assume example field names or paths.

The active Phase 10 consumes Phase 9.1 artifacts:
- Timestamped transcript segments.
- Consolidated OCR text.
- Frame IDs and timestamps.
- Image manifest and locally stored selected JPEG frames.
- Chunk IDs, video ID and chunk time ranges.

Original Phase 9 artifacts and Phase 9.1 outputs must not be overwritten or modified.

## 5. Active user workflow

1. Process a local lecture through Phase 9.1.
2. Call Phase 10 preflight to validate the evidence and one-request input budget; preflight makes no OpenAI request.
3. Generate or regenerate the handoff with one complete OpenAI multimodal request.
4. Review `lecture_context.md`, `claude_prompt.md` and the persisted status metrics.
5. Manually provide the two Markdown files to Claude and enable the Excalidraw connector if available.
6. Review the technical notes and editable diagrams; optionally organize final user-managed artifacts.

## 6. Historical multi-stage proposal

The requirements below document the original multi-stage plan. They are retained
for project history but are not the current default implementation. The active
optimized Phase 10 behavior is summarized at the top of this document and in the
implementation record.

### Historical functional requirements

### Phase 10 — OpenAI Multimodal Chunk Analysis

**Objective:** Analyze each Phase 9.1 chunk with an OpenAI model that supports the required text and image inputs.

**Inputs and evidence handling**
- Load transcript segments, consolidated OCR, chunk metadata and frame references.
- Resolve actual JPEG files through the image manifest. A path or frame ID alone is not image content.
- Send actual image content as vision inputs, associated with frame IDs and timestamps.
- Send transcript and relevant OCR as text evidence.
- Group visual evidence with the corresponding transcript time range.
- Do not convert images into transcript-style text chunks.
- Do not send the original video.
- Process images in configurable, manageable batches.
- Support configurable image detail/quality where supported by the selected model.
- Preserve readability of architecture diagrams, code, terminal output, slides and whiteboards.
- OCR is supporting evidence, not a replacement for image understanding.
- Deterministic frame prioritization may be used, but potentially important evidence must not be silently discarded.
- Define deterministic handling of frames near chunk boundaries and overlapping windows.
- Record which frame IDs were included in each request.

**Analysis depth**
Generate very detailed analysis, including where supported by evidence:
- Topics and subtopics.
- Definitions and concept explanations.
- Technical internals and step-by-step mechanisms.
- Architecture, component responsibilities and data flows.
- Instructor explanations and nuances.
- Examples, code, commands and configurations.
- Use cases and practical applications.
- Trade-offs, limitations, best practices and common mistakes.
- Relationships and dependencies between concepts.
- Visual explanations of diagrams, charts, code, slides and whiteboards.
- Timestamps and source frame references.
- Uncertainties, unclear evidence and contradictions.
- Interview questions and revision points, labelled as supplementary study aids.

Do not invent missing lecture details. Supplementary explanations may be added when useful but must be distinguished from lecture-derived content.

**Structured results**
Persist validated, versioned chunk analysis. A proposed logical schema includes:
- `video_id`, `chunk_id`, `time_range`
- `topics`, `concepts`
- `technical_explanations`
- `examples_and_code`
- `visual_analysis`
- `relationships`
- `tradeoffs_and_best_practices`
- `timestamps_and_sources`
- `uncertainties`
- `revision_questions`

Refine field names to match project conventions. Preserve transcript timestamps and frame IDs for traceability.

**Reliability and cost control**
- Configure API key securely and model identifier through environment/configuration.
- Do not hardcode a model name throughout the codebase.
- Record model identifier, request configuration and usage/cost metadata when returned by the API.
- Implement bounded retries for transient errors/rate limits; do not retry permanent errors indefinitely.
- Save each successful chunk immediately.
- Resume without repeating completed chunks; retry only eligible failures.
- Provide a preflight count of chunks, images and expected requests where feasible.
- Make image batch size and detail configurable.
- Do not promise exact cost in advance; usage depends on model, image dimensions/detail and request content.
- Never log API keys.

### Phase 11 — Lecture-Level Synthesis

**Objective:** Combine chunk analyses into one coherent understanding of the entire lecture.

Requirements:
- Load validated chunk results in chronological order.
- Identify missing/failed chunks before synthesis.
- Consolidate duplicate concepts caused by overlapping chunks without losing unique details.
- Preserve instructor explanations, examples and technical nuance.
- Build a topic hierarchy and concept relationships.
- Normalize terminology without changing meaning.
- Consolidate visual analysis and identify diagrams for recreation.
- Distinguish instructor diagrams from AI-recommended improved diagrams.
- Preserve timestamps and frame references.
- Identify uncertainties and evidence gaps; do not fabricate missing content.
- Save a versioned synthesis artifact so synthesis can be regenerated without rerunning Phase 10.

Synthesis should include lecture overview, topic outline, detailed explanations, internals, examples/code, architecture/data flows, relationships, original visual inventory, recommended improved diagrams, trade-offs, limitations, best practices, revision material, source index and uncertainty notes.

### Phase 12 — Two-File Claude Handoff

**Objective:** Generate a compact, useful handoff for manual use with free Claude.

The only two primary handoff files are:
1. `lecture_context.md`
2. `claude_prompt.md`

Internal JSON, manifests, logs and intermediate analysis may remain in application storage but must not be required uploads for the Claude workflow.

**`lecture_context.md`**
Include:
- Lecture metadata and overview when available.
- Topic hierarchy.
- Very detailed technical explanations and internals.
- Examples, code and commands.
- Instructor diagram descriptions with timestamps/frame IDs.
- Recommended improved diagrams, clearly labelled.
- Component relationships and architecture/data flows.
- Use cases, trade-offs, limitations and best practices.
- Takeaways and revision/interview questions.
- Source traceability and uncertainty notes.

Remove repeated explanations, filler and duplicated chunk content. Do not remove essential technical detail merely to meet a size target.

**`claude_prompt.md`**
Generate lecture-specific instructions telling Claude to:
- Treat `lecture_context.md` as the primary lecture source.
- Produce very detailed technical study notes, not a shallow summary.
- Recreate instructor diagrams faithfully.
- Create improved/cleaner diagrams where useful and label them as improvements.
- Use the Excalidraw connector for editable diagrams.
- Place diagrams near the concepts they explain.
- Preserve labels, relationships, sequence and data flow.
- Include timestamps/source references where useful.
- Avoid inventing lecture content.
- Distinguish supplementary explanations from instructor material.
- Avoid unnecessary duplication and decorative diagrams.

**Handoff size management**
- Provide a configurable target size/budget for the combined package.
- Show character counts and approximate token estimates for each file and combined.
- Clearly label token counts as estimates, not exact Claude token counts.
- Remove duplication and low-value wording before reducing detail.
- Never silently truncate important content.
- If over target, report the excess and offer safe optimization.
- Keep the default handoff to two files.

### Phase 13 — Manual Claude + Excalidraw Workflow

- Provide instructions for manually supplying `lecture_context.md` and `claude_prompt.md` to Claude.
- Explain that the user must enable the Excalidraw connector if available in their Claude environment.
- Do not automate browser actions or connector activation.
- Do not require Claude credentials in the application.
- Do not guarantee connector availability; it depends on the user's Claude account/environment.
- Provide a review checklist for completeness, technical accuracy, diagram fidelity and editability.

### Phase 14 — Final Artifact Management and Export

- Provide predictable per-video storage for final artifacts the user chooses to bring into the application.
- Support organizing Markdown notes and Excalidraw JSON files where supplied.
- Preserve editable Excalidraw JSON; do not retain only flattened images.
- Keep original and improved diagrams distinguishable where practical.
- Do not modify source evidence or intermediate analysis.
- Support PDF export of application-managed Markdown notes if compatible with the existing architecture.
- Report missing or unsupported artifacts clearly.

## 7. Conceptual artifact layout

Adapt paths to existing project conventions:

```text
uploads/<video-id>/
  ai_input/                    # Existing Phase 9.1 artifacts
  openai_analysis/
    chunk_analyses/
    analysis_manifest.json
    processing_status.json
  lecture_synthesis/
    lecture_synthesis.json
  claude_handoff/
    lecture_context.md
    claude_prompt.md
  final_output/
    notes.md                   # Optional user-provided final notes
    diagrams/                  # Optional editable Excalidraw files
```

Only the two files in `claude_handoff/` are required for manual Claude handoff.

## 8. Architecture requirements

- Retain React + TypeScript frontend and Python + FastAPI backend unless inspection shows a compelling reason to change.
- Use modular services for OpenAI requests, image loading, chunk analysis, synthesis, handoff generation and artifact management.
- Keep OpenAI integration behind a provider/service abstraction.
- Keep model, image detail, batch size and handoff budget configurable.
- Keep API keys in environment configuration; never commit or expose secrets.
- Reuse existing SQLite job metadata and filesystem artifact conventions where applicable.
- Support job progress, status, retries and resumability.
- Send only selected evidence to OpenAI; never send the original video.
- Keep Claude completely outside the backend.

## 9. User experience requirements

The user should be able to:
- Start analysis for a processed video.
- View progress by chunk and see transcript/image counts.
- See pending, processing, completed and failed chunks.
- Retry failed chunks and resume interrupted jobs.
- Review usage/cost metadata when available.
- Start synthesis after required chunk analyses are ready.
- Generate and preview the two-file handoff.
- Review package size and approximate token count.
- Locate the handoff files easily.

Avoid unrelated dashboard features.

## 10. Security, privacy and reliability

- Validate video IDs and artifact paths.
- Resolve image paths only within the relevant video directory; prevent path traversal.
- Never expose API keys in logs, responses or generated files.
- Avoid logging full payloads by default.
- Treat missing image/OCR as warnings when remaining evidence is usable.
- Report incomplete evidence.
- Keep original artifacts immutable.
- Version schemas and prompts.
- Record enough metadata to audit or reproduce a processing run.

## 11. Acceptance criteria

- Phase 10 sends actual selected image content plus timestamped transcript/OCR to a vision-capable OpenAI model.
- Image batches are configurable; images are not converted into transcript text chunks.
- Frame IDs and timestamps remain traceable.
- Chunk analysis is structured, validated, resumable and retryable.
- Phase 11 creates coherent synthesis without losing unique details.
- Phase 12 creates exactly two primary handoff files.
- Context is very detailed and includes original and improved diagram descriptions.
- Claude prompt is lecture-specific and instructs Excalidraw usage.
- Handoff size and approximate token count are reported.
- Important content is never silently truncated.
- Phase 13 remains manual; no Claude API integration.
- Phase 14 organizes supported final artifacts without modifying source evidence.
- Phases 1–9.1 continue working and their artifacts remain unchanged.
- No original video is uploaded to OpenAI.

## 12. Decisions to verify during implementation

Verify current OpenAI API capabilities before implementation and decide:
- Exact vision-capable model identifier.
- Structured output schema and version.
- Default image batch size and image detail.
- Default Claude handoff-size target.
- Deterministic image prioritization strategy.
- API route names and frontend progress presentation.

Do not hardcode assumptions about model availability, pricing or context limits.

## 13. Definition of success

A user can process a technical lecture locally, send optimized transcript/OCR evidence and selected actual frame images to OpenAI, obtain comprehensive traceable lecture understanding, and generate a compact two-file package for manual use with Claude and its Excalidraw connector.
