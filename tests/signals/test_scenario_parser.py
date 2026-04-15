from src.signals.scenario_parser import parse_market_features, parse_scenario_snapshot


def test_parse_scenario_snapshot_extracts_microstructure_metrics() -> None:
    bundle = {
        "market": {"id": "m1", "outcome_prices": ["0.53", "0.49"]},
        "midpoint": 0.50,
        "spread": 0.01,
        "book": {
            "bids": [[0.50, 900], [0.49, 800]],
            "asks": [[0.51, 100], [0.52, 80]],
        },
        "trades": [
            {"side": "buy", "price": 0.48, "size": 50},
            {"side": "buy", "price": 0.50, "size": 60},
            {"side": "sell", "price": 0.51, "size": 10},
        ],
    }

    snap = parse_scenario_snapshot(bundle)

    assert snap.market_id == "m1"
    assert snap.spread_bps == 200.0
    assert snap.dislocation_bps < 0
    assert snap.orderbook_imbalance_ratio > 0.7
    assert 0.9 <= snap.liquidity_score <= 1.0
    assert snap.trade_pressure_ratio > 0
    assert snap.short_term_momentum_bps > 0
    assert snap.outcome_parity_gap_bps > 0


def test_parse_market_features_skips_empty_market_ids() -> None:
    bundles = [
        {"market": {"id": "m-good", "outcome_prices": ["0.5", "0.5"]}, "midpoint": 0.5, "spread": 0.01},
        {"market": {"id": ""}, "midpoint": 0.5, "spread": 0.01},
    ]

    features = parse_market_features(bundles)

    assert len(features) == 1
    assert features[0].market_id == "m-good"
