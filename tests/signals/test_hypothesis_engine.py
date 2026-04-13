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
