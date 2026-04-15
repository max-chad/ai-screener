from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from typing import Mapping

from src.reporting.metrics import HypothesisMetric


@dataclass(slots=True, frozen=True)
class StressScenario:
    name: str
    market_shocks: dict[str, float]


@dataclass(slots=True, frozen=True)
class StressScenarioResult:
    name: str
    pnl_notional: float
    loss_notional: float


@dataclass(slots=True, frozen=True)
class StressTestReport:
    scenarios: tuple[StressScenarioResult, ...]
    worst_scenario: str
    worst_loss_notional: float
    total_allocated_notional: float


def build_market_tail_penalties(
    scenario_shocks: list[Mapping[str, float]],
    *,
    tail_quantile: float = 1.0,
) -> dict[str, float]:
    if not 0.0 < float(tail_quantile) <= 1.0:
        raise ValueError("tail_quantile must be within (0,1]")

    downside_by_market: dict[str, list[float]] = {}
    for scenario in scenario_shocks:
        for market_id, shock in scenario.items():
            downside = max(0.0, -float(shock))
            downside_by_market.setdefault(market_id, []).append(min(1.0, downside))

    penalties: dict[str, float] = {}
    for market_id, downsides in downside_by_market.items():
        ordered = sorted(downsides)
        idx = max(0, min(len(ordered) - 1, ceil(tail_quantile * len(ordered)) - 1))
        penalties[market_id] = ordered[idx]
    return penalties


def run_portfolio_stress_test(
    *,
    allocations: dict[str, float],
    metrics: list[HypothesisMetric],
    scenarios: list[StressScenario],
) -> StressTestReport:
    hypothesis_market = {row.hypothesis_id: row.market_id for row in metrics if row.market_id}
    total_allocated = 0.0
    for hypothesis_id, notional in allocations.items():
        if hypothesis_id in hypothesis_market and notional > 0:
            total_allocated += notional

    results: list[StressScenarioResult] = []
    for scenario in scenarios:
        pnl = 0.0
        for hypothesis_id, notional in allocations.items():
            market = hypothesis_market.get(hypothesis_id)
            if market is None:
                continue
            shock = scenario.market_shocks.get(market, 0.0)
            pnl += notional * shock
        loss = max(0.0, -pnl)
        results.append(StressScenarioResult(name=scenario.name, pnl_notional=pnl, loss_notional=loss))

    if not results:
        return StressTestReport(
            scenarios=(),
            worst_scenario="none",
            worst_loss_notional=0.0,
            total_allocated_notional=total_allocated,
        )

    worst = max(results, key=lambda r: (r.loss_notional, r.name))
    return StressTestReport(
        scenarios=tuple(results),
        worst_scenario=worst.name,
        worst_loss_notional=worst.loss_notional,
        total_allocated_notional=total_allocated,
    )
