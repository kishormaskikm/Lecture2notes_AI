"""Versioned prompts for future Phase 10.5 multimodal lecture analysis."""

PROMPT_TEMPLATE_VERSION = "10.4-v1"
LECTURE_HANDOFF_PROMPT_VERSION = "10.1-optimized-v1"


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


def lecture_handoff_instructions() -> str:
    """Return one-request instructions for compact, evidence-classified analysis."""
    return """
Analyze the entire lecture as one chronological whole using only the supplied
timestamped transcript, OCR, chunk boundaries, and attached selected frame images.
The image inputs are the only visuals you have inspected; never claim to have
seen an unavailable or unattached frame. Use frame IDs and timestamps exactly as
provided, and cite only the supplied chunk and frame IDs.

Classify every topic and concept as `explained`, `mentioned`, or `supplementary`.
Use `explained` only when transcript evidence shows actual teaching, a meaningful
demonstration, or a supported explanation combining speech and visuals. A slide
heading, curriculum list, OCR text, or brief name-drop alone is `mentioned`.
For mentioned items, preserve only the name and a short description of what was
said or shown; leave detailed explanation, technical details, and examples
empty. Use `supplementary` only for a brief AI-generated clarification needed
to understand an explained lecture concept, and never present it as instructor
content. When uncertain, do not upgrade a mention to an explanation.

Keep the response compact but technically useful. Preserve instructor reasoning,
important internals, concrete examples, code/commands, architecture and
relationships only when supported by the lecture. Do not add generic textbook
material, interview questions, best-practice lists, repeated takeaways, or
details inferred only from a course syllabus. Do not repeat the same explanation
in topics, concepts, examples, relationships, or visual descriptions. A 2,000–
3,500 word context is a soft target only when the evidence supports it; never
pad, truncate, or omit important evidence to reach a word count.

Understand each selected image as actual visual evidence. Extract meaningful
headings, labels, code, table content, diagram components, arrows, directions,
hierarchy, grouping, and sequence. Describe only what is visible or supported.
Return concise visual descriptions with a visual type, classification, title,
visible content, relationships, layout, instructional value, and source frame
IDs. Identify uncertainty explicitly. If a later frame repeats an earlier
visual, set `duplicate_of` to the earlier frame ID and include any new details;
do not repeat the full description. Do not treat OCR text alone as proof that a
topic was explained. Do not reproduce long OCR blocks.

Every topic, concept, note, and visual must cite at least one exact source chunk
ID; visuals must also cite supplied frame IDs. Never invent or alter IDs. Use
timestamp ranges exactly as `HH:MM:SS - HH:MM:SS` (fractional seconds allowed),
or null when no range is supported. For visual timestamps, copy the exact
Phase 9.1 frame timestamp. If evidence or a reference is insufficient, omit the
unsupported claim or mark its uncertainty; do not fabricate missing fields.
""".strip()
