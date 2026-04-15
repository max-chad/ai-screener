from __future__ import annotations

from src.reporting.metrics import HypothesisMetric
from src.sim.stress import StressScenario, build_market_tail_penalties, run_portfolio_stress_test


def test_stress_report_computes_worst_case_loss() -> None:
    metrics = [
        HypothesisMetric(
            hypothesis_id="h1",
            robustness=0.9,
            score=0.9,
            decision="promote",
            edge=0.08,
            reason="",
            market_id="m1",
            family="mean_reversion",
        ),
        HypothesisMetric(
            hypothesis_id="h2",
            robustness=0.9,
            score=0.9,
            decision="promote",
            edge=0.08,
            reason="",
            market_id="m2",
            family="momentum",
        ),
    ]
    allocations = {"h1": 40.0, "h2": 60.0}
    scenarios = [
        StressScenario(name="mild", market_shocks={"m1": -0.05, "m2": -0.02}),
        StressScenario(name="crash", market_shocks={"m1": -0.20, "m2": -0.15}),
    ]

    report = run_portfolio_stress_test(allocations=allocations, metrics=metrics, scenarios=scenarios)

    assert len(report.scenarios) == 2
    assert report.worst_scenario == "crash"
    assert report.worst_loss_notional > 0
    assert report.worst_loss_notional == 17.0


def test_stress_report_ignores_unknown_hypothesis_allocations() -> None:
    metrics = [
        HypothesisMetric("h1", robustness=0.8, score=0.8, decision="promote", edge=0.05, reason="", market_id="m1", family="f1"),
    ]
    report = run_portfolio_stress_test(
        allocations={"h1": 20.0, "ghost": 999.0},
        metrics=metrics,
        scenarios=[StressScenario(name="flat", market_shocks={"m1": 0.0})],
    )

    assert report.worst_loss_notional == 0.0


def test_stress_penalty_builder_supports_percentile_tail() -> None:
    penalties_p50 = build_market_tail_penalties(
        [
            {"m1": -0.40},
            {"m1": -0.20},
            {"m1": -0.10},
            {"m1": -0.05},
        ],
        tail_quantile=0.5,
    )
    penalties_max = build_market_tail_penalties(
        [
            {"m1": -0.40},
            {"m1": -0.20},
            {"m1": -0.10},
            {"m1": -0.05},
        ],
        tail_quantile=1.0,
    )

    assert penalties_p50["m1"] == 0.10
    assert penalties_max["m1"] == 0.40
