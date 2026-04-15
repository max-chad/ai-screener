from src.signals.features import MarketFeature
from src.signals.hypothesis_engine import generate_hypotheses


def test_generate_all_hypothesis_families() -> None:
    features = [MarketFeature(market_id="m1", oracle_lag_seconds=120, dislocation_bps=90, spread_bps=6, cross_market_gap_bps=100, catalyst_lag_seconds=10, catalyst_price_move_bps=20)]
    out = generate_hypotheses(features)
    families = {x["family"] for x in out}
    assert families == {
        "oracle_lag_update_lag",
        "spread_dislocation_mean_reversion",
        "cross_market_coupling_divergence",
        "catalyst_to_price_lag_window",
    }


def test_boundaries() -> None:
    out = generate_hypotheses([MarketFeature(market_id="m1", oracle_lag_seconds=119, dislocation_bps=79, spread_bps=5, catalyst_lag_seconds=4, catalyst_price_move_bps=20)])
    assert out == []


def test_generate_extended_market_microstructure_families() -> None:
    out = generate_hypotheses([
        MarketFeature(
            market_id="m2",
            spread_bps=12,
            dislocation_bps=95,
            orderbook_imbalance_ratio=0.82,
            liquidity_score=0.2,
            trade_pressure_ratio=0.75,
            short_term_momentum_bps=55,
            outcome_parity_gap_bps=45,
        )
    ])
    families = {x["family"] for x in out}
    assert {
        "orderbook_imbalance_reversion",
        "liquidity_vacuum_dislocation",
        "momentum_exhaustion_reversal",
        "outcome_parity_mispricing",
    }.issubset(families)
