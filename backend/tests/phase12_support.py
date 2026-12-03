"""Fixture builders for deterministic Phase 12 handoff tests."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.schemas.phase11 import (
    Phase11ArchitectureFlow,
    Phase11BestPractice,
    Phase11Concept,
    Phase11InstructorDiagram,
    Phase11QuestionAnswer,
    Phase11RecommendedDiagram,
    Phase11Relationship,
    Phase11SourceIndexEntry,
    Phase11SourceReference,
    Phase11SupplementaryExplanation,
    Phase11SynthesisArtifact,
    Phase11SynthesisContent,
    Phase11Topic,
    Phase11Tradeoff,
    Phase11Uncertainty,
    Phase11Usage,
    Phase11UseCase,
)

VIDEO_ID = "a" * 32


def build_synthesis(video_id: str = VIDEO_ID) -> Phase11SynthesisArtifact:
    source1 = Phase11SourceReference(
        chunk_id="CHUNK-000001",
        timestamps=["00:00:10.000 - 00:00:20.000"],
        frame_ids=["F-000001"],
    )
    source2 = Phase11SourceReference(
        chunk_id="CHUNK-000002",
        timestamps=["00:00:40.000 - 00:00:50.000"],
        frame_ids=["F-000002"],
    )
    content = Phase11SynthesisContent(
        overview="This lecture explains Redis caching and persistence trade-offs.",
        topic_hierarchy=[
            Phase11Topic(
                title="Caching",
                summary="How an application uses Redis to reduce read latency.",
                order=1,
                source_chunk_ids=["CHUNK-000001"],
            ),
            Phase11Topic(
                title="Persistence",
                summary="How Redis can preserve in-memory data.",
                order=2,
                parent_topic="Caching",
                source_chunk_ids=["CHUNK-000002"],
            ),
        ],
        ordered_outline=["Caching fundamentals", "Redis persistence"],
        concepts=[
            Phase11Concept(
                name="Redis cache",
                definition="An in-memory data structure store used as a cache.",
                detailed_explanation="The application checks the cache before its database.",
                technical_internals=["A cache hit avoids a database read."],
                examples_and_code=['redis.set("course:42", "notes")'],
                use_cases=["Frequently read lecture metadata."],
                tradeoffs_and_limitations=["Cache invalidation must be managed."],
                best_practices=["Use an explicit expiration policy."],
                related_concepts=["Cache invalidation", "Persistence"],
                instructor_evidence=[source1],
                supplementary_explanations=[
                    Phase11SupplementaryExplanation(
                        topic="Cache invalidation",
                        explanation="Invalidation removes stale cached values.",
                        relevance="It keeps cached state aligned with the source of truth.",
                        source_refs=[source1],
                    )
                ],
                source_refs=[source1, source2],
            )
        ],
        architecture_and_data_flows=[
            Phase11ArchitectureFlow(
                title="Cache read flow",
                description="The application checks Redis before querying the database.",
                steps=["Read Redis", "Return on hit", "Read database on miss", "Populate cache"],
                source_refs=[source1],
            )
        ],
        relationships=[
            Phase11Relationship(
                source_concept="Redis cache",
                target_concept="Cache invalidation",
                relationship="Invalidation controls the freshness of cached data.",
                source_refs=[source1],
            )
        ],
        original_instructor_diagrams=[
            Phase11InstructorDiagram(
                title="Application cache flow",
                description="The instructor shows a cache-aside read sequence.",
                components=["Application", "Redis", "Database"],
                labels=["Cache hit", "Cache miss"],
                relationships=["Application reads Redis", "Redis miss leads to database read"],
                flow_direction="Application → Redis → Database on a miss",
                source_refs=[source1],
            )
        ],
        recommended_improved_diagrams=[
            Phase11RecommendedDiagram(
                title="Cache invalidation lifecycle",
                purpose="Clarify cache freshness.",
                description="Show write, invalidation, and subsequent read behavior.",
                rationale="The lifecycle is not fully represented in the original diagram.",
                components=["Writer", "Cache", "Database"],
                relationships=["Write", "Invalidate", "Refill"],
                based_on_sources=[source2],
            )
        ],
        practical_use_cases=[
            Phase11UseCase(
                title="Lecture metadata cache",
                description="Cache frequently requested lecture metadata.",
                source_refs=[source1],
            )
        ],
        tradeoffs_and_limitations=[
            Phase11Tradeoff(
                topic="Caching",
                advantages=["Lower read latency."],
                limitations=["Stale values are possible without invalidation."],
                source_refs=[source1],
            )
        ],
        best_practices=[
            Phase11BestPractice(
                practice="Set an expiration policy.",
                rationale="Bounds how long a stale value can remain.",
                source_refs=[source1],
            )
        ],
        key_takeaways=["A cache hit avoids a database read."],
        interview_questions_and_answers=[
            Phase11QuestionAnswer(
                question="What is a cache miss?",
                answer="The requested value is not present in the cache.",
                supplementary=True,
                source_refs=[source1],
            )
        ],
        revision_questions=["How does cache-aside handle a miss?"],
        source_index=[
            Phase11SourceIndexEntry(
                chunk_id="CHUNK-000001",
                time_range="00:00:00.000 - 00:00:30.000",
                topics=["Caching"],
                frame_ids=["F-000001"],
            ),
            Phase11SourceIndexEntry(
                chunk_id="CHUNK-000002",
                time_range="00:00:30.000 - 00:01:00.000",
                topics=["Persistence"],
                frame_ids=["F-000002"],
            ),
        ],
        uncertainties_and_evidence_gaps=[
            Phase11Uncertainty(
                category="uncertainty",
                description="The lecture does not specify a particular eviction policy.",
                source_refs=[source2],
            ),
            Phase11Uncertainty(
                category="contradiction",
                description="Two portions describe persistence timing differently.",
                source_refs=[source1, source2],
            ),
        ],
        supplementary_explanations=[
            Phase11SupplementaryExplanation(
                topic="Cache-aside",
                explanation="The application populates the cache after a cache miss.",
                relevance="This supplements the instructor's high-level flow description.",
                source_refs=[source1],
            ),
            Phase11SupplementaryExplanation(
                topic="Eviction policy",
                explanation="An eviction policy selects cached entries to remove.",
                relevance="This explains a related cache management mechanism.",
                source_refs=[source2],
            ),
        ],
    )
    return Phase11SynthesisArtifact(
        video_id=video_id,
        generation=3,
        generated_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        status="completed",
        evidence_completeness="complete",
        source_chunk_ids=["CHUNK-000001", "CHUNK-000002"],
        usage=Phase11Usage(
            model="test-model",
            api_requests=1,
            input_tokens=100,
            output_tokens=80,
            total_tokens=180,
            estimated_input_tokens=110,
            duration_seconds=1.2,
        ),
        content=content,
    )


def persist_synthesis(upload_directory: Path, video_id: str = VIDEO_ID) -> Path:
    artifact = build_synthesis(video_id)
    directory = upload_directory / video_id / "phase11_synthesis"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "lecture_synthesis.json").write_text(
        artifact.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return directory
