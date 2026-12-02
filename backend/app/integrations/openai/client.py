"""Modular official OpenAI SDK foundation for later Phase 10 components."""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    RateLimitError,
)

from app.core.config import Settings
from app.domain.exceptions import (
    OpenAIAuthenticationError,
    OpenAIInvalidRequestError,
    OpenAIRateLimitError,
    OpenAITemporaryError,
    OpenAITimeoutError,
)
from app.schemas.openai_phase10 import OpenAIUsageMetadata


@dataclass(frozen=True)
class OpenAITextResult:
    """Text-only foundation result; no image or lecture-analysis behavior."""

    text: str
    usage: OpenAIUsageMetadata


class OpenAIService:
    """Initialize the official SDK and execute bounded text-only foundation requests."""

    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self._settings = settings
        self._sleep = sleep

        if not settings.openai_api_key.strip():
            raise OpenAIAuthenticationError(
                "OPENAI_API_KEY is not configured."
            )

        if client is not None:
            self._client = client
        else:
            self._client = OpenAI(
                api_key=settings.openai_api_key,
                timeout=settings.openai_timeout,
                max_retries=0,
            )

    @staticmethod
    def _invalid_request_message(exc: BadRequestError) -> str:
        """Return provider error identifiers without storing request contents."""
        error = getattr(exc, "body", None)
        if isinstance(error, dict):
            nested_error = error.get("error")
            if isinstance(nested_error, dict):
                error = nested_error

        code = error.get("code") if isinstance(error, dict) else None
        param = error.get("param") if isinstance(error, dict) else None
        code = code or getattr(exc, "code", None)
        param = param or getattr(exc, "param", None)

        details: list[str] = []
        if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", code):
            details.append(f"code={code}")
        if isinstance(param, str) and re.fullmatch(r"[A-Za-z0-9_.\[\]-]{1,160}", param):
            details.append(f"param={param}")

        if details:
            return f"OpenAI rejected request configuration ({', '.join(details)})."
        return "OpenAI rejected the request configuration or model identifier."

    def create_text_response(
        self,
        input_text: str,
        instructions: str | None = None,
        model: str | None = None,
    ) -> OpenAITextResult:
        """Call Responses API with text only. Image/lecture analysis stays in later phases."""
        if not isinstance(input_text, str) or not input_text.strip():
            raise OpenAIInvalidRequestError("OpenAI input text must not be empty.")

        selected_model = model or self._settings.openai_model
        if not selected_model.strip():
            raise OpenAIInvalidRequestError("OPENAI_MODEL must not be empty.")

        attempts = self._settings.openai_max_retries + 1
        started = time.perf_counter()

        for attempt in range(attempts):
            try:
                kwargs: dict[str, Any] = {
                    "model": selected_model,
                    "input": input_text,
                }
                if instructions:
                    kwargs["instructions"] = instructions

                response = self._client.responses.create(**kwargs)
                duration = time.perf_counter() - started
                usage = self._extract_usage(response, selected_model, duration)
                text = getattr(response, "output_text", None)
                if not isinstance(text, str):
                    text = self._extract_output_text(response)
                if not isinstance(text, str):
                    raise OpenAITemporaryError(
                        "OpenAI returned an unexpected response without text output."
                    )

                return OpenAITextResult(text=text, usage=usage)

            except AuthenticationError as exc:
                raise OpenAIAuthenticationError(
                    "OpenAI authentication failed. Check the configured API key."
                ) from exc
            except RateLimitError as exc:
                if attempt + 1 < attempts:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise OpenAIRateLimitError(
                    "OpenAI rate limit reached after bounded retries."
                ) from exc
            except APITimeoutError as exc:
                if attempt + 1 < attempts:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise OpenAITimeoutError(
                    "OpenAI request timed out after bounded retries."
                ) from exc
            except APIConnectionError as exc:
                if attempt + 1 < attempts:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise OpenAITemporaryError(
                    "Could not connect to OpenAI after bounded retries."
                ) from exc
            except BadRequestError as exc:
                raise OpenAIInvalidRequestError(
                    self._invalid_request_message(exc)
                ) from exc
            except APIStatusError as exc:
                status_code = getattr(exc, "status_code", None)
                if status_code is not None and int(status_code) >= 500:
                    if attempt + 1 < attempts:
                        self._sleep(0.5 * (2**attempt))
                        continue
                    raise OpenAITemporaryError(
                        "OpenAI temporary service failure after bounded retries."
                    ) from exc
                raise OpenAIInvalidRequestError(
                    "OpenAI rejected the request configuration."
                ) from exc
            except OpenAITemporaryError:
                raise

        raise OpenAITemporaryError("OpenAI request failed after bounded retries.")

    def create_multimodal_response(
        self,
        input_items: list[dict[str, Any]],
        text_format: dict[str, Any] | None = None,
        instructions: str | None = None,
        model: str | None = None,
    ) -> OpenAITextResult:
        """Call Responses API with SDK-compatible text/image input items."""
        if not isinstance(input_items, list) or not input_items:
            raise OpenAIInvalidRequestError("OpenAI multimodal input must not be empty.")

        selected_model = model or self._settings.openai_model
        if not selected_model.strip():
            raise OpenAIInvalidRequestError("OPENAI_MODEL must not be empty.")

        attempts = self._settings.openai_max_retries + 1
        started = time.perf_counter()

        for attempt in range(attempts):
            try:
                kwargs: dict[str, Any] = {
                    "model": selected_model,
                    "input": input_items,
                }
                if instructions:
                    kwargs["instructions"] = instructions
                if text_format:
                    kwargs["text"] = {"format": text_format}

                response = self._client.responses.create(**kwargs)
                duration = time.perf_counter() - started
                usage = self._extract_usage(response, selected_model, duration)
                text = getattr(response, "output_text", None)
                if not isinstance(text, str):
                    text = self._extract_output_text(response)
                if not isinstance(text, str) or not text.strip():
                    raise OpenAITemporaryError(
                        "OpenAI returned an unexpected response without text output."
                    )

                return OpenAITextResult(text=text, usage=usage)

            except AuthenticationError as exc:
                raise OpenAIAuthenticationError(
                    "OpenAI authentication failed. Check the configured API key."
                ) from exc
            except RateLimitError as exc:
                if attempt + 1 < attempts:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise OpenAIRateLimitError(
                    "OpenAI rate limit reached after bounded retries."
                ) from exc
            except APITimeoutError as exc:
                if attempt + 1 < attempts:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise OpenAITimeoutError(
                    "OpenAI request timed out after bounded retries."
                ) from exc
            except APIConnectionError as exc:
                if attempt + 1 < attempts:
                    self._sleep(0.5 * (2**attempt))
                    continue
                raise OpenAITemporaryError(
                    "Could not connect to OpenAI after bounded retries."
                ) from exc
            except BadRequestError as exc:
                raise OpenAIInvalidRequestError(
                    self._invalid_request_message(exc)
                ) from exc
            except APIStatusError as exc:
                status_code = getattr(exc, "status_code", None)
                if status_code is not None and int(status_code) >= 500:
                    if attempt + 1 < attempts:
                        self._sleep(0.5 * (2**attempt))
                        continue
                    raise OpenAITemporaryError(
                        "OpenAI temporary service failure after bounded retries."
                    ) from exc
                raise OpenAIInvalidRequestError(
                    "OpenAI rejected the request configuration."
                ) from exc
            except OpenAITemporaryError:
                raise

        raise OpenAITemporaryError("OpenAI request failed after bounded retries.")

    async def create_text_response_async(
        self,
        input_text: str,
        instructions: str | None = None,
        model: str | None = None,
    ) -> OpenAITextResult:
        """Async convenience wrapper; calls the same bounded text-only foundation."""
        return await asyncio.to_thread(
            self.create_text_response,
            input_text,
            instructions,
            model,
        )

    async def create_multimodal_response_async(
        self,
        input_items: list[dict[str, Any]],
        text_format: dict[str, Any] | None = None,
        instructions: str | None = None,
        model: str | None = None,
    ) -> OpenAITextResult:
        """Async convenience wrapper for a prepared multimodal request."""
        return await asyncio.to_thread(
            self.create_multimodal_response,
            input_items,
            text_format,
            instructions,
            model,
        )

    @staticmethod
    def _extract_output_text(response: Any) -> str | None:
        for item in getattr(response, "output", []) or []:
            if getattr(item, "type", None) != "message":
                continue
            content = getattr(item, "content", []) or []
            texts = [
                getattr(part, "text")
                for part in content
                if getattr(part, "type", None) == "output_text"
                and isinstance(getattr(part, "text", None), str)
            ]
            if texts:
                return "".join(texts)
        return None

    @staticmethod
    def _extract_usage(
        response: Any,
        model: str,
        duration_seconds: float,
    ) -> OpenAIUsageMetadata:
        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "input_tokens", None) if usage is not None else None
        output_tokens = getattr(usage, "output_tokens", None) if usage is not None else None
        total_tokens = getattr(usage, "total_tokens", None) if usage is not None else None

        input_details = getattr(usage, "input_tokens_details", None) if usage is not None else None
        output_details = getattr(usage, "output_tokens_details", None) if usage is not None else None

        cached_tokens = getattr(input_details, "cached_tokens", None) if input_details is not None else None
        reasoning_tokens = getattr(output_details, "reasoning_tokens", None) if output_details is not None else None

        raw_usage = None
        if usage is not None:
            model_dump = getattr(usage, "model_dump", None)
            if callable(model_dump):
                raw_usage = model_dump()

        return OpenAIUsageMetadata(
            model=str(getattr(response, "model", None) or model),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            input_cached_tokens=cached_tokens,
            output_reasoning_tokens=reasoning_tokens,
            duration_seconds=duration_seconds,
            request_id=getattr(response, "id", None),
            raw_usage=raw_usage,
        )
