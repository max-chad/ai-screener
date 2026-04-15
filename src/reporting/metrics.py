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
    family: str = ""


@dataclass(slots=True, frozen=True)
class EdgeDecayAlert:
    hypothesis_id: str
    edge: float
    threshold: float


@dataclass(slots=True, frozen=True)
class MarketRank:
    market_id: str
    aggregate_score: float
    top_hypotheses: tuple[HypothesisMetric, ...]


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


def rank_markets_by_risk_adjusted_edge(
    metrics: list[HypothesisMetric],
    *,
    top_hypotheses_per_market: int = 3,
) -> list[MarketRank]:
    if isinstance(top_hypotheses_per_market, bool) or not isinstance(top_hypotheses_per_market, int) or top_hypotheses_per_market <= 0:
        raise ValueError("top_hypotheses_per_market must be a positive integer")

    by_market: dict[str, list[HypothesisMetric]] = {}
    for metric in metrics:
        market_id = metric.market_id.strip()
        if not market_id:
            continue
        by_market.setdefault(market_id, []).append(metric)

    ranked_markets: list[MarketRank] = []
    for market_id, rows in by_market.items():
        top_rows = rank_hypotheses_by_robustness(rows)[:top_hypotheses_per_market]
        aggregate_score = sum(risk_adjusted_score(row) for row in top_rows)
        ranked_markets.append(
            MarketRank(
                market_id=market_id,
                aggregate_score=aggregate_score,
                top_hypotheses=tuple(top_rows),
            )
        )

    return sorted(ranked_markets, key=lambda m: (-m.aggregate_score, m.market_id))


def detect_edge_decay_alerts(metrics: list[HypothesisMetric], threshold: float) -> list[EdgeDecayAlert]:
    if not 0 <= threshold <= 1:
        raise ValueError("edge decay threshold must be within [0,1]")
    return [EdgeDecayAlert(m.hypothesis_id, m.edge, threshold) for m in metrics if m.edge < threshold]
