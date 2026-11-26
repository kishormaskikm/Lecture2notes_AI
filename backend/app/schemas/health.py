"""Health-check response schema."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Response body returned by ``GET /api/v1/health``."""

    status: str = Field(
        default="ok",
        description="Service health status.",
        examples=["ok"],
    )
    app_name: str = Field(
        description="Application display name.",
        examples=["Lecture2Notes AI"],
    )
    version: str = Field(
        description="Backend version identifier.",
        examples=["0.1.0"],
    )
    environment: str = Field(
        description="Current deployment environment.",
        examples=["development"],
    )
    api_key_configured: bool = Field(
        description="Whether an Anthropic API key has been set.",
    )
    timestamp: datetime = Field(
        description="Server UTC time when the response was generated.",
    )
