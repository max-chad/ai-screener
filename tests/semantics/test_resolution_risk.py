from src.semantics.resolution_risk import assess_resolution_risk


def test_assess_resolution_risk_marks_missing_rules_and_source_as_blocked() -> None:
    result = assess_resolution_risk(
        question="Will candidate X win?",
        rules_text="",
        resolution_source="",
        end_date="",
    )

    assert result.blocked is True
    assert result.level == "blocked"
    assert "rules_missing" in result.flags
    assert "resolution_source_missing" in result.flags
    assert result.score >= 0.7


def test_assess_resolution_risk_leaves_well_specified_market_low_risk() -> None:
    result = assess_resolution_risk(
        question="Will US CPI exceed 3.0% in April 2026?",
        rules_text=(
            "This market resolves YES if the official BLS CPI release for April 2026 "
            "shows headline CPI above 3.0%."
        ),
        resolution_source="US Bureau of Labor Statistics CPI release",
        end_date="2026-05-13T12:30:00Z",
    )

    assert result.blocked is False
    assert result.level == "low"
    assert result.flags == ()
    assert result.score <= 0.1


def test_assess_resolution_risk_escalates_on_title_rules_divergence() -> None:
    result = assess_resolution_risk(
        question="Will the Fed cut rates in June 2026?",
        rules_text=(
            "This market resolves YES if the Federal Reserve leaves rates unchanged "
            "after the July 2026 FOMC meeting."
        ),
        resolution_source="Federal Reserve statement",
        end_date="2026-07-29T18:00:00Z",
    )

    assert result.blocked is True
    assert "title_rules_action_mismatch" in result.flags
    assert "title_rules_timeframe_mismatch" in result.flags
    assert result.score >= 0.6
