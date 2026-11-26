"""Job artifact listing and download routes.

Placeholder – artifact listing and download will be implemented in later
phases.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/artifacts", tags=["artifacts"])


# Future: GET /jobs/{job_id}/artifacts, GET /jobs/{job_id}/artifacts/{artifact_id}
