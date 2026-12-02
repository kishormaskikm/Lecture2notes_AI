"""Unit tests for the Phase 10.2 OpenAI SDK foundation."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.core.config import get_settings
from app.domain.exceptions import (
    OpenAIAuthenticationError,
    OpenAIInvalidRequestError,
    OpenAIRateLimitError,
    OpenAITimeoutError,
)
from app.integrations.openai.client import OpenAIService


class FakeResponses:
    def __init__(self, response=None, exc: Exception | None = None) -> None:
        self.response = response
        self.exc = exc
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return self.response


class FakeClient:
    def __init__(self, responses: FakeResponses) -> None:
        self.responses = responses


@pytest.fixture
def openai_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1")
    monkeypatch.setenv("OPENAI_TIMEOUT", "30")
    monkeypatch.setenv("OPENAI_MAX_RETRIES", "2")
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


def test_missing_api_key_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()

    with pytest.raises(OpenAIAuthenticationError, match="OPENAI_API_KEY"):
        OpenAIService(get_settings())


def test_successful_text_response_extracts_usage(openai_settings) -> None:
    usage = SimpleNamespace(
        input_tokens=120,
        output_tokens=35,
        total_tokens=155,
        input_tokens_details=SimpleNamespace(cached_tokens=20),
        output_tokens_details=SimpleNamespace(reasoning_tokens=5),
        model_dump=lambda: {
            "input_tokens": 120,
            "output_tokens": 35,
            "total_tokens": 155,
        },
    )
    response = SimpleNamespace(
        id="resp_123",
        model="gpt-4.1",
        output_text="Hello lecture",
        usage=usage,
    )

    fake = FakeResponses(response=response)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)
    result = service.create_text_response("Summarize this text-only foundation request.")

    assert result.text == "Hello lecture"
    assert result.usage.model == "gpt-4.1"
    assert result.usage.input_tokens == 120
    assert result.usage.output_tokens == 35
    assert result.usage.total_tokens == 155
    assert result.usage.request_id == "resp_123"
    assert fake.calls == 1


def test_authentication_error_is_sanitized(openai_settings) -> None:
    from openai import AuthenticationError

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(401, request=request)
    exc = AuthenticationError("invalid key", response=response, body={"message": "secret detail"})

    fake = FakeResponses(exc=exc)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)

    with pytest.raises(OpenAIAuthenticationError, match="authentication failed"):
        service.create_text_response("hello")


def test_rate_limit_retries_then_succeeds(openai_settings) -> None:
    from openai import RateLimitError

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(429, request=request)
    rate_error = RateLimitError("rate limited", response=response, body={"message": "detail"})

    class RetryThenSuccess:
        def __init__(self) -> None:
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise rate_error
            return SimpleNamespace(
                id="resp_retry",
                model="gpt-4.1",
                output_text="success",
                usage=None,
            )

    client = SimpleNamespace(responses=RetryThenSuccess())
    service = OpenAIService(openai_settings, client=client, sleep=lambda _: None)

    result = service.create_text_response("hello")

    assert result.text == "success"
    assert client.responses.calls == 2


def test_rate_limit_exhaustion_is_mapped(openai_settings) -> None:
    from openai import RateLimitError

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(429, request=request)
    exc = RateLimitError("rate limited", response=response, body={})

    fake = FakeResponses(exc=exc)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)

    with pytest.raises(OpenAIRateLimitError):
        service.create_text_response("hello")


def test_timeout_is_mapped(openai_settings) -> None:
    from openai import APITimeoutError

    exc = APITimeoutError(httpx.Request("POST", "https://api.openai.com/v1/responses"))
    fake = FakeResponses(exc=exc)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)

    with pytest.raises(OpenAITimeoutError):
        service.create_text_response("hello")


def test_bad_request_is_permanent(openai_settings) -> None:
    from openai import BadRequestError

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(400, request=request)
    exc = BadRequestError("invalid model", response=response, body={})

    fake = FakeResponses(exc=exc)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)

    with pytest.raises(OpenAIInvalidRequestError):
        service.create_text_response("hello")


def test_bad_request_includes_safe_provider_code_and_parameter(openai_settings) -> None:
    from openai import BadRequestError

    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(400, request=request)
    exc = BadRequestError(
        "provider details may include request content",
        response=response,
        body={
            "error": {
                "code": "invalid_json_schema",
                "param": "text.format.schema.properties.concepts.items",
                "message": "Do not expose this provider message.",
            }
        },
    )
    service = OpenAIService(
        openai_settings,
        client=FakeClient(FakeResponses(exc=exc)),
        sleep=lambda _: None,
    )

    with pytest.raises(OpenAIInvalidRequestError) as error:
        service.create_multimodal_response(
            input_items=[{"role": "user", "content": "test"}]
        )

    assert "invalid_json_schema" in str(error.value)
    assert "text.format.schema.properties.concepts.items" in str(error.value)
    assert "Do not expose" not in str(error.value)


def test_multimodal_response_accepts_input_items_and_text_format(openai_settings) -> None:
    response = SimpleNamespace(
        id="resp_multimodal",
        model="gpt-4.1",
        output_text='{"schema_version":"10.5","video_id":"12da828bc60e4d8fb9c9ed54320e2b53","chunk_id":"CHUNK-000001","time_range":"00:00:00 - 00:05:00"}',
        usage=None,
    )
    fake = FakeResponses(response=response)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)

    result = service.create_multimodal_response(
        input_items=[{
            "role": "user",
            "content": [{"type": "input_text", "text": "Analyze this lecture"}],
        }],
        text_format={"type": "json_schema", "name": "lecture_chunk_analysis", "strict": True, "schema": {}},
    )

    assert result.text.startswith('{"schema_version"')
    assert fake.calls == 1


def test_empty_input_is_rejected(openai_settings) -> None:
    fake = FakeResponses(response=None)
    service = OpenAIService(openai_settings, client=FakeClient(fake), sleep=lambda _: None)

    with pytest.raises(OpenAIInvalidRequestError, match="empty"):
        service.create_text_response("  ")
