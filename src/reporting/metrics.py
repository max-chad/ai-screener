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


@dataclass(slots=True, frozen=True)
class EdgeDecayAlert:
    hypothesis_id: str
    edge: float
    threshold: float


def rank_hypotheses_by_robustness(metrics: list[HypothesisMetric]) -> list[HypothesisMetric]:
    return sorted(metrics, key=lambda m: (-m.robustness, -m.score, m.hypothesis_id))


def detect_edge_decay_alerts(metrics: list[HypothesisMetric], threshold: float) -> list[EdgeDecayAlert]:
    if not 0 <= threshold <= 1:
        raise ValueError("edge decay threshold must be within [0,1]")
    return [EdgeDecayAlert(m.hypothesis_id, m.edge, threshold) for m in metrics if m.edge < threshold]
