from __future__ import annotations

from dataclasses import dataclass
from typing import Any

try:  # pragma: no cover - import availability is environment dependent.
    import dspy as _dspy  # type: ignore
except Exception:  # pragma: no cover - fail closed when dependency missing.
    _dspy = None


class DSPyUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class SignatureBundle:
    CanonicalizeClaim: type[Any]
    AssessResolutionAmbiguity: type[Any]
    ClassifyClaimRelation: type[Any]


def dspy_available() -> bool:
    return _dspy is not None


def get_dspy_module() -> Any:
    if _dspy is None:
        raise DSPyUnavailableError("dspy is not installed")
    return _dspy


def build_signature_bundle(dspy_module: Any | None = None) -> SignatureBundle:
    module = dspy_module or get_dspy_module()

    class CanonicalizeClaim(module.Signature):
        """Canonicalize a prediction-market claim into structured payoff fields."""

        question = module.InputField()
        rules_text = module.InputField()
        resolution_source = module.InputField()
        end_date = module.InputField()
        canonical_claim_id = module.OutputField(desc="stable semantic claim identifier")
        subject = module.OutputField(desc="normalized claim subject")
        comparator = module.OutputField(desc="gt|gte|lt|lte|eq|unknown")
        threshold = module.OutputField(desc="numeric or textual threshold, or empty")
        time_scope = module.OutputField(desc="time window or cutoff")
        resolution_authority = module.OutputField(desc="official authority/source")
        confidence = module.OutputField(desc="0 to 1 confidence score")
        notes = module.OutputField(desc="comma-separated notes")

    class AssessResolutionAmbiguity(module.Signature):
        """Assess ambiguity and resolution risk from market text and source rules."""

        question = module.InputField()
        rules_text = module.InputField()
        resolution_source = module.InputField()
        end_date = module.InputField()
        risk_score = module.OutputField(desc="0 to 1 ambiguity risk score")
        risk_level = module.OutputField(desc="low|medium|high|blocked")
        flags = module.OutputField(desc="comma-separated ambiguity flags")
        blocked = module.OutputField(desc="true if should be blocked conservatively")
        notes = module.OutputField(desc="comma-separated notes")

    class ClassifyClaimRelation(module.Signature):
        """Classify semantic relation between two prediction-market claims."""

        left_claim = module.InputField(desc="left canonical claim summary")
        right_claim = module.InputField(desc="right canonical claim summary")
        relation_type = module.OutputField(
            desc="exact_equivalent|near_equivalent|subset|superset|complementary|threshold_ladder|timeframe_ladder|unrelated"
        )
        confidence = module.OutputField(desc="0 to 1 confidence score")
        reasons = module.OutputField(desc="comma-separated reasons")

    return SignatureBundle(
        CanonicalizeClaim=CanonicalizeClaim,
        AssessResolutionAmbiguity=AssessResolutionAmbiguity,
        ClassifyClaimRelation=ClassifyClaimRelation,
    )
