from __future__ import annotations

from dataclasses import dataclass

from src.agents.validation_agent import ValidationDecision


@dataclass(slots=True, frozen=True)
class HypothesisMetric:
    hypothesis_id: str
    robustness: float
    score: float
    decision: ValidationDecision
    edge: float
    reason: str
    uncertainty: float = 0.0
    max_drawdown: float = 0.0
    market_id: str = ""


@dataclass(slots=True, frozen=True)
class EdgeDecayAlert:
    hypothesis_id: str
    edge: float
    threshold: float


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def risk_adjusted_score(metric: HypothesisMetric) -> float:
    expected_value = max(0.0, metric.edge) * _clamp01(metric.score)
    uncertainty_penalty = _clamp01(metric.uncertainty)
    drawdown_penalty = _clamp01(metric.max_drawdown)
    robustness_boost = _clamp01(metric.robustness)
    decision_multiplier = {"promote": 1.0, "monitor": 0.6, "reject": 0.1}[metric.decision]
    return (
        expected_value
        * (1.0 - uncertainty_penalty)
        * (1.0 - drawdown_penalty)
        * (0.5 + 0.5 * robustness_boost)
        * decision_multiplier
    )


def rank_hypotheses_by_robustness(metrics: list[HypothesisMetric]) -> list[HypothesisMetric]:
    return sorted(metrics, key=lambda m: (-risk_adjusted_score(m), -m.robustness, -m.score, m.hypothesis_id))


def detect_edge_decay_alerts(metrics: list[HypothesisMetric], threshold: float) -> list[EdgeDecayAlert]:
    if not 0 <= threshold <= 1:
        raise ValueError("edge decay threshold must be within [0,1]")
    return [EdgeDecayAlert(m.hypothesis_id, m.edge, threshold) for m in metrics if m.edge < threshold]
