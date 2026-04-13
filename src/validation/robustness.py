from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class RobustnessDecision:
    accepted: bool
    reason: str


def evaluate_robustness(trades, metrics, min_samples: int = 5) -> RobustnessDecision:
    if len(trades) < min_samples:
        return RobustnessDecision(False, "insufficient_sample_size")
    regime_values = list(metrics.stability_by_regime.values())
    if regime_values:
        spread = max(regime_values) - min(regime_values)
        if spread > 1.0:
            return RobustnessDecision(False, "regime_instability")
    return RobustnessDecision(True, "accepted")
