from __future__ import annotations

from src.validation.drift_detector import DriftInputs, evaluate_online_drift


def test_drift_detector_throttles_confidence_on_severe_drift() -> None:
    decision = evaluate_online_drift(
        DriftInputs(
            baseline_edge_bps=20.0,
            realized_edge_bps=2.0,
            baseline_fill_rate=0.8,
            realized_fill_rate=0.2,
            baseline_volatility=0.3,
            realized_volatility=1.0,
        )
    )

    assert decision.drift_score >= 0.7
    assert decision.confidence_multiplier <= 0.35
    assert decision.reasons


def test_drift_detector_keeps_full_confidence_when_stable() -> None:
    decision = evaluate_online_drift(
        DriftInputs(
            baseline_edge_bps=20.0,
            realized_edge_bps=19.0,
            baseline_fill_rate=0.8,
            realized_fill_rate=0.79,
            baseline_volatility=0.3,
            realized_volatility=0.31,
        )
    )

    assert decision.drift_score < 0.2
    assert decision.confidence_multiplier == 1.0
    assert decision.reasons == ()
