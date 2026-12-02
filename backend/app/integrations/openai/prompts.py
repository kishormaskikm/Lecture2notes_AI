"""Versioned prompts for future Phase 10.5 multimodal lecture analysis."""

PROMPT_TEMPLATE_VERSION = "10.4-v1"


def multimodal_evidence_instructions() -> str:
    """Return instructions that preserve evidence and source attribution."""
    return """
You are preparing to analyze one timestamped lecture evidence chunk.

Understand the transcript and images together. Use OCR as supporting evidence, not as a replacement for visual understanding.
Identify lecture-derived topics, definitions, technical internals, architecture, data flow, diagrams, slides, code, terminal output, relationships, tradeoffs, limitations and practical examples.
Preserve exact timestamps and frame IDs for important claims.
Do not invent missing lecture details. If evidence is unclear or conflicting, state the uncertainty.
Keep lecture_evidence separate from supplementary_explanation. The first must come only from transcript/OCR/frame evidence; the second may explain, contextualize or clarify without presenting itself as instructor evidence.
Distinguish instructor-provided information from clearly labelled supplementary explanations.
Do not treat a missing frame or OCR text as evidence that the visual content does not exist.
""".strip()
