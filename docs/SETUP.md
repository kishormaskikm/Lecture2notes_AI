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

## Frontend

```bash
cd frontend
npm install
npm run dev
```

The frontend dev server runs on **http://localhost:5173** by default.
