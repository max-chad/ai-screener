from __future__ import annotations

from dataclasses import asdict, dataclass

from src.agents.validation_agent import ValidationDecision
from src.reporting.metrics import (
    EdgeDecayAlert,
    HypothesisMetric,
    detect_edge_decay_alerts,
    rank_hypotheses_by_robustness,
    risk_adjusted_score,
)


@dataclass(slots=True, frozen=True)
class ExplainedHypothesis:
    hypothesis_id: str
    robustness: float
    score: float
    risk_adjusted_score: float
    decision: ValidationDecision
    why: str


@dataclass(slots=True, frozen=True)
class DailyOperatorReport:
    top_hypotheses: tuple[ExplainedHypothesis, ...]
    alerts: tuple[EdgeDecayAlert, ...]

    def to_dict(self) -> dict[str, list[dict[str, object]]]:
        return {
            "top_hypotheses": [asdict(x) for x in self.top_hypotheses],
            "alerts": [asdict(x) for x in self.alerts],
        }


def _why_text(decision: ValidationDecision, reason: str) -> str:
    if decision == "promote":
        return f"promoted because {reason}"
    if decision == "reject":
        return f"rejected because {reason}"
    if decision == "monitor":
        return f"monitored because {reason}"
    raise ValueError(f"Unknown decision value: {decision}")


def build_daily_operator_report(
    metrics: list[HypothesisMetric],
    *,
    top_n: int = 5,
    edge_decay_threshold: float = 0.05,
) -> DailyOperatorReport:
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n <= 0:
        raise ValueError("top_n must be a positive integer")
    if isinstance(edge_decay_threshold, bool) or not isinstance(edge_decay_threshold, (int, float)):
        raise ValueError("edge decay threshold must be numeric")
    if not 0 <= float(edge_decay_threshold) <= 1:
        raise ValueError("edge decay threshold must be within [0,1]")

    ranked = rank_hypotheses_by_robustness(metrics)[:top_n]
    explained = tuple(
        ExplainedHypothesis(
            hypothesis_id=m.hypothesis_id,
            robustness=m.robustness,
            score=m.score,
            risk_adjusted_score=risk_adjusted_score(m),
            decision=m.decision,
            why=_why_text(m.decision, m.reason),
        )
        for m in ranked
    )
    alerts = tuple(detect_edge_decay_alerts(metrics, threshold=float(edge_decay_threshold)))
    return DailyOperatorReport(top_hypotheses=explained, alerts=alerts)
