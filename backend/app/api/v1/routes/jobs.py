"""Job lifecycle API routes.

Placeholder – endpoints for job creation, status, events, and actions
will be implemented in later phases.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/jobs", tags=["jobs"])


# Future: POST / (create job), GET /{job_id}, GET /{job_id}/events,
#         POST /{job_id}/actions
