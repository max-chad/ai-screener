import pytest

from src.signals.scenario_parser import parse_market_features, parse_scenario_snapshot


def test_parse_scenario_snapshot_extracts_microstructure_metrics() -> None:
    bundle = {
        "market": {"id": "m1", "outcome_prices": ["0.53", "0.49"]},
        "midpoint": 0.50,
        "spread": 0.01,
        "oracle_lag_seconds": 145,
        "reference_midpoint": 0.495,
        "catalyst": {"lag_seconds": 12, "price_move_bps": 22},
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
    assert snap.oracle_lag_seconds == 145
    assert snap.cross_market_gap_bps > 0
    assert snap.catalyst_lag_seconds == 12
    assert snap.catalyst_price_move_bps == 22
    assert snap.dislocation_bps < 0
    assert snap.orderbook_imbalance_ratio > 0.7
    assert 0.9 <= snap.liquidity_score <= 1.0
    assert snap.trade_pressure_ratio > 0
    assert snap.short_term_momentum_bps > 0
    assert snap.outcome_parity_gap_bps > 0


def test_parse_scenario_snapshot_derives_lag_and_catalyst_move_from_timestamps() -> None:
    bundle = {
        "market": {"id": "m2", "outcome_prices": ["0.51", "0.47"]},
        "midpoint": 0.52,
        "spread": 0.004,
        "oracle_timestamp": "2026-04-14T19:00:00Z",
        "market_timestamp": "2026-04-14T19:03:30Z",
        "catalyst_timestamp": "2026-04-14T19:02:00Z",
        "catalyst_baseline_price": 0.50,
        "related_midpoint": 0.50,
    }

    snap = parse_scenario_snapshot(bundle)

    assert snap.oracle_lag_seconds == 210.0
    assert snap.catalyst_lag_seconds == 90.0
    assert snap.catalyst_price_move_bps == pytest.approx(400.0)
    assert snap.cross_market_gap_bps == pytest.approx(400.0)


def test_parse_scenario_snapshot_falls_back_to_token_data_when_top_level_missing() -> None:
    bundle = {
        "market": {"id": "m3", "outcome_prices": ["0.50", "0.50"]},
        "midpoint": 0.0,
        "spread": 0.0,
        "book": {},
        "trades": [],
        "token_data": {
            "yes": {
                "midpoint": 0.52,
                "spread": 0.01,
                "book": {"bids": [[0.52, 400]], "asks": [[0.53, 100]]},
                "trades": [
                    {"side": "buy", "price": 0.50, "size": 20},
                    {"side": "sell", "price": 0.52, "size": 5},
                ],
            },
            "no": {
                "midpoint": 0.48,
                "spread": 0.02,
                "book": {"bids": [[0.48, 200]], "asks": [[0.49, 50]]},
                "trades": [{"side": "buy", "price": 0.49, "size": 10}],
            },
        },
    }

    snap = parse_scenario_snapshot(bundle)

    assert snap.market_id == "m3"
    assert snap.spread_bps > 0
    assert snap.orderbook_imbalance_ratio > 0
    assert snap.trade_pressure_ratio > 0
    assert snap.short_term_momentum_bps != 0


def test_parse_scenario_snapshot_extracts_token_id_from_market_or_token_data() -> None:
    with_clob = {
        "market": {
            "id": "m-token-a",
            "outcome_prices": ["0.5", "0.5"],
            "clob_token_ids": ["tok-a"],
        },
        "midpoint": 0.5,
        "spread": 0.01,
    }
    snap_a = parse_scenario_snapshot(with_clob)
    assert snap_a.token_id == "tok-a"

    with_token_data = {
        "market": {"id": "m-token-b", "outcome_prices": ["0.5", "0.5"], "clob_token_ids": []},
        "midpoint": 0.5,
        "spread": 0.01,
        "token_data": {
            "tok-fallback": {"midpoint": 0.5, "spread": 0.01},
        },
    }
    snap_b = parse_scenario_snapshot(with_token_data)
    assert snap_b.token_id == "tok-fallback"


def test_parse_scenario_snapshot_fail_closes_on_ambiguous_token_id() -> None:
    ambiguous_clob = {
        "market": {
            "id": "m-amb-clob",
            "outcome_prices": ["0.5", "0.5"],
            "clob_token_ids": ["tok-a", "tok-b"],
        },
        "midpoint": 0.5,
        "spread": 0.01,
    }
    assert parse_scenario_snapshot(ambiguous_clob).token_id == ""

    ambiguous_with_explicit_disambiguation = {
        **ambiguous_clob,
        "token_id": "tok-b",
    }
    assert parse_scenario_snapshot(ambiguous_with_explicit_disambiguation).token_id == "tok-b"

    ambiguous_with_invalid_explicit = {
        **ambiguous_clob,
        "token_id": "tok-z",
    }
    assert parse_scenario_snapshot(ambiguous_with_invalid_explicit).token_id == ""

    ambiguous_token_data = {
        "market": {"id": "m-amb-token-data", "outcome_prices": ["0.5", "0.5"]},
        "midpoint": 0.5,
        "spread": 0.01,
        "token_data": {
            "tok-a": {"midpoint": 0.5, "spread": 0.01},
            "tok-b": {"midpoint": 0.5, "spread": 0.01},
        },
    }
    assert parse_scenario_snapshot(ambiguous_token_data).token_id == ""


def test_parse_scenario_snapshot_sanitizes_non_finite_numeric_values() -> None:
    bundle = {
        "market": {"id": "m4", "outcome_prices": ["0.5", "0.5"]},
        "midpoint": "nan",
        "spread": "inf",
        "book": {
            "bids": [{"price": "inf", "size": 100}],
            "asks": [{"price": 0.5, "size": "nan"}],
        },
        "trades": [
            {"side": "buy", "price": "nan", "size": 10},
            {"side": "sell", "price": 0.5, "size": "inf"},
        ],
    }

    snap = parse_scenario_snapshot(bundle)

    assert snap.spread_bps == 0
    assert -1.0 <= snap.orderbook_imbalance_ratio <= 1.0
    assert 0.0 <= snap.liquidity_score <= 1.0
    assert -1.0 <= snap.trade_pressure_ratio <= 1.0
    assert snap.short_term_momentum_bps == 0


def test_parse_market_features_skips_empty_market_ids() -> None:
    bundles = [
        {"market": {"id": "m-good", "outcome_prices": ["0.5", "0.5"]}, "midpoint": 0.5, "spread": 0.01},
        {"market": {"id": ""}, "midpoint": 0.5, "spread": 0.01},
    ]

    features = parse_market_features(bundles)

    assert len(features) == 1
    assert features[0].market_id == "m-good"


def test_parse_market_features_propagate_semantic_market_metadata() -> None:
    bundles = [
        {
            "market": {
                "id": "m-sem",
                "slug": "market-sem",
                "question": "Will X happen?",
                "rules_text": "Rule text",
                "resolution_source": "Official source",
                "end_date": "2026-05-01T00:00:00Z",
                "event_id": "e-sem",
                "event_slug": "event-sem",
                "event_title": "Event title",
                "neg_risk": True,
                "neg_risk_augmented": False,
                "outcome_prices": ["0.5", "0.5"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
        }
    ]

    features = parse_market_features(bundles)

    assert len(features) == 1
    assert features[0].market_slug == "market-sem"
    assert features[0].question == "Will X happen?"
    assert features[0].rules_text == "Rule text"
    assert features[0].resolution_source == "Official source"
    assert features[0].end_date == "2026-05-01T00:00:00Z"
    assert features[0].event_id == "e-sem"
    assert features[0].event_slug == "event-sem"
    assert features[0].event_title == "Event title"
    assert features[0].neg_risk is True
    assert features[0].neg_risk_augmented is False


def test_parse_market_features_assesses_resolution_risk_from_semantic_fields() -> None:
    bundles = [
        {
            "market": {
                "id": "m-risk",
                "question": "Will candidate X win?",
                "rules_text": "",
                "resolution_source": "",
                "end_date": "",
                "outcome_prices": ["0.5", "0.5"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
        }
    ]

    features = parse_market_features(bundles)

    assert len(features) == 1
    assert features[0].semantic_risk_blocked is True
    assert features[0].semantic_risk_level == "blocked"
    assert "rules_missing" in features[0].semantic_risk_flags
    assert "resolution_source_missing" in features[0].semantic_risk_flags
    assert features[0].semantic_risk_score >= 0.7


def test_parse_market_features_propagates_title_rules_divergence_flags() -> None:
    bundles = [
        {
            "market": {
                "id": "m-diverge",
                "question": "Will the Fed cut rates in June 2026?",
                "rules_text": (
                    "This market resolves YES if the Federal Reserve leaves rates unchanged "
                    "after the July 2026 FOMC meeting."
                ),
                "resolution_source": "Federal Reserve statement",
                "end_date": "2026-07-29T18:00:00Z",
                "outcome_prices": ["0.5", "0.5"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
        }
    ]

    features = parse_market_features(bundles)

    assert len(features) == 1
    assert features[0].semantic_risk_blocked is True
    assert "title_rules_action_mismatch" in features[0].semantic_risk_flags
    assert "title_rules_timeframe_mismatch" in features[0].semantic_risk_flags
