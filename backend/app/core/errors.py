"""Centralised exception handling for the FastAPI application.

Provides a standard JSON error envelope and handlers for domain exceptions,
HTTP exceptions, request-validation errors, and unhandled exceptions.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.exceptions import (
    DomainException,
    NotFoundError,
    ConflictError,
    PayloadTooLargeError,
    TranscriptionError,
    FrameExtractionError,
    FrameSelectionError,
    OCRProcessingError,
    EvidenceAlignmentError,
    AIEvidenceOptimizationError,
    OpenAIAuthenticationError,
    OpenAIRateLimitError,
    OpenAITimeoutError,
    OpenAITemporaryError,
    OpenAIInvalidRequestError,
    OpenAIServiceError,
    ImageResolverError,
    ValidationError as DomainValidationError,
)

logger = logging.getLogger(__name__)


# ── Error response envelope ─────────────────────────────────────────────────

def _error_response(
    status_code: int,
    error_type: str,
    message: str,
    details: Any = None,
) -> JSONResponse:
    """Build a consistent error JSON response."""
    body: dict[str, Any] = {
        "error": {
            "type": error_type,
            "message": message,
        }
    }
    if details is not None:
        body["error"]["details"] = details
    return JSONResponse(status_code=status_code, content=body)


# ── Exception handlers ──────────────────────────────────────────────────────

async def _handle_domain_exception(
    request: Request,
    exc: DomainException,
) -> JSONResponse:
    """Map domain exceptions to the appropriate HTTP status code."""
    if isinstance(exc, NotFoundError):
        status = 404
    elif isinstance(exc, ConflictError):
        status = 409
    elif isinstance(exc, PayloadTooLargeError):
        status = 413
    elif isinstance(exc, DomainValidationError):
        status = 422
    elif isinstance(exc, TranscriptionError):
        status = 422
    elif isinstance(exc, FrameExtractionError):
        status = 422
    elif isinstance(exc, FrameSelectionError):
        status = 422
    elif isinstance(exc, OCRProcessingError):
        status = 422
    elif isinstance(exc, EvidenceAlignmentError):
        status = 422
    elif isinstance(exc, AIEvidenceOptimizationError):
        status = 422
    elif isinstance(exc, OpenAIAuthenticationError):
        status = 401
    elif isinstance(exc, OpenAIRateLimitError):
        status = 429
    elif isinstance(exc, OpenAITimeoutError):
        status = 504
    elif isinstance(exc, OpenAITemporaryError):
        status = 502
    elif isinstance(exc, OpenAIInvalidRequestError):
        status = 422
    elif isinstance(exc, ImageResolverError):
        status = 422
    elif isinstance(exc, OpenAIServiceError):
        status = 502
    else:
        status = 400

    logger.warning("Domain error on %s %s: %s", request.method, request.url.path, exc)
    return _error_response(
        status_code=status,
        error_type=type(exc).__name__,
        message=str(exc),
    )


async def _handle_http_exception(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    logger.warning(
        "HTTP %s on %s %s: %s",
        exc.status_code,
        request.method,
        request.url.path,
        exc.detail,
    )
    return _error_response(
        status_code=exc.status_code,
        error_type="HTTPException",
        message=str(exc.detail),
    )


async def _handle_validation_error(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    logger.info("Validation error on %s %s", request.method, request.url.path)
    return _error_response(
        status_code=422,
        error_type="ValidationError",
        message="Request validation failed.",
        details=exc.errors(),
    )


async def _handle_unhandled_exception(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.exception(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
    )
    return _error_response(
        status_code=500,
        error_type="InternalServerError",
        message="An unexpected error occurred.",
    )


# ── Registration ─────────────────────────────────────────────────────────────

def register_exception_handlers(app: FastAPI) -> None:
    """Attach all exception handlers to the FastAPI application instance."""
    app.add_exception_handler(DomainException, _handle_domain_exception)  # type: ignore[arg-type]
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _handle_validation_error)  # type: ignore[arg-type]
    app.add_exception_handler(Exception, _handle_unhandled_exception)  # type: ignore[arg-type]
