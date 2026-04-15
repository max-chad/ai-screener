from __future__ import annotations

from src.reporting.metrics import HypothesisMetric
from src.sim.allocator import AllocationConfig, allocate_notional_by_risk
from src.sim.stress import build_market_tail_penalties


def test_allocator_enforces_market_and_family_caps_with_correlation_penalty() -> None:
    metrics = [
        HypothesisMetric(
            hypothesis_id="h1",
            robustness=0.9,
            score=0.9,
            decision="promote",
            edge=0.08,
            reason="strong edge",
            market_id="m1",
            family="mean_reversion",
        ),
        HypothesisMetric(
            hypothesis_id="h2",
            robustness=0.9,
            score=0.9,
            decision="promote",
            edge=0.08,
            reason="strong edge",
            market_id="m2",
            family="mean_reversion",
        ),
        HypothesisMetric(
            hypothesis_id="h3",
            robustness=0.9,
            score=0.9,
            decision="promote",
            edge=0.08,
            reason="strong edge",
            market_id="m2",
            family="momentum",
        ),
    ]

    allocations = allocate_notional_by_risk(
        metrics=metrics,
        bankroll=100.0,
        config=AllocationConfig(
            max_notional_per_market=40.0,
            max_notional_per_family=50.0,
            correlation_penalty=0.5,
        ),
    )

    assert 0.0 < sum(allocations.values()) <= 100.0
    assert allocations["h1"] <= 40.0
    assert allocations["h2"] <= 40.0
    assert allocations["h3"] <= 40.0

    mean_reversion_total = allocations["h1"] + allocations["h2"]
    assert mean_reversion_total <= 50.0

    assert allocations["h2"] < allocations["h1"]


def test_allocator_rejects_invalid_configuration() -> None:
    metrics = [
        HypothesisMetric(
            hypothesis_id="h1",
            robustness=0.8,
            score=0.8,
            decision="promote",
            edge=0.05,
            reason="edge",
            market_id="m1",
            family="f1",
        )
    ]

    try:
        allocate_notional_by_risk(
            metrics=metrics,
            bankroll=100.0,
            config=AllocationConfig(correlation_penalty=1.2),
        )
        assert False, "expected ValueError for invalid correlation_penalty"
    except ValueError as exc:
        assert "correlation_penalty" in str(exc)


def test_allocator_penalizes_tail_risk_markets_in_ranking() -> None:
    metrics = [
        HypothesisMetric("safe", robustness=0.9, score=0.9, decision="promote", edge=0.08, reason="", market_id="m-safe", family="f"),
        HypothesisMetric("risky", robustness=0.9, score=0.9, decision="promote", edge=0.08, reason="", market_id="m-risk", family="f"),
    ]
    penalties = build_market_tail_penalties(
        [
            {"m-safe": -0.03, "m-risk": -0.25},
            {"m-safe": -0.02, "m-risk": -0.10},
        ]
    )

    allocations = allocate_notional_by_risk(
        metrics=metrics,
        bankroll=100.0,
        config=AllocationConfig(max_notional_per_market=100.0, max_notional_per_family=100.0, correlation_penalty=1.0),
        market_tail_penalties=penalties,
    )

    assert allocations["safe"] > allocations["risky"]


def test_allocator_scales_total_allocation_by_confidence_regime() -> None:
    high_conf = [
        HypothesisMetric("h1", robustness=0.9, score=0.95, decision="promote", edge=0.08, reason="", market_id="m1", family="f1"),
        HypothesisMetric("h2", robustness=0.9, score=0.90, decision="promote", edge=0.07, reason="", market_id="m2", family="f2"),
    ]
    low_conf = [
        HypothesisMetric("l1", robustness=0.9, score=0.35, decision="monitor", edge=0.08, reason="", market_id="m1", family="f1"),
        HypothesisMetric("l2", robustness=0.9, score=0.30, decision="monitor", edge=0.07, reason="", market_id="m2", family="f2"),
    ]

    cfg = AllocationConfig(max_notional_per_market=100.0, max_notional_per_family=100.0, correlation_penalty=1.0)
    high_alloc = allocate_notional_by_risk(metrics=high_conf, bankroll=100.0, config=cfg, confidence_aware_bankroll=True)
    low_alloc = allocate_notional_by_risk(metrics=low_conf, bankroll=100.0, config=cfg, confidence_aware_bankroll=True)

    assert sum(high_alloc.values()) > sum(low_alloc.values())
