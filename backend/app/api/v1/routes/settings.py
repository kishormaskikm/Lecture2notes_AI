"""Application settings routes.

Placeholder – settings read/update endpoints will be implemented in later
phases.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/settings", tags=["settings"])


# Future: GET / (read settings), PUT / (update settings)
