import pytest

from src.reporting.daily_report import build_daily_operator_report
from src.reporting.metrics import HypothesisMetric


def _rows() -> list[HypothesisMetric]:
    return [
        HypothesisMetric("h1", robustness=0.9, score=0.9, decision="promote", edge=0.02, reason="strong"),
        HypothesisMetric("h2", robustness=0.5, score=0.6, decision="reject", edge=0.20, reason="weak"),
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
