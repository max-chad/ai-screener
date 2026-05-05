from src.signals.features import MarketFeature
from src.strategies.semantic_risk_monitor import generate_semantic_risk_monitor_rows


def test_generate_semantic_risk_monitor_rows_emits_resolution_and_divergence_rows() -> None:
    rows = generate_semantic_risk_monitor_rows(
        [
            MarketFeature(
                market_id="m-resolution",
                token_id="tok-resolution",
                question="Will CPI exceed 3% in April 2026?",
                rules_text="Clarifications may be issued and revised data may be used.",
                source_type="official",
                clarification_seen=True,
                revised_data_sensitive=True,
                late_resolution_source_exposure=True,
                semantic_ambiguity_score=0.1,
                semantic_ambiguity_flags=("shadow_safe",),
                reference_price=0.51,
                spread_bps=18.0,
                volume=5000.0,
                liquidity_score=0.71,
            ),
            MarketFeature(
                market_id="m-divergence",
                token_id="tok-divergence",
                question="Will CPI exceed 3% in April 2026?",
                rules_text="This market resolves YES if April 2026 CPI is below 3% according to the official BLS release.",
                reference_price=0.48,
                spread_bps=22.0,
                volume=4700.0,
                liquidity_score=0.69,
            ),
        ]
    )

    by_id = {row["id"]: row for row in rows}

    resolution_row = by_id["semantic_resolution_risk_monitor:m-resolution"]
    divergence_row = by_id["semantic_title_rules_divergence_monitor:m-divergence"]

    assert resolution_row["monitor_only"] is True
    assert resolution_row["trade_side"] == ""
    assert resolution_row["semantic_risk_type"] == "resolution_risk"
    assert resolution_row["semantic_risk_score"] == 0.55
    assert resolution_row["semantic_risk_level"] == "high"
    assert resolution_row["semantic_risk_flags"] == [
        "clarification_seen",
        "late_resolution_source_exposure",
        "revised_data_sensitive",
        "shadow_safe",
    ]

    assert divergence_row["monitor_only"] is True
    assert divergence_row["semantic_risk_type"] == "title_rules_divergence"
    assert divergence_row["semantic_risk_score"] == 0.9
    assert divergence_row["semantic_risk_flags"] == ["comparator_conflict"]


def test_generate_semantic_risk_monitor_rows_scopes_token_outcome_ids() -> None:
    rows = generate_semantic_risk_monitor_rows(
        [
            MarketFeature(
                market_id="m-outcome-risk",
                token_id="tok-yes",
                outcome="Yes",
                outcome_index=0,
                outcome_side="yes",
                question="Will CPI exceed 3% in April 2026?",
                rules_text="Clarifications may be issued and revised data may be used.",
                source_type="official",
                clarification_seen=True,
                revised_data_sensitive=True,
                late_resolution_source_exposure=True,
            ),
            MarketFeature(
                market_id="m-outcome-risk",
                token_id="tok-no",
                outcome="No",
                outcome_index=1,
                outcome_side="no",
                question="Will CPI exceed 3% in April 2026?",
                rules_text="Clarifications may be issued and revised data may be used.",
                source_type="official",
                clarification_seen=True,
                revised_data_sensitive=True,
                late_resolution_source_exposure=True,
            ),
        ]
    )

    resolution_rows = [row for row in rows if row["family"] == "semantic_resolution_risk_monitor"]
    assert {row["id"] for row in resolution_rows} == {
        "semantic_resolution_risk_monitor:m-outcome-risk:tok-yes",
        "semantic_resolution_risk_monitor:m-outcome-risk:tok-no",
    }
    assert {row["outcome_side"] for row in resolution_rows} == {"yes", "no"}
