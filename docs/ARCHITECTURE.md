# Architecture Notes

- Frontend is a separate React + TypeScript application.
- Backend is a FastAPI modular monolith with a dedicated local worker.
- SQLite stores metadata; the filesystem stores media and generated artifacts.
- Processing stages are checkpointed and stage dependencies are fingerprinted.
- Claude receives only bounded selected evidence, never the original video or full audio.
