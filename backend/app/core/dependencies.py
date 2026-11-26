"""FastAPI dependency providers.

Re-usable ``Depends()`` callables for route handlers.  Phase 1 exposes only
the ``Settings`` dependency; database sessions and service instances will be
added in later phases.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings


def get_current_settings() -> Settings:
    """Dependency that returns the application settings singleton."""
    return get_settings()
