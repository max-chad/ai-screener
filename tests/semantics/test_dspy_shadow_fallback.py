from src.semantics.dspy_cache import InMemoryDSPyCache
from src.semantics.dspy_pipeline import DSPySemanticPipeline


def test_dspy_semantic_pipeline_falls_back_when_disabled() -> None:
    pipeline = DSPySemanticPipeline(enabled=False, cache=InMemoryDSPyCache())

    result = pipeline.assess_resolution_ambiguity(
        question="Will candidate X win?",
        rules_text="",
        resolution_source="",
        end_date="",
        rules_hash="hash-disabled",
    )

    assert result.provider == "fallback"
    assert result.blocked is True
    assert "rules_missing" in result.flags
    assert result.source_type == "missing"


def test_dspy_semantic_pipeline_falls_back_when_dspy_is_unavailable() -> None:
    pipeline = DSPySemanticPipeline(enabled=True, cache=InMemoryDSPyCache(), dspy_available=False)

    result = pipeline.canonicalize_claim(
        question="Will CPI exceed 3% in April 2026?",
        rules_text="Resolves according to the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="hash-unavailable",
    )

    assert result.provider == "fallback"
    assert result.rules_hash == "hash-unavailable"
    assert result.source_type == "official"
    assert result.canonical_claim_id


def test_dspy_semantic_pipeline_relation_fallback_detects_exact_equivalent_for_same_claim_hash() -> None:
    pipeline = DSPySemanticPipeline(enabled=False, cache=InMemoryDSPyCache())

    left = pipeline.canonicalize_claim(
        question="Will CPI exceed 3% in April 2026?",
        rules_text="Resolves according to the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="same-hash",
    )
    right = pipeline.canonicalize_claim(
        question="Will CPI exceed 3% in April 2026?",
        rules_text="Resolves according to the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="same-hash",
    )

    relation = pipeline.classify_claim_relation(left=left, right=right)

    assert relation.provider == "fallback"
    assert relation.relation_type == "exact_equivalent"
    assert relation.confidence >= 0.8
