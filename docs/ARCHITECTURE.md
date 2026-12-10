# Architecture Notes

- Frontend is a separate React + TypeScript application.
- Backend is a FastAPI modular monolith with a dedicated local worker.
- SQLite stores metadata; the filesystem stores media and generated artifacts.
- Processing stages are checkpointed and stage dependencies are fingerprinted.
- Default Phase 10 reads Phase 9.1 evidence, makes one complete OpenAI multimodal request with actual selected image bytes, and renders classified lecture context with textual visual descriptions.
- The default Claude handoff is text-only: `lecture_context.md`, `claude_prompt.md`, and internal `handoff_status.json`; source images remain in Phase 9.1 storage.
- Deterministic output processing consolidates duplicate topics/visuals and measures context size. No second LLM compression call or frontend change is used.
- Claude receives the Markdown files manually; no Claude API is used. Phase 11 synthesis is not required by the default workflow.
- OpenAI receives timestamped transcript/OCR and actual selected frame content only, never the original video or full audio.
