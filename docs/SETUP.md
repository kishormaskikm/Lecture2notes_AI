# Development Setup

Backend and frontend use separate environments.

## Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS / Linux
pip install -e ".[dev]"

# Copy env config (from repo root)
cp .env.example .env

# Start the API
python -m scripts.run_api

# Run tests
pytest
```

The API listens on **http://127.0.0.1:8000** by default.  
Interactive API docs: http://127.0.0.1:8000/docs (development mode only).

The development runner intentionally disables Uvicorn auto-reload. Some API
operations, including Phase 11 synthesis, run as in-process background jobs;
reloading or shutting down the server while one is active cancels that job.
Restart the API manually after backend code changes. Ctrl+C is ignored while a
Phase 11 synthesis is active so the in-process job can finish; stop the server
after the job reaches a terminal status.

### Video upload

Send one `multipart/form-data` file field named `file` to `POST /api/v1/jobs`. Supported containers are MP4, M4V, MOV, 3GP/3G2, MKV, WebM, AVI, WMV/ASF, FLV, MPEG, and MPEG transport stream (`.ts`, `.mts`, `.m2ts`). The backend streams the upload to local storage, checks the extension and container signature, and atomically stages it in a generated video-ID directory.

Set `UPLOAD_DIRECTORY` and `MAX_UPLOAD_SIZE_BYTES` in the repository `.env` to configure local storage and the byte limit. The default limit is 2 GiB.

Compression is currently disabled by default. Configure `VIDEO_COMPRESSION_ENABLED`, `VIDEO_COMPRESSION_CRF`, `VIDEO_COMPRESSION_FALLBACK_CRF`, `VIDEO_COMPRESSION_PRESET`, `VIDEO_COMPRESSION_AUDIO_BITRATE`, and `VIDEO_COMPRESSION_KEEP_ORIGINAL_IF_LARGER`. The defaults are CRF 23 with an optional CRF 28 fallback pass, preset `slow`, AAC 128 kbps, and retaining the original unless the validated fallback is smaller. Set `VIDEO_COMPRESSION_FALLBACK_CRF=` to disable fallback re-encoding. `FFMPEG_EXECUTABLE` and `FFPROBE_EXECUTABLE` may be executable names or absolute paths.

Successful responses include `video_id`, sanitized original `filename`, `file_size`, and `status`. `file_size` remains the size of the original accepted upload field, while the stored final file may be smaller after compression.

Example using curl:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/jobs \
    -F "file=@lecture.mp4"
```

Compression uses `ffmpeg` and `ffprobe`. Install both and ensure they are on `PATH`, or set absolute executable paths through `FFMPEG_EXECUTABLE` and `FFPROBE_EXECUTABLE`. Verify them manually:

```powershell
ffmpeg -version
ffprobe -version
```

After an upload, the final file is stored in `Lecture2Notes_Output/uploads/<video-id>/`. Compression is currently disabled, so the staged source retains its original supported extension.

### Audio extraction

Extract the original uploaded video's primary audio stream with:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/jobs/<video-id>/audio/extract
```

Retrieve persisted extraction metadata with:

```bash
curl http://127.0.0.1:8000/api/v1/jobs/<video-id>/audio
```

The output is `Lecture2Notes_Output/uploads/<video-id>/audio/<video-id>_extracted_audio.wav`. Configure the Whisper-ready format with `AUDIO_SAMPLE_RATE` (default `16000`) and `AUDIO_CHANNELS` (default `1`). A failed retry preserves the previous valid WAV and removes temporary output.

### Transcription

Start faster-whisper transcription for an uploaded video that already has extracted audio:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/jobs/<video-id>/transcribe
```

Retrieve status or structured transcript JSON:

```bash
curl http://127.0.0.1:8000/api/v1/jobs/<video-id>/transcription
curl http://127.0.0.1:8000/api/v1/jobs/<video-id>/transcript
```

Set `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE`, `WHISPER_CPU_COMPUTE_TYPE`, `WHISPER_LANGUAGE`, `WHISPER_BEAM_SIZE`, and `WHISPER_VAD_FILTER` in `.env`. `WHISPER_DEVICE=auto` detects CUDA availability and otherwise uses CPU. The default model is `small`, CPU compute type is `int8`, language is `en`, beam size is `5`, and VAD filtering is enabled.

Outputs are saved in `Lecture2Notes_Output/uploads/<video-id>/transcript.json`, `subtitles.srt`, and `transcription.json`.

### Frame extraction

Start periodic frame extraction with:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/extract"
```

Use an interval override or force a retry:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/extract?interval_seconds=10&retry=true"
```

Retrieve status or frame metadata:

```bash
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames"
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/index"
```

Configure `FRAME_EXTRACTION_INTERVAL_SECONDS`, `FRAME_OUTPUT_FORMAT`, and `FRAME_JPEG_QUALITY`. Defaults are 5 seconds, `jpg`, and quality setting `2`. Frames and `frames_metadata.json` are stored under `Lecture2Notes_Output/uploads/<video-id>/frames/`.

### Frame selection

Start deduplication and representative frame selection with:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/select"
```

Optional threshold, algorithm and maximum limits:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/select?threshold=8&hash_algorithm=dhash&max_selected=0&retry=true"
```

Retrieve status or selected metadata:

```bash
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/selection"
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/frames/selected"
```

Configure `FRAME_SIMILARITY_THRESHOLD` (default `8`, range `0–64`), `FRAME_HASH_ALGORITHM` (supported: `dhash`) and `FRAME_MAX_SELECTED` (`0` means unlimited). Selection reads Phase 6 metadata and leaves original extracted images unchanged. It writes `Lecture2Notes_Output/uploads/<video-id>/frame_selection.json` and `frames/selected_frames_metadata.json`.

### OCR processing

Run OCR only on selected Phase 7 frame metadata:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/ocr"
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/ocr?retry=true"
```

Retrieve persisted OCR status and results:

```bash
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/ocr"
```

Configure `OCR_ENGINE=tesseract`, `OCR_LANGUAGE=eng`, `OCR_CONFIDENCE_THRESHOLD=0`, and `TESSERACT_EXECUTABLE=tesseract`. Tesseract runs on CPU. Outputs are stored in `Lecture2Notes_Output/uploads/<video-id>/ocr_results.json` and `ocr_text.txt`.

### Evidence alignment and chunking

Generate timestamp-aware evidence chunks after transcript, frame selection and OCR processing:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/evidence/chunks"
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/evidence/chunks?chunk_duration_seconds=300&chunk_overlap_seconds=30&retry=true"
```

Retrieve the consolidated chunk artifact:

```bash
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/evidence/chunks"
```

Configure `EVIDENCE_CHUNK_DURATION_SECONDS` (default `300`) and `EVIDENCE_CHUNK_OVERLAP_SECONDS` (default `30`). Overlap must be less than duration.

Outputs are stored in `Lecture2Notes_Output/uploads/<video-id>/evidence_chunks.json` and `evidence_chunks_preview.md`.

### AI evidence optimization

Prepare compact deterministic evidence packages for a future LLM:

```bash
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/ai-evidence"
curl -X POST "http://127.0.0.1:8000/api/v1/jobs/<video-id>/ai-evidence?retry=true"
curl "http://127.0.0.1:8000/api/v1/jobs/<video-id>/ai-evidence"
```

Outputs are stored in `Lecture2Notes_Output/uploads/<video-id>/ai_input/`:

- `ai_input_chunks.json`
- `ai_input_preview.md`
- `image_manifest.json`

A status file is stored as `Lecture2Notes_Output/uploads/<video-id>/ai_evidence_status.json`. Phase 9.1 uses no LLM/API and does not modify the original Phase 9 artifacts.

### Phase 10.1 and 10.2 foundation

Configure the OpenAI SDK foundation with:

```env
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4.1
OPENAI_TIMEOUT=60
OPENAI_MAX_RETRIES=2
```

No OpenAI request is sent by normal tests or by Phase 10.1 validation. To run the optional live smoke test:

```powershell
$env:RUN_OPENAI_INTEGRATION="1"
$env:OPENAI_API_KEY="your-key"
python -m pytest tests/integration/test_openai_integration_optional.py -q
```

The live test consumes API credits. Phase 10.1 validates `ai_input/ai_input_chunks.json` and `ai_input/image_manifest.json`; Phase 10.2 provides only the text-only Responses API foundation. Image resolution, multimodal request building, chunk analysis, resumability and UI integration are not implemented yet.

### Phase 10.3 image resolution

Phase 10.3 provides an internal resolver only; no API route or OpenAI request is added.

The resolver reads Phase 9.1 `image_manifest.json` references, resolves them beneath `<video-directory>/`, verifies JPEG/PNG/WEBP files with PIL, and returns structured resolved/failed image metadata. It rejects absolute paths, traversal, escaping symbolic links and unsupported/corrupted/empty files.

Run resolver tests with:

```powershell
python -m pytest tests/unit/test_phase10_image_resolver.py tests/unit/test_phase10_contract.py -q
```

Missing or invalid individual frames are reported as warnings/outcomes and do not discard usable chunk evidence.

### Phase 10.4 multimodal request preparation

Phase 10.4 is a dry-run-only builder; it prepares SDK-compatible Responses API content but makes no OpenAI call.

Configure batching and image detail with:

```env
OPENAI_IMAGE_BATCH_SIZE=4
OPENAI_IMAGE_DETAIL=high
```

The builder reads Phase 9.1/10.1 evidence and resolved Phase 10.3 images, associates transcript segments and OCR by timestamp/frame ID, encodes only resolved JPEG/PNG/WEBP images into in-memory data URLs, and provides metadata plus preview objects. Base64 image payloads are never written to persistent JSON and are omitted from previews.

Run its tests with:

```powershell
python -m pytest tests/unit/test_openai_request_builder.py -q
```

## Frontend

```bash
cd frontend
npm install
npm run dev
```

The frontend dev server runs on **http://localhost:5173** by default.
