from src.semantics.resolution_risk import assess_resolution_risk
from src.signals.features import MarketFeature


def test_assess_resolution_risk_accumulates_rules_snapshot_and_ambiguity_flags() -> None:
    signal = assess_resolution_risk(
        MarketFeature(
            market_id="m-risk",
            source_type="official",
            clarification_seen=True,
            revised_data_sensitive=True,
            late_resolution_source_exposure=True,
            semantic_ambiguity_score=0.1,
            semantic_ambiguity_level="low",
            semantic_ambiguity_flags=("shadow_safe",),
            semantic_ambiguity_blocked=False,
        )
    )

    assert signal.risk_score == 0.55
    assert signal.risk_level == "high"
    assert signal.flags == (
        "clarification_seen",
        "late_resolution_source_exposure",
        "revised_data_sensitive",
        "shadow_safe",
    )


def test_assess_resolution_risk_fail_closes_when_semantic_ambiguity_is_blocked() -> None:
    signal = assess_resolution_risk(
        MarketFeature(
            market_id="m-blocked",
            source_type="missing",
            semantic_ambiguity_score=0.82,
            semantic_ambiguity_level="blocked",
            semantic_ambiguity_flags=("rules_missing",),
            semantic_ambiguity_blocked=True,
        )
    )

    assert signal.risk_score == 1.0
    assert signal.risk_level == "blocked"
    assert signal.flags == ("rules_missing", "semantic_ambiguity_blocked", "source_type_missing")
