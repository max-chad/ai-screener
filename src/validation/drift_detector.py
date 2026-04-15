from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class DriftInputs:
    baseline_edge_bps: float
    realized_edge_bps: float
    baseline_fill_rate: float
    realized_fill_rate: float
    baseline_volatility: float
    realized_volatility: float


@dataclass(slots=True, frozen=True)
class DriftDecision:
    drift_score: float
    confidence_multiplier: float
    reasons: tuple[str, ...]


def _safe_ratio_change(baseline: float, observed: float) -> float:
    if baseline <= 0:
        return 0.0
    return min(1.0, abs(observed - baseline) / baseline)


def evaluate_online_drift(inputs: DriftInputs) -> DriftDecision:
    edge_drift = _safe_ratio_change(inputs.baseline_edge_bps, inputs.realized_edge_bps)
    fill_drift = _safe_ratio_change(inputs.baseline_fill_rate, inputs.realized_fill_rate)
    vol_drift = _safe_ratio_change(inputs.baseline_volatility, inputs.realized_volatility)
    drift_score = max(0.0, min(1.0, (edge_drift + fill_drift + vol_drift) / 3.0))

    reasons: list[str] = []
    if edge_drift >= 0.5:
        reasons.append("edge_drift_high")
    if fill_drift >= 0.5:
        reasons.append("fill_drift_high")
    if vol_drift >= 0.5:
        reasons.append("vol_drift_high")

    if drift_score >= 0.7:
        confidence_multiplier = 0.35
    elif drift_score >= 0.4:
        confidence_multiplier = 0.7
    else:
        confidence_multiplier = 1.0

    return DriftDecision(
        drift_score=drift_score,
        confidence_multiplier=confidence_multiplier,
        reasons=tuple(reasons),
    )
