from src.semantics.dspy_cache import InMemoryDSPyCache
from src.semantics.dspy_pipeline import DSPySemanticPipeline


class _FakeModules:
    def canonicalize_claim(self, **_: object):
        return {
            "canonical_claim_id": "claim-cpi-apr-2026",
            "subject": "us cpi",
            "comparator": "gt",
            "threshold": "3%",
            "time_scope": "2026-04",
            "resolution_authority": "Official BLS CPI release",
            "confidence": 0.82,
            "notes": ["optimized_prompt"],
        }

    def assess_resolution_ambiguity(self, **_: object):
        return {
            "risk_score": 0.21,
            "risk_level": "low",
            "flags": [],
            "blocked": False,
            "notes": ["shadow_only"],
        }

    def classify_claim_relation(self, **_: object):
        return {
            "relation_type": "exact_equivalent",
            "confidence": 0.91,
            "reasons": ["semantic_match"],
        }


def test_dspy_semantic_pipeline_uses_injected_modules_and_caches_by_rules_hash() -> None:
    cache = InMemoryDSPyCache()
    pipeline = DSPySemanticPipeline(enabled=True, cache=cache, module_builder=lambda: _FakeModules())

    first = pipeline.canonicalize_claim(
        question="Will CPI exceed 3% in April 2026?",
        rules_text="Resolves according to the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="hash-cpi",
    )
    second = pipeline.canonicalize_claim(
        question="Will CPI exceed 3% in April 2026?",
        rules_text="Resolves according to the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="hash-cpi",
    )

    assert first.provider == "dspy"
    assert first.canonical_claim_id == "claim-cpi-apr-2026"
    assert first.source_type == "official"
    assert second.provider == "cache"
    assert second.canonical_claim_id == first.canonical_claim_id


def test_dspy_semantic_pipeline_relation_path_uses_injected_modules() -> None:
    pipeline = DSPySemanticPipeline(enabled=True, cache=InMemoryDSPyCache(), module_builder=lambda: _FakeModules())

    left = pipeline.canonicalize_claim(
        question="Will CPI exceed 3% in April 2026?",
        rules_text="Resolves according to the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="hash-left",
    )
    right = pipeline.canonicalize_claim(
        question="Will April 2026 CPI be above 3 percent?",
        rules_text="Resolution uses the official BLS CPI release.",
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        rules_hash="hash-right",
    )

    relation = pipeline.classify_claim_relation(left=left, right=right)

    assert relation.provider == "dspy"
    assert relation.relation_type == "exact_equivalent"
    assert relation.confidence == 0.91
    assert relation.reasons == ("semantic_match",)
