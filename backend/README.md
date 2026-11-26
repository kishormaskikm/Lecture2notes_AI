# Lecture2Notes AI Backend

FastAPI modular monolith and separate local worker for media processing, transcription, OCR, AI analysis, checkpoints, and exports.

## Quick start

### Prerequisites

- Python 3.11+
- pip (or a PEP-517-compatible build tool)

### Setup

```bash
# From the repository root
cd backend

# Create and activate a virtual environment
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

# Install runtime + dev dependencies
pip install -e ".[dev]"
```

### Configuration

Copy the example environment file and edit as needed:

```bash
# From the repository root
cp .env.example .env
```

Key variables:

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | `development` | `development`, `production`, or `testing` |
| `API_HOST` | `127.0.0.1` | Bind address (keep localhost for security) |
| `API_PORT` | `8000` | HTTP port |
| `CORS_ALLOWED_ORIGIN` | `http://localhost:5173` | Frontend origin for CORS |
| `ANTHROPIC_API_KEY` | *(empty)* | Claude API key (not required for Phase 1) |
| `LOG_LEVEL` | `INFO` | Python log level |
| `LOG_FORMAT` | `text` | `text` for development, `json` for structured output |

### Run the backend

```bash
cd backend
python -m scripts.run_api
```

The API starts at **http://127.0.0.1:8000**. Interactive docs are available at `/docs` in development mode.

### Run tests

```bash
cd backend
pytest
```

### Verify health check

```bash
curl http://127.0.0.1:8000/api/v1/health
```

Expected response:

```json
{
  "status": "ok",
  "app_name": "Lecture2Notes AI",
  "version": "0.1.0",
  "environment": "development",
  "api_key_configured": false,
  "timestamp": "2026-11-26T17:30:00Z"
}
```

## Project structure

```
backend/
├── app/
│   ├── api/v1/routes/     # Versioned API route modules
│   ├── core/              # Config, logging, errors, dependencies
│   ├── domain/            # Enums, exceptions, entities
│   ├── schemas/           # Pydantic request/response models
│   ├── services/          # Business logic (future phases)
│   ├── repositories/      # Data access (future phases)
│   ├── integrations/      # External tool wrappers (future phases)
│   ├── models/            # SQLAlchemy/ORM models (future phases)
│   ├── utils/             # Shared helpers
│   └── main.py            # FastAPI application factory
├── scripts/               # Dev runner scripts
├── tests/                 # pytest test suite
├── worker/                # Dedicated processing worker (future phases)
└── pyproject.toml         # Dependencies and tool config
```
