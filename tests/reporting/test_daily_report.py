import pytest

from src.reporting.daily_report import build_daily_operator_report
from src.storage import DecisionJournalEntry
from src.reporting.metrics import HypothesisMetric


def _rows() -> list[HypothesisMetric]:
    return [
        HypothesisMetric("h1", robustness=0.9, score=0.9, decision="promote", edge=0.02, reason="strong"),
        HypothesisMetric("h2", robustness=0.5, score=0.6, decision="reject", edge=0.20, reason="weak"),
    ]


def _journal_entries() -> list[DecisionJournalEntry]:
    return [
        DecisionJournalEntry(1, "h1", "m1", "reject", "edge_drift_high", 0.6, 0.4, "monitor", False),
        DecisionJournalEntry(2, "h2", "m1", "monitor", "edge_drift_high", 0.7, 0.5, "monitor", False),
        DecisionJournalEntry(3, "h3", "m1", "promote", "ok", 0.85, 0.8, "ok", True),
        DecisionJournalEntry(4, "h4", "m2", "promote", "ok", 0.9, 0.85, "ok", True),
    ]


def test_daily_report_ranking_explainability_alerts() -> None:
    report = build_daily_operator_report(_rows(), top_n=2, edge_decay_threshold=0.05)
    payload = report.to_dict()
    assert payload["top_hypotheses"][0]["hypothesis_id"] == "h1"
    assert "promoted because" in payload["top_hypotheses"][0]["why"]
    assert len(payload["alerts"]) == 1


def test_daily_report_validations() -> None:
    with pytest.raises(ValueError):
        build_daily_operator_report(_rows(), top_n=0)
    with pytest.raises(ValueError):
        build_daily_operator_report(_rows(), edge_decay_threshold=2)


def test_unknown_decision_fails_fast() -> None:
    bad = [HypothesisMetric("h3", robustness=0.1, score=0.1, decision="monitor", edge=0.1, reason="ok")]
    report = build_daily_operator_report(bad)
    assert report.to_dict()["top_hypotheses"][0]["decision"] == "monitor"


def test_risk_adjusted_score_penalizes_uncertainty_and_drawdown() -> None:
    rows = [
        HypothesisMetric(
            "h-low-risk",
            robustness=0.7,
            score=0.8,
            decision="promote",
            edge=0.18,
            reason="stable edge",
            uncertainty=0.05,
            max_drawdown=0.04,
            market_id="m1",
        ),
        HypothesisMetric(
            "h-high-risk",
            robustness=0.85,
            score=0.9,
            decision="promote",
            edge=0.24,
            reason="high edge but unstable",
            uncertainty=0.35,
            max_drawdown=0.25,
            market_id="m2",
        ),
    ]

    report = build_daily_operator_report(rows, top_n=2)
    payload = report.to_dict()

    assert payload["top_hypotheses"][0]["hypothesis_id"] == "h-low-risk"
    assert payload["top_hypotheses"][0]["risk_adjusted_score"] > payload["top_hypotheses"][1]["risk_adjusted_score"]


def test_daily_report_includes_current_vs_previous_comparison_when_journal_provided() -> None:
    report = build_daily_operator_report(
        _rows(),
        decision_journal_entries=_journal_entries(),
        current_cycles=(3, 4),
        previous_cycles=(1, 2),
    )
    payload = report.to_dict()

    assert payload["window_comparison"] is not None
    assert payload["window_comparison"]["promote_rate_delta"] > 0
    assert payload["window_comparison"]["mean_adjusted_score_delta"] > 0


def test_daily_report_includes_degradation_trigger_summary() -> None:
    journal = _journal_entries() + [
        DecisionJournalEntry(5, "h5", "m3", "reject", "drawdown_limit,edge_drift_high", 0.4, 0.2, "monitor", False),
        DecisionJournalEntry(6, "h6", "m4", "reject", "drawdown_limit", 0.3, 0.1, "monitor", False),
    ]
    report = build_daily_operator_report(
        _rows(),
        decision_journal_entries=journal,
        current_cycles=(5, 6),
        previous_cycles=(3, 4),
    )
    payload = report.to_dict()

    assert payload["degradation_triggers"] is not None
    assert payload["degradation_triggers"][0]["reason"] == "drawdown_limit"
    assert payload["degradation_triggers"][0]["count"] == 2
