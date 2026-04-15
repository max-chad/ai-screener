from __future__ import annotations

from dataclasses import dataclass

from src.reporting.metrics import HypothesisMetric, rank_hypotheses_by_robustness, risk_adjusted_score


@dataclass(slots=True, frozen=True)
class AllocationConfig:
    max_notional_per_market: float = 50.0
    max_notional_per_family: float = 70.0
    correlation_penalty: float = 0.8

    def __post_init__(self) -> None:
        if self.max_notional_per_market <= 0:
            raise ValueError("max_notional_per_market must be positive")
        if self.max_notional_per_family <= 0:
            raise ValueError("max_notional_per_family must be positive")
        if not 0.0 < self.correlation_penalty <= 1.0:
            raise ValueError("correlation_penalty must be within (0, 1]")


def allocate_notional_by_risk(
    *,
    metrics: list[HypothesisMetric],
    bankroll: float,
    config: AllocationConfig,
    market_tail_penalties: dict[str, float] | None = None,
    confidence_aware_bankroll: bool = False,
) -> dict[str, float]:
    if bankroll <= 0:
        return {}

    eligible = [row for row in rank_hypotheses_by_robustness(metrics) if row.decision != "reject"]
    if not eligible:
        return {}

    total_score = sum(max(0.0, risk_adjusted_score(row)) for row in eligible)
    if total_score <= 0:
        return {}

    effective_bankroll = bankroll
    if confidence_aware_bankroll:
        avg_confidence = sum(max(0.0, min(1.0, row.score)) for row in eligible) / len(eligible)
        bankroll_scale = 0.35 + 0.65 * avg_confidence
        effective_bankroll = bankroll * bankroll_scale

    remaining_cash = effective_bankroll
    market_used: dict[str, float] = {}
    family_used: dict[str, float] = {}
    family_counts: dict[str, int] = {}
    allocations: dict[str, float] = {}

    for row in eligible:
        if remaining_cash <= 0:
            break

        market_id = row.market_id.strip() or "unknown"
        family = row.family.strip() or "unknown"

        raw_budget = effective_bankroll * max(0.0, risk_adjusted_score(row)) / total_score
        penalty_multiplier = config.correlation_penalty ** family_counts.get(family, 0)

        tail_penalty = 0.0
        if market_tail_penalties is not None:
            tail_penalty = max(0.0, min(1.0, float(market_tail_penalties.get(market_id, 0.0))))

        candidate = raw_budget * penalty_multiplier * (1.0 - tail_penalty)

        market_left = config.max_notional_per_market - market_used.get(market_id, 0.0)
        family_left = config.max_notional_per_family - family_used.get(family, 0.0)
        approved = max(0.0, min(candidate, market_left, family_left, remaining_cash))
        if approved <= 0.0:
            continue

        allocations[row.hypothesis_id] = approved
        remaining_cash -= approved
        market_used[market_id] = market_used.get(market_id, 0.0) + approved
        family_used[family] = family_used.get(family, 0.0) + approved
        family_counts[family] = family_counts.get(family, 0) + 1

    return allocations
