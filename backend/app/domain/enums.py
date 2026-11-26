"""Domain status and stage enumerations.

Values are aligned with the system design document (sections 9.1 and 9.2).
"""

from __future__ import annotations

from enum import Enum


class JobStatus(str, Enum):
    """Top-level status for a processing job."""

    QUEUED = "QUEUED"
    PREFLIGHT = "PREFLIGHT"
    EXTRACTING_AUDIO = "EXTRACTING_AUDIO"
    SCANNING_VIDEO = "SCANNING_VIDEO"
    TRANSCRIBING = "TRANSCRIBING"
    OCR_INDEXING = "OCR_INDEXING"
    ALIGNING = "ALIGNING"
    SEGMENT_ANALYSIS = "SEGMENT_ANALYSIS"
    LECTURE_SYNTHESIS = "LECTURE_SYNTHESIS"
    DIAGRAM_GENERATION = "DIAGRAM_GENERATION"
    EXPORTING = "EXPORTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    PAUSED = "PAUSED"
    NEEDS_ATTENTION = "NEEDS_ATTENTION"


class StageStatus(str, Enum):
    """Status for an individual processing stage run."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"
