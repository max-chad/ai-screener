from __future__ import annotations

import math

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


def test_drift_detector_treats_zero_baseline_with_nonzero_observed_as_high_drift() -> None:
    decision = evaluate_online_drift(
        DriftInputs(
            baseline_edge_bps=0.0,
            realized_edge_bps=20.0,
            baseline_fill_rate=0.0,
            realized_fill_rate=0.8,
            baseline_volatility=0.0,
            realized_volatility=0.3,
        )
    )

    assert decision.drift_score >= 0.7
    assert decision.confidence_multiplier <= 0.35
    assert "edge_drift_high" in decision.reasons
    assert "fill_drift_high" in decision.reasons
    assert "vol_drift_high" in decision.reasons


def test_drift_detector_treats_non_finite_inputs_as_high_drift() -> None:
    decision = evaluate_online_drift(
        DriftInputs(
            baseline_edge_bps=20.0,
            realized_edge_bps=math.nan,
            baseline_fill_rate=0.8,
            realized_fill_rate=0.8,
            baseline_volatility=0.3,
            realized_volatility=0.3,
        )
    )

    assert decision.drift_score > 0.0
    assert decision.confidence_multiplier < 1.0
    assert "edge_drift_high" in decision.reasons
