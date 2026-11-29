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

### Video upload

Send one `multipart/form-data` file field named `file` to `POST /api/v1/jobs`. Supported containers are MP4, M4V, MOV, 3GP/3G2, MKV, WebM, AVI, WMV/ASF, FLV, MPEG, and MPEG transport stream (`.ts`, `.mts`, `.m2ts`). The backend streams the upload to local storage, checks the extension and container signature, and atomically stages it in a generated video-ID directory.

Set `UPLOAD_DIRECTORY` and `MAX_UPLOAD_SIZE_BYTES` in the repository `.env` to configure local storage and the byte limit. The default limit is 2 GiB. Successful responses include `video_id`, sanitized original `filename`, `file_size`, and `status`.

Example using curl:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/jobs \
    -F "file=@lecture.mp4"
```

## Frontend

```bash
cd frontend
npm install
npm run dev
```

The frontend dev server runs on **http://localhost:5173** by default.
