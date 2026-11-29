**PRODUCT REQUIREMENTS DOCUMENT**

**Lecture2Notes AI**

Turn screen-recorded technical lectures into structured, visual learning material.

**DOCUMENT CONTROL**

| **Field**            | **Value**                                                       |
| -------------------- | --------------------------------------------------------------- |
| Document version     | 1.0                                                             |
| Status               | Draft - ready for MVP planning                                  |
| Prepared on          | 26 November 2026                                                |
| Product type         | Local-first AI learning assistant                               |
| Primary user         | Individual learner processing personal technical video lectures |
| Working product name | Lecture2Notes AI                                                |

**Product vision**

A learner selects one locally stored lecture. The application transcribes the audio, detects meaningful visual evidence from diagrams and live coding, aligns both streams by timestamp, and uses Claude to create detailed, topic-organized notes and editable diagrams.

**Scope note:** _This PRD captures the decisions made during discovery. Unanswered implementation choices are marked as assumptions or open decisions rather than treated as confirmed requirements._

# **1\. Executive Summary**

Lecture2Notes AI addresses the manual effort required to turn long technical lecture videos into useful study material. The initial target is screen-recorded System Design and AI Engineer training, where instructors explain concepts while drawing architecture diagrams or writing code in an editor.

The core challenge is that the source videos are stored locally and do not contain subtitles. Uploading a 500 MB–1 GB video to a model is unnecessary. The product will process the video locally, extract a timestamped transcript and a small set of meaningful visual frames, align the evidence, and send only selected structured content to the Claude API.

**MVP principle**

Do not send the full video to Claude. Keep original video processing local; use AI API calls for selected transcripts, relevant still frames, and structured segment summaries.

## **1.1 Product outcome**

- Convert one local lecture video at a time into a complete, searchable technical learning package.
- Capture both spoken explanations and important on-screen content, especially whiteboard/architecture diagrams and live coding.
- Create topic-based notes with timestamps that link learners back to the source lecture.
- Provide two diagram outputs: a best-effort recreation of the instructor's diagram and a cleaner, improved technical version.
- Keep the workflow resumable so a failure or laptop restart does not force the user to repeat completed processing stages.

## **1.2 Product success in one sentence**

A user can select a two-hour, approximately 1 GB local lecture and obtain useful, timestamp-linked technical notes, SRT subtitles, PDF, Markdown, and editable Excalidraw diagrams without uploading the original video.

# **2\. Problem Statement and Opportunity**

## **2.1 Current problem**

The user has long System Design and AI Engineer course videos on a local computer. Videos do not include subtitles. Creating notes manually is possible, and Claude can generate notes from supplied content, but obtaining the content from the video is the bottleneck.

A transcript alone is insufficient: instructors draw diagrams, navigate architecture, and explain selected code while speaking. The product must combine speech with visual evidence to preserve the technical meaning of the lecture.

## **2.2 User needs**

- Avoid manually watching, pausing, transcribing, and screenshotting every lecture.
- Understand the concept rather than receive a verbatim dump of every line of code.
- Retain important code snippets and explain why they matter, without reproducing entire applications.
- Get thorough learning notes that can support independent study, revision, and interview preparation.
- Revisit the original explanation using timestamps when a note needs clarification.

# **3\. Target User and Primary Use Case**

## **3.1 Primary persona**

| **Attribute**    | **Description**                                                                                |
| ---------------- | ---------------------------------------------------------------------------------------------- |
| User             | Individual learner studying technical courses                                                  |
| Subjects         | System Design and AI Engineering                                                               |
| Source material  | Locally stored screen-recorded lectures, typically around 2 hours and 500 MB–1 GB              |
| Screen content   | Architecture diagrams, whiteboards, code editors, terminals, and browser-based technical demos |
| Spoken language  | English                                                                                        |
| Desired workflow | Process one selected video at a time                                                           |

## **3.2 Primary job to be done**

**Job statement**

When I finish or revisit a technical lecture, I want to select the local video and automatically receive detailed, well-organized notes with important diagrams, code explanations, and timestamps, so that I can learn and revise without repeatedly watching the entire lecture.

# **4\. Confirmed Product Decisions**

| **Area**          | **Decision captured from discovery**                                                                                                                         |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Video type        | Screen recordings.                                                                                                                                           |
| On-screen content | Diagrams/whiteboards and live coding are the primary visual content types.                                                                                   |
| Diagram output    | Both a best-effort recreation of the instructor's diagram and an improved, cleaner technical diagram.                                                        |
| Code treatment    | Do not reproduce the entire codebase. Explain the concept and include only important code snippets, with their purpose and context.                          |
| Note organization | Topic-based notes with source video timestamps.                                                                                                              |
| Processing mode   | One video at a time; bulk course-folder processing is not part of the initial MVP.                                                                           |
| AI provider       | Direct Claude API integration.                                                                                                                               |
| Output formats    | Markdown, PDF, and editable Excalidraw diagrams. SRT subtitles are also included as a useful processing output.                                              |
| Lecture language  | English.                                                                                                                                                     |
| Depth             | Complete learning notes: concepts, internals, architecture, use cases, comparisons, trade-offs, best practices, interview questions, and revision summaries. |

_Not finalized during discovery: whether the MVP must produce a separate visual snapshot for every stage of a progressively drawn diagram. The MVP should preserve useful timestamped visual evidence and describe meaningful changes when detected; a dedicated diagram-evolution timeline can be prioritized after validation._

# **5\. Goals, Non-Goals, and MVP Boundaries**

## **5.1 Goals**

- Accept one local video and process its audio and video streams efficiently on the user's computer.
- Create an accurate English transcript with timestamps and export an SRT file.
- Detect and retain meaningful screen changes rather than extracting or analyzing every frame.
- Extract visible text from selected frames and preserve relevant visual evidence.
- Combine speech, visual descriptions, OCR, code snippets, and timestamps into aligned segments.
- Use Claude to synthesize segment-level understanding into comprehensive topic-based notes.
- Generate valid, editable Excalidraw files for original-style and improved diagrams.
- Allow the user to find, preview, and export the generated study package.
- Persist progress and resume from the last successful stage after interruption.

## **5.2 Non-goals for the MVP**

- Uploading or streaming the complete original video to Claude or another cloud model.
- Processing an entire course folder or running multiple videos concurrently.
- Generating a complete replacement application or reproducing every line of instructor code.
- Guaranteeing pixel-perfect recreation of hand-drawn diagrams or exact source-code recovery from low-resolution frames.
- Building a general-purpose video editor, LMS, course marketplace, or collaborative note-taking platform.
- Automatically publishing notes to third-party services.

## **5.3 MVP boundary**

**MVP definition**

A local-first application that processes one video end-to-end, produces recoverable intermediate artifacts, and exports a high-quality study package. Optimize correctness and resumability before adding batch processing or advanced editing.

# **6\. User Journey and Workflow**

| **Stage**                   | **Expected behavior**                                                                                                          |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| 1\. Select video            | User selects a local lecture file. The application reads its metadata and checks that it can be decoded.                       |
| 2\. Extract audio           | FFmpeg creates a speech-friendly audio stream locally. Audio is processed in manageable checkpoints.                           |
| 3\. Transcribe              | faster-whisper creates timestamped English transcript segments and an SRT subtitle file.                                       |
| 4\. Scan visuals            | The application scans the video at a low resolution and detects candidate screen changes.                                      |
| 5\. Select important frames | The system filters duplicates and retains frames that show meaningful diagram, code, slide, or screen changes.                 |
| 6\. Extract visual text     | OCR reads visible text. Relevant crops can be retained for diagrams or code regions.                                           |
| 7\. Align evidence          | Transcript segments and selected frames are matched by timestamps.                                                             |
| 8\. Segment lecture         | The lecture is organized into overlapping 5–10 minute processing windows, preserving context across boundaries.                |
| 9\. Analyze with Claude     | Selected transcript, key frames, OCR, and prior segment context are sent to Claude through the backend.                        |
| 10\. Synthesize notes       | Claude produces a coherent topic-based document, important code explanations, and two diagram variants where evidence permits. |
| 11\. Validate and export    | The application validates Excalidraw JSON, renders PDF, saves Markdown and SRT, and presents the output folder.                |

# **7\. Functional Requirements**

_Priority definitions: P0 = required for MVP; P1 = valuable after the end-to-end flow works; P2 = future enhancement._

| **ID** | **Requirement**            | **Acceptance summary**                                                                                                                                                                        | **Priority** |
| ------ | -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| FR-01  | Local video selection      | Allow the user to choose one local video file for a processing job. Show the selected file name, size, and detected duration.                                                                 | P0           |
| FR-02  | Video preflight            | Use FFprobe/FFmpeg to inspect streams, duration, resolution, frame rate, audio availability, and decoding compatibility. Explain unsupported or damaged files.                                | P0           |
| FR-03  | Local audio extraction     | Extract audio locally into a transcription-friendly format. Avoid creating oversized intermediate files where chunked or compressed staging is practical.                                     | P0           |
| FR-04  | English transcription      | Use faster-whisper to produce timestamped transcript segments and an SRT file. Preserve segment start/end times and transcription errors where available.                                     | P0           |
| FR-05  | Low-cost visual scan       | Scan the video at a configurable low sampling rate/resolution to identify candidate screen changes. Do not decode and retain every frame as an analysis image.                                | P0           |
| FR-06  | Visual deduplication       | Filter near-identical frames using image similarity/perceptual hashing and configurable thresholds. Use OCR changes and visual change as complementary signals.                               | P0           |
| FR-07  | Important-frame selection  | Retain meaningful frames for architecture/whiteboard changes, code or terminal changes, slide changes, and other visually significant events. Preserve timestamps.                            | P0           |
| FR-08  | OCR and crops              | Run OCR locally on selected frames. Where useful, save focused crops of code or diagram regions while preserving a link to the full frame.                                                    | P0           |
| FR-09  | Timeline alignment         | Associate selected visual evidence with nearby transcript segments by timestamp. Do not imply a visual frame is the cause of speech unless the evidence supports it.                          | P0           |
| FR-10  | Chunked analysis           | Divide content into manageable 5–10 minute windows with overlap/context handling. Maintain original timestamps in all chunks.                                                                 | P0           |
| FR-11  | Claude API integration     | Call Claude from the backend, not directly from the browser. Send structured transcript, selected still images, OCR, and context; never send the entire source video.                         | P0           |
| FR-12  | Segment understanding      | For each segment, identify concepts, definitions, mechanisms, architectural components, trade-offs, important code snippets, examples, and relevant timestamps.                               | P0           |
| FR-13  | Whole-lecture synthesis    | Combine segment summaries into a coherent topic-based document. Merge repeated explanations, retain important details, and avoid contradictory or unsupported claims.                         | P0           |
| FR-14  | Learning-note structure    | Generate explanations of concepts and internals, real-world use cases, alternatives/comparisons, design trade-offs, best practices, limitations, interview questions, and revision summaries. | P0           |
| FR-15  | Selective code explanation | Include only important code fragments visible or described in the lecture. Explain their purpose and relevance. Do not create a full-code transcription by default.                           | P0           |
| FR-16  | Diagram generation         | Generate (a) a best-effort recreation of the instructor's diagram and (b) an improved, cleaner technical diagram. Keep evidence and generated interpretation distinguishable.                 | P0           |
| FR-17  | Excalidraw validation      | Validate generated Excalidraw JSON and required element structure before export. Flag a diagram for review if generation or validation fails.                                                 | P0           |
| FR-18  | Exports                    | Create Markdown (.md), PDF (.pdf), Excalidraw (.excalidraw), and timestamped subtitles (.srt) for each successful job.                                                                        | P0           |
| FR-19  | Processing dashboard       | Show stage-level status, progress, current activity, errors, and whether a stage can be retried or resumed.                                                                                   | P0           |
| FR-20  | Checkpoint and resume      | Persist stage completion and artifact paths in SQLite. After interruption, resume from the latest valid checkpoint without repeating successful stages.                                       | P0           |
| FR-21  | Output organization        | Create a dedicated output folder per video, with predictable names for source metadata, transcript, frames, segment results, notes, diagrams, and exports.                                    | P0           |
| FR-22  | Review and traceability    | Show source timestamps for note sections and diagrams. Provide access to the relevant captured frame(s) when available.                                                                       | P1           |
| FR-23  | User-adjustable extraction | Allow advanced users to tune frame-scan sensitivity, sampling rate, and maximum retained frames after sensible defaults are validated.                                                        | P1           |
| FR-24  | Diagram evolution timeline | Create a dedicated sequence showing how a diagram changes across the lecture. This is not a confirmed MVP requirement and should follow proof-of-concept validation.                          | P2           |

# **8\. Notes and Diagram Quality Requirements**

## **8.1 Expected note structure**

- Lecture title, source filename, duration, and a short high-level summary.
- Topic-based table of contents with timestamp references for each major topic.
- Concept explanation: what it is, why it exists, when to use it, and how it works.
- Architecture and internal workflow, including components, data flow, dependencies, and failure paths when covered.
- Practical examples and real-world applications.
- Important code snippets only, accompanied by explanation of the relevant functions, methods, libraries, and design choices.
- Comparisons, alternatives, limitations, bottlenecks, and trade-offs where supported by the lecture or clearly labelled as supplemental explanation.
- Best practices, common mistakes, interview questions, and a concise revision checklist.

## **8.2 Diagram rules**

- Original-style diagram: preserve the instructor's component relationships and labels as closely as the captured evidence allows.
- Improved diagram: reorganize the same supported concept into a clearer technical layout with consistent shapes, labels, arrows, and grouping.
- Do not silently invent missing components, protocols, or relationships. Mark uncertain or inferred details in the accompanying notes.
- Retain source frame timestamps and references for diagrams so the learner can inspect the original video.
- Generated diagrams must be editable in Excalidraw; they are not guaranteed to be pixel-perfect copies of the whiteboard.

## **8.3 Factuality and provenance**

Every generated claim should be grounded in the transcript, OCR, selected screenshots, or explicitly labelled general technical context. If a code fragment is partly obscured, the system should describe the visible portion or mark it incomplete rather than fabricate missing code. If the model adds helpful background beyond the lecture, that content should be labelled as supplemental explanation.

# **9\. Proposed Technical Architecture**

The architecture is local-first. Video decoding, audio extraction, transcription, frame scanning, similarity filtering, and OCR run on the user's machine. Claude is used for interpretation and synthesis of selected content only.

| **Layer**       | **Proposed technology**         | **Responsibility**                                                                                           |
| --------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Frontend        | React + TypeScript              | Select a video, show job status, display generated artifacts, and expose retry/resume actions.               |
| Local backend   | Python + FastAPI                | Orchestrate the pipeline, manage files, call local processing libraries, call Claude, and persist job state. |
| Media tools     | FFmpeg + FFprobe                | Inspect media, extract audio, decode frames, and handle local media operations.                              |
| Transcription   | faster-whisper                  | Generate English transcript segments and timestamps locally.                                                 |
| Visual analysis | OpenCV + perceptual hash / SSIM | Sample frames, detect screen changes, and filter near-duplicates.                                            |
| Text extraction | PaddleOCR or Tesseract          | Extract text from selected screens, code editor views, and diagrams.                                         |
| AI reasoning    | Claude API                      | Analyze text and selected visual evidence, synthesize topic notes, and generate diagram data.                |
| Diagram format  | Excalidraw JSON                 | Represent editable original-style and improved diagrams.                                                     |
| Job persistence | SQLite                          | Store job state, stage checkpoints, timestamps, errors, and artifact paths.                                  |
| Output          | Local filesystem                | Store transcript, SRT, frame evidence, notes, PDF, and Excalidraw files.                                     |

## **9.1 Logical data flow**

**Processing flow**

Local video → media preflight → audio extraction → faster-whisper transcript → low-resolution visual scan → selected frames + OCR → timestamp alignment → chunked Claude analysis → whole-lecture synthesis → Markdown + PDF + Excalidraw + SRT.

## **9.2 Processing strategy for a two-hour video**

| **Pipeline stage** | **Recommended approach**                                                                                 | **Reason**                                                                                     |
| ------------------ | -------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Audio              | Extract locally; create recoverable audio/transcription checkpoints.                                     | A two-hour audio stream is far smaller than the original video; no need to upload the video.   |
| Transcription      | Run faster-whisper locally, using GPU FP16 where supported or CPU quantization as a fallback.            | Avoid per-minute cloud transcription charges and preserve local control.                       |
| Video scan         | Scan low-resolution frames at a configurable interval (initial experiment: around one frame per second). | A two-hour, 30 FPS video contains about 216,000 frames; analyzing every frame is wasteful.     |
| Frame filtering    | Use perceptual similarity/SSIM plus OCR changes and screen-change heuristics.                            | Keep meaningful visual states and discard redundant frames.                                    |
| Frame count        | Use an initial target of roughly 30–80 useful frames per two-hour lecture, adjusted for content density. | A tuning target only, not a hard cap; whiteboard-heavy or coding-heavy sections may need more. |
| AI chunking        | Analyze approximately 5–10 minute windows with overlap and prior context.                                | Controls context size and localizes failures; final synthesis restores lecture-wide structure. |
| Claude payload     | Send transcript, relevant OCR, selected images/crops, timestamps, and concise context.                   | Reduces image-token cost and avoids sending raw video.                                         |

# **10\. Claude API Strategy**

## **10.1 Two-stage reasoning**

Stage 1 - Segment analysis: Claude receives one segment at a time, with transcript timestamps, relevant visual frames, OCR text, and context from adjacent segments. It returns structured findings rather than polished final notes.

Stage 2 - Lecture synthesis: Claude receives the structured segment findings and creates the complete topic-based notes. It merges repeated topics, resolves the lecture order into a useful learning structure, and preserves source timestamps.

## **10.2 Segment output schema (illustrative)**

| **Field**             | **Meaning**                                                                 |
| --------------------- | --------------------------------------------------------------------------- |
| segment_id            | Stable identifier, such as segment_001.                                     |
| time_range            | Original video start and end timestamps.                                    |
| topics                | Concepts or subtopics identified in the segment.                            |
| explanations          | Key spoken explanations and technical details.                              |
| visual_evidence       | Frame timestamp, frame reference, OCR, and visual description.              |
| important_code        | Only relevant code snippets that are legible, with purpose and explanation. |
| diagram_events        | Components/relationships added or changed, where detectable.                |
| uncertainties         | Ambiguous speech, unreadable code, or inferred details requiring caution.   |
| cross_segment_context | References to concepts introduced earlier or continued later.               |

## **10.3 API and cost controls**

- Keep the Claude API key on the backend and out of browser code, logs, and exported artifacts.
- Make the Claude model and request settings configurable rather than hard-coding a model identifier into the product.
- Compress and resize selected images appropriately; crop to relevant content when doing so does not remove context.
- Deduplicate images before API calls and avoid resending the same frame across adjacent segments unless needed for continuity.
- Track input/output usage and estimated cost per job so the user can understand API consumption.
- Use bounded retries with backoff for transient API errors; do not retry invalid requests indefinitely.
- Consider asynchronous/batch processing only after the sequential MVP pipeline is reliable.

# **11\. UX and Screens**

| **Screen**          | **Minimum content**                                                                                              |
| ------------------- | ---------------------------------------------------------------------------------------------------------------- |
| Home / Select video | Select local video, display selected filename, duration, file size, and a Start Processing action.               |
| Processing job      | Stage list, current status, elapsed time, progress where measurable, log/error summary, and resume/retry action. |
| Job details         | Transcript/SRT status, number of selected frames, segment count, API usage summary, and generated artifact list. |
| Results             | Open Markdown/PDF, open Excalidraw diagrams, reveal output folder, and inspect timestamps/source evidence.       |
| Settings            | Claude API key configuration, model choice, local model/device options, and advanced frame sampling settings.    |

_The MVP can use a browser-based React UI served locally by FastAPI. A packaged desktop application is a future deployment decision, not a confirmed requirement._

# **12\. Data, Artifacts, and Storage**

## **12.1 Suggested job folder**

Lecture2Notes_Output/

&lt;lecture-name&gt;/

source_metadata.json

audio/ # temporary or retained extracted audio

transcript.json

subtitles.srt

frames/ # selected full frames and relevant crops

visual_index.json

segments/ # structured per-segment AI results

notes.md

notes.pdf

diagrams/

original_recreation.excalidraw

improved_architecture.excalidraw

processing_manifest.json

## **12.2 Suggested SQLite entities**

| **Entity** | **Important fields**                                                                           |
| ---------- | ---------------------------------------------------------------------------------------------- |
| Job        | job_id, source_path, source_name, duration, file_size, created_at, overall_status, output_path |
| StageRun   | stage_id, job_id, stage_name, status, started_at, completed_at, attempt_count, error_message   |
| Artifact   | artifact_id, job_id, artifact_type, path, checksum, created_at, source_time_range              |
| Segment    | segment_id, job_id, start_time, end_time, transcript_ref, visual_refs, analysis_ref, status    |
| ApiUsage   | job_id, model, request_id, input_tokens, output_tokens, estimated_cost, timestamp              |

_Persist stage outputs atomically where practical. Record checksums or source fingerprints so the application can detect when a source file has changed and avoid reusing stale artifacts._

# **13\. Non-Functional Requirements**

| **ID** | **Quality attribute**  | **Requirement**                                                                                                                                  |
| ------ | ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| NFR-01 | Local-first processing | Original video remains local. Only explicitly selected transcript/visual evidence is sent to Claude.                                             |
| NFR-02 | Large-file support     | Design for local videos around 500 MB–1 GB and durations around two hours. Validate actual limits against test hardware and supported codecs.    |
| NFR-03 | Memory efficiency      | Stream/decode media incrementally; avoid loading the entire video or all frames into RAM.                                                        |
| NFR-04 | Resilience             | Each processing stage is checkpointed. A failed API call or application restart must not discard completed local extraction work.                |
| NFR-05 | Cost visibility        | Show API usage and a cost estimate when provider usage data is available; avoid redundant image and text submissions.                            |
| NFR-06 | Security               | Store API keys securely; do not expose secrets to the frontend. Do not include secrets in logs or notes.                                         |
| NFR-07 | Traceability           | Retain original timestamps and frame references for key content and generated diagrams.                                                          |
| NFR-08 | Output validity        | Markdown and SRT must be readable; PDF must render; Excalidraw JSON must open as an editable diagram.                                            |
| NFR-09 | Maintainability        | Use separate, testable pipeline stages with clear input/output contracts and configurable thresholds.                                            |
| NFR-10 | Hardware portability   | Support CPU processing as a fallback. GPU acceleration is optional and should be detected rather than assumed.                                   |
| NFR-11 | Responsiveness         | The UI remains responsive during background processing and clearly reports progress. Do not promise a fixed processing time before benchmarking. |
| NFR-12 | User control           | User can cancel a running job safely and retain completed checkpoints for later resume.                                                          |

# **14\. Privacy, Security, and Data Handling**

- The source video, extracted audio, and frame archive are stored locally by default.
- Before the first Claude API call, clearly disclose that transcript text, selected screenshots/crops, OCR text, and segment context will be transmitted to the configured provider.
- Never transmit the original video file as part of the MVP workflow.
- Keep API credentials server-side. Prefer OS-backed secret storage or environment-based secrets for the local backend; do not write keys into SQLite or output folders.
- Provide a setting to delete temporary audio and frame artifacts after successful export, while keeping this opt-in until retention behavior is clear.
- Avoid sending unrelated desktop content: only frames decoded from the selected video are eligible for processing.

# **15\. Success Metrics and Validation**

_The following are proposed MVP evaluation measures, not existing performance claims. Establish baselines using representative lecture samples before locking numerical service-level targets._

| **Metric**                 | **How to measure**                                                                          | **Initial success criterion**                                                                                                                           |
| -------------------------- | ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Transcription quality      | Manually review a representative sample of English speech, technical terms, and timestamps. | Transcript is understandable and timestamps are sufficiently accurate to locate important explanations; errors are visible rather than silently hidden. |
| Visual precision           | Review selected frames from whiteboard and coding sections.                                 | Meaningful diagram/code state changes are retained; repetitive frames are substantially reduced.                                                        |
| Alignment usefulness       | Check whether transcript topics link to the right visual frames.                            | Learner can understand why a screenshot is associated with a section and jump to the source timestamp.                                                  |
| Note completeness          | Compare notes with the full source lecture using a topic checklist.                         | Major lecture topics and key explanations are represented without large unsupported additions.                                                          |
| Code explanation relevance | Review code examples against instructor intent.                                             | Only high-value snippets are included and their purpose is explained accurately.                                                                        |
| Diagram usefulness         | Open both generated diagrams in Excalidraw and compare with source evidence.                | Files are editable, structurally valid, and clearly distinguish original-style reconstruction from improved interpretation.                             |
| Recoverability             | Interrupt each stage during a test job and restart.                                         | Completed stages are not needlessly repeated; incomplete stages can be retried.                                                                         |
| Cost efficiency            | Record API usage for the same lecture under different frame-selection settings.             | Image deduplication and selective sending materially reduce unnecessary API usage.                                                                      |

# **16\. MVP Acceptance Criteria**

- A user can select a supported local screen-recorded lecture and start one processing job.
- The application reports detected duration, file size, and whether audio/video streams are available.
- Audio extraction and English transcription run locally; the output contains timestamped transcript segments and a valid SRT file.
- Visual scanning does not attempt to send or analyze every source frame. It retains selected frames with source timestamps and filters near-duplicates.
- OCR output is associated with the frame from which it was extracted.
- Transcript and visual evidence are joined into timestamped segments with preserved source references.
- Claude receives only selected structured content and still images; the original video is not sent.
- Generated notes are topic-based and include timestamps, concepts, internals, examples, trade-offs, best practices, interview questions, and revision summaries where supported.
- Code output is selective and explanatory; the product does not generate a full codebase transcript by default.
- The system creates two clearly distinguished Excalidraw outputs where the lecture provides sufficient diagram evidence: instructor-style recreation and improved technical diagram.
- Markdown, PDF, SRT, and Excalidraw outputs are saved in a dedicated lecture folder and open successfully.
- The user can see processing stage status and recover a job after an application restart or transient failure.
- The product clearly indicates ambiguous or low-confidence transcription, OCR, code, or diagram details rather than fabricating missing content.

# **17\. Test Plan**

| **Test scenario**                  | **What to verify**                                                                                               |
| ---------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| 10-minute proof of concept         | Validate end-to-end data contracts, note quality, image selection, Excalidraw validity, and API usage.           |
| Two-hour, ~1 GB lecture            | Validate memory use, stage duration, temporary storage, checkpointing, and export quality on the target machine. |
| Whiteboard-heavy lecture           | Check diagram state detection, OCR, timestamp association, and original/improved diagram outputs.                |
| Live-coding lecture                | Check editor changes, code legibility, selective snippets, and explanation accuracy.                             |
| Low-resolution / blurry recording  | Confirm uncertain code and text are flagged rather than hallucinated.                                            |
| Noisy audio / technical vocabulary | Measure transcription errors and verify that important technical terms can be corrected or reviewed.             |
| API unavailable / rate-limited     | Verify bounded retry, checkpoint preservation, useful error message, and resume behavior.                        |
| Interrupted processing             | Terminate the app between stages and verify restart from the last completed checkpoint.                          |
| Unsupported/corrupt file           | Verify preflight fails safely with a useful explanation and no corrupted partial export.                         |

# **18\. Risks and Mitigations**

| **Risk**                                | **Mitigation**                                                                                                                              |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| Technical terms transcribed incorrectly | Use vocabulary-aware prompt/context only where needed; retain timestamps; allow transcript review/correction; flag low-confidence sections. |
| OCR misses code or whiteboard text      | Use OCR as supporting evidence, not ground truth; retain original frame/crops; use vision reasoning on selected difficult frames.           |
| Too many or too few screenshots         | Tune sampling and deduplication against representative lectures; use content-density-aware thresholds and allow manual review.              |
| AI invents missing diagram/code details | Require evidence-linked generation, uncertainty fields, and explicit distinction between source recreation and improved interpretation.     |
| Claude API cost becomes high            | Deduplicate/crop images, send only important frames, track usage, and use segment-level text synthesis.                                     |
| Very slow local processing              | Benchmark CPU and GPU configurations; allow background processing; use hardware-aware model settings and stage-level metrics.               |
| Large temporary storage use             | Use chunked audio/staged frames, clean temporary artifacts under user control, and display disk-space warnings.                             |
| Context lost across chunks              | Use overlap, segment summaries, stable topic IDs, and a final lecture synthesis step.                                                       |
| Generated Excalidraw JSON invalid       | Validate schema/element structure, run a smoke-open test where possible, and preserve the prompt/result for retry.                          |

# **19\. Delivery Plan**

| **Phase**                                | **Scope**                                                                                                                                          | **Exit outcome**                                             |
| ---------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| Phase 0 - Technical spike                | Run a 10-minute sample through FFmpeg, faster-whisper, OpenCV frame selection, OCR, Claude segment analysis, and one Markdown + Excalidraw export. | Validate the approach and identify hardware/API bottlenecks. |
| Phase 1 - Reliable local extraction      | Implement file preflight, audio extraction, transcript/SRT, visual sampling, deduplication, OCR, timestamp alignment, and local artifact storage.  | Produce reusable structured content without Claude.          |
| Phase 2 - AI analysis and learning notes | Add Claude API, segment analysis, whole-lecture synthesis, topic-based notes, selective code explanation, and provenance.                          | Generate useful notes from the structured content.           |
| Phase 3 - Diagrams and export            | Add original-style and improved diagram generation, Excalidraw validation, PDF rendering, and results view.                                        | Deliver the complete study package.                          |
| Phase 4 - Reliability and polish         | Add SQLite checkpoints, restart/resume, retry controls, usage reporting, secure key storage, and performance tuning.                               | Make the two-hour workflow dependable.                       |
| Later - Enhancements                     | Diagram evolution timeline, advanced manual frame selection, transcript editing, batch course folders, and desktop packaging.                      | Expand after MVP quality is proven.                          |

# **20\. Assumptions and Open Decisions**

## **20.1 Working assumptions**

- The initial user is a single learner using a Windows desktop/laptop; cross-platform packaging is not a first-release commitment.
- The application is local-first and can initially run a local FastAPI backend with a React UI in the browser.
- The user has access to a Claude API key and accepts provider API charges for selected content analysis.
- A supported media format can be decoded by the installed FFmpeg build; exact format support will be validated in preflight.
- GPU acceleration is optional. Actual processing time depends on CPU/GPU, video codec, resolution, and selected Whisper model.
- The first proof of concept uses a 10-minute clip before testing a complete two-hour lecture.

## **20.2 Decisions to finalize during implementation**

- Exact Whisper model and device configuration after benchmarking the user's hardware.
- Claude model/version, request strategy, and per-lecture cost budget.
- Supported video containers/codecs and maximum tested file size.
- Whether API usage estimates are based on provider-reported usage, local estimates, or both.
- Whether temporary audio and frame artifacts are retained by default or automatically cleaned after export.
- Whether users can edit transcript/OCR corrections in the MVP or only rerun selected stages.
- Whether diagram stage-by-stage evolution is promoted from a later enhancement into the MVP.

# **21\. Appendix: Example Structured Segment**

The following illustrates the data contract between local media processing and Claude. It is not a requirement to use this exact JSON schema; the implementation may refine it while preserving the same information.

```
{
  "segment_id": "segment_001",
  "start_seconds": 0,
  "end_seconds": 600,
  "transcript": [
    {"start": 125.2, "end": 132.8, "text": "We add Redis between the application and database..."}
  ],
  "visuals": [
    {
      "timestamp_seconds": 135.0,
      "frame_path": "frames/frame_00135.jpg",
      "ocr_text": "Application -> Redis -> Database",
      "visual_type": "architecture_diagram"
    }
  ],
  "context_from_previous_segment": "The lecture introduced database load and caching."
}
```

**Definition of done for the first milestone**

A 10-minute English screen-recorded lecture can be selected locally, transcribed, visually sampled, OCR-processed, aligned, analyzed by Claude, and exported as Markdown plus at least one valid editable Excalidraw diagram. The same job can resume after an intentional interruption.