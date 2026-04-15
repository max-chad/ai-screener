from src.reporting.metrics import HypothesisMetric, rank_markets_by_risk_adjusted_edge


def test_rank_markets_aggregates_best_candidates_per_market() -> None:
    rows = [
        HypothesisMetric("h1", robustness=0.9, score=0.85, decision="promote", edge=0.20, reason="x", market_id="m-a", uncertainty=0.08, max_drawdown=0.05),
        HypothesisMetric("h2", robustness=0.8, score=0.70, decision="monitor", edge=0.15, reason="x", market_id="m-a", uncertainty=0.10, max_drawdown=0.07),
        HypothesisMetric("h3", robustness=0.7, score=0.80, decision="promote", edge=0.18, reason="x", market_id="m-b", uncertainty=0.30, max_drawdown=0.20),
        HypothesisMetric("h4", robustness=0.95, score=0.90, decision="promote", edge=0.22, reason="x", market_id="m-c", uncertainty=0.05, max_drawdown=0.04),
    ]

    ranked = rank_markets_by_risk_adjusted_edge(rows, top_hypotheses_per_market=2)

    assert ranked[0].market_id == "m-a"
    assert ranked[1].market_id == "m-c"
    assert {h.hypothesis_id for h in ranked[0].top_hypotheses} == {"h1", "h2"}


def test_rank_markets_skips_empty_market_ids() -> None:
    rows = [
        HypothesisMetric("h1", robustness=0.9, score=0.8, decision="promote", edge=0.2, reason="x", market_id=""),
        HypothesisMetric("h2", robustness=0.9, score=0.8, decision="promote", edge=0.2, reason="x", market_id="m-valid"),
    ]

    ranked = rank_markets_by_risk_adjusted_edge(rows)

    assert [r.market_id for r in ranked] == ["m-valid"]
