"""Domain-level exceptions.

These are business-logic errors raised by services and domain code.  The
centralised error handler in ``app.core.errors`` maps them to HTTP responses.
"""

from __future__ import annotations


class DomainException(Exception):
    """Base class for all domain exceptions."""


class NotFoundError(DomainException):
    """Raised when a requested entity does not exist."""


class ConflictError(DomainException):
    """Raised when an operation conflicts with existing state."""


class ValidationError(DomainException):
    """Raised when a domain-level validation rule is violated."""


class PayloadTooLargeError(DomainException):
    """Raised when an uploaded payload exceeds the configured size limit."""


class TranscriptionError(DomainException):
    """Raised when local transcription cannot complete."""


class FrameExtractionError(DomainException):
    """Raised when local frame extraction cannot complete."""


class FrameSelectionError(DomainException):
    """Raised when intelligent frame selection cannot complete."""


class OCRProcessingError(DomainException):
    """Raised when local OCR processing cannot complete."""


class EvidenceAlignmentError(DomainException):
    """Raised when evidence alignment or chunk generation cannot complete."""


class AIEvidenceOptimizationError(DomainException):
    """Raised when deterministic AI evidence optimization cannot complete."""


class ImageResolverError(DomainException):
    """Raised for fatal image resolver configuration or input errors."""


class OpenAIServiceError(DomainException):
    """Raised when the OpenAI provider foundation cannot complete safely."""


class OpenAIAuthenticationError(OpenAIServiceError):
    """Raised for missing or invalid OpenAI credentials."""


class OpenAIRateLimitError(OpenAIServiceError):
    """Raised when OpenAI rate limits a request."""


class OpenAITimeoutError(OpenAIServiceError):
    """Raised when an OpenAI request times out."""


class OpenAITemporaryError(OpenAIServiceError):
    """Raised for transient OpenAI service failures."""


class OpenAIInvalidRequestError(OpenAIServiceError):
    """Raised for permanent invalid request or model errors."""
