"""Optional live OpenAI smoke test; skipped unless explicitly enabled."""

from __future__ import annotations

import os

import pytest

from app.core.config import get_settings
from app.integrations.openai.client import OpenAIService


@pytest.mark.skipif(
    os.getenv("RUN_OPENAI_INTEGRATION") != "1",
    reason="Set RUN_OPENAI_INTEGRATION=1 and OPENAI_API_KEY to run this live test.",
)
@pytest.mark.asyncio
async def test_optional_openai_text_response() -> None:
    settings = get_settings()
    result = await OpenAIService(settings).create_text_response_async(
        "Reply with exactly: Lecture2Notes foundation test"
    )

    assert "Lecture2Notes" in result.text
