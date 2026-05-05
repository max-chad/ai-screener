import pytest

from src.signals.scenario_parser import parse_market_features, parse_scenario_snapshot


def test_parse_scenario_snapshot_extracts_microstructure_metrics() -> None:
    bundle = {
        "market": {"id": "m1", "outcome_prices": ["0.53", "0.49"]},
        "outcome_price": 0.53,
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
    assert snap.bid_depth_notional == pytest.approx(842.0)
    assert snap.ask_depth_notional == pytest.approx(92.6)
    assert snap.book_depth_notional == pytest.approx(934.6)
    assert snap.bid_book_levels == ((0.5, 900.0), (0.49, 800.0))
    assert snap.ask_book_levels == ((0.51, 100.0), (0.52, 80.0))
    assert snap.orderbook_imbalance_ratio > 0.7
    assert 0.9 <= snap.liquidity_score <= 1.0
    assert snap.trade_pressure_ratio > 0
    assert snap.short_term_momentum_bps > 0
    assert snap.outcome_parity_gap_bps == 0.0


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


def test_parse_scenario_snapshot_maps_dislocation_price_by_exact_token_id() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-token-price-map",
                "outcome_prices": [0.9, 0.2],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "token_id": "tok-no",
            "midpoint": 0.25,
            "spread": 0.01,
        }
    )

    assert snap.token_id == "tok-no"
    assert snap.dislocation_bps == pytest.approx(2500.0)


def test_parse_scenario_snapshot_does_not_use_first_outcome_price_without_exact_mapping() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-ambiguous-price-map",
                "outcome_prices": [0.9, 0.2],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.25,
            "spread": 0.01,
        }
    )

    assert snap.token_id == ""
    assert snap.dislocation_bps == 0.0


def test_parse_scenario_snapshot_keeps_positional_outcome_price_mapping_fail_closed() -> None:
    first_token = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-malformed-price-map",
                "outcome_prices": ["bad", "0.2"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "token_id": "tok-yes",
            "midpoint": 0.25,
            "spread": 0.01,
        }
    )
    second_token = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-malformed-price-map",
                "outcome_prices": ["bad", "0.2"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "token_id": "tok-no",
            "midpoint": 0.25,
            "spread": 0.01,
        }
    )

    assert first_token.token_id == "tok-yes"
    assert first_token.dislocation_bps == 0.0
    assert second_token.token_id == "tok-no"
    assert second_token.dislocation_bps == pytest.approx(2500.0)


def test_parse_market_features_keeps_token_outcome_price_mapping_positional() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-malformed-token-price-map",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["bad", "0.2"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {"midpoint": 0.25, "spread": 0.01},
                    "tok-no": {"midpoint": 0.25, "spread": 0.01},
                },
            }
        ]
    )

    by_token = {feature.token_id: feature for feature in features}
    assert by_token["tok-yes"].reference_price == pytest.approx(0.25)
    assert by_token["tok-yes"].dislocation_bps == 0.0
    assert by_token["tok-no"].reference_price == pytest.approx(0.25)
    assert by_token["tok-no"].dislocation_bps == pytest.approx(2500.0)


def test_parse_paths_keep_empty_clob_token_slots_from_shifting_outcome_prices() -> None:
    bundle = {
        "market": {
            "id": "m-empty-token-slot",
            "outcomes": ["Yes", "No"],
            "outcome_prices": [0.9, 0.2],
            "clob_token_ids": ["", "tok-no"],
        },
        "token_id": "tok-no",
        "midpoint": 0.25,
        "spread": 0.01,
    }

    snap = parse_scenario_snapshot(bundle)
    features = parse_market_features(
        [
            {
                "market": bundle["market"],
                "token_data": {"tok-no": {"midpoint": 0.25, "spread": 0.01}},
            }
        ]
    )

    assert snap.token_id == "tok-no"
    assert snap.dislocation_bps == pytest.approx(2500.0)
    assert len(features) == 1
    assert features[0].token_id == "tok-no"
    assert features[0].dislocation_bps == pytest.approx(2500.0)


def test_parse_market_features_skips_blank_raw_token_slots_without_shifting_indexes() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-empty-middle-token-slot",
                    "outcomes": ["A", "B", "C", "D"],
                    "outcome_prices": [0.7, 0.2, 0.1, 0.6],
                    "clob_token_ids": ["tok-a", "", None, "tok-d"],
                },
                "token_data": {
                    "tok-a": {"midpoint": 0.71, "spread": 0.01},
                    "tok-d": {"midpoint": 0.63, "spread": 0.01},
                },
            }
        ]
    )

    assert [(feature.token_id, feature.outcome, feature.outcome_index) for feature in features] == [
        ("tok-a", "A", 0),
        ("tok-d", "D", 3),
    ]
    assert features[0].dislocation_bps == pytest.approx(142.857142857143)
    assert features[1].dislocation_bps == pytest.approx(500.0)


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


def test_parse_market_features_expands_yes_no_token_outcome_rows() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-yn",
                    "condition_id": "cond-yn",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.62", "0.40"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {
                        "midpoint": 0.62,
                        "spread": 0.01,
                        "book": {"bids": [[0.61, 100]], "asks": [[0.63, 80]]},
                    },
                    "tok-no": {
                        "midpoint": 0.40,
                        "spread": 0.02,
                        "book": {"bids": [[0.39, 50]], "asks": [[0.41, 40]]},
                    },
                },
            }
        ]
    )

    assert [(feature.token_id, feature.outcome, feature.outcome_index, feature.outcome_side) for feature in features] == [
        ("tok-yes", "Yes", 0, "yes"),
        ("tok-no", "No", 1, "no"),
    ]
    assert [feature.reference_price for feature in features] == [pytest.approx(0.62), pytest.approx(0.40)]
    assert [feature.dislocation_bps for feature in features] == [pytest.approx(0.0), pytest.approx(0.0)]
    assert features[0].bid_book_levels == ((0.61, 100.0),)
    assert features[1].ask_book_levels == ((0.41, 40.0),)


def test_parse_market_features_does_not_reuse_primary_book_for_missing_token_data() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-partial",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.58", "0.42"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "midpoint": 0.58,
                "spread": 0.01,
                "book": {"bids": [[0.57, 100]], "asks": [[0.59, 100]]},
                "trades": [{"side": "buy", "price": 0.58, "size": 10}],
                "token_data": {
                    "tok-yes": {
                        "midpoint": 0.58,
                        "spread": 0.01,
                        "book": {"bids": [[0.57, 100]], "asks": [[0.59, 100]]},
                        "trades": [{"side": "buy", "price": 0.58, "size": 10}],
                    }
                },
            }
        ]
    )

    by_token = {feature.token_id: feature for feature in features}
    assert by_token["tok-yes"].book_depth_notional > 0
    assert by_token["tok-yes"].trade_pressure_ratio > 0
    assert by_token["tok-no"].reference_price == pytest.approx(0.42)
    assert by_token["tok-no"].book_depth_notional == 0.0
    assert by_token["tok-no"].bid_book_levels == ()
    assert by_token["tok-no"].ask_book_levels == ()
    assert by_token["tok-no"].trade_pressure_ratio == 0.0
    assert by_token["tok-no"].spread_bps == 0.0


def test_parse_market_features_does_not_reuse_later_token_data_for_missing_first_token() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-partial-first",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.57", "0.43"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-no": {
                        "midpoint": 0.43,
                        "spread": 0.02,
                        "book": {"bids": [[0.42, 200]], "asks": [[0.44, 100]]},
                        "trades": [{"side": "sell", "price": 0.43, "size": 10}],
                    }
                },
            }
        ]
    )

    by_token = {feature.token_id: feature for feature in features}
    assert by_token["tok-yes"].reference_price == pytest.approx(0.57)
    assert by_token["tok-yes"].book_depth_notional == 0.0
    assert by_token["tok-yes"].trade_pressure_ratio == 0.0
    assert by_token["tok-yes"].spread_bps == 0.0
    assert by_token["tok-no"].book_depth_notional > 0
    assert by_token["tok-no"].spread_bps > 0


def test_parse_market_features_skips_empty_market_ids() -> None:
    bundles = [
        {"market": {"id": "m-good", "outcome_prices": ["0.5", "0.5"]}, "midpoint": 0.5, "spread": 0.01},
        {"market": {"id": ""}, "midpoint": 0.5, "spread": 0.01},
    ]

    features = parse_market_features(bundles)

    assert len(features) == 1
    assert features[0].market_id == "m-good"


def test_parse_market_features_derives_rules_snapshot_metadata() -> None:
    features = parse_market_features(
        [
            {
                "snapshot_ts": "2026-04-22T08:11:00Z",
                "market": {
                    "id": "m-semantic",
                    "question": "Will CPI exceed 3% in April 2026?",
                    "rules_text": "This market resolves according to the official BLS CPI release. Clarifications may be issued.",
                    "resolution_source": "Official BLS CPI release",
                    "end_date": "2026-05-13T12:30:00Z",
                    "outcome_prices": ["0.5", "0.5"],
                },
                "midpoint": 0.5,
                "spread": 0.01,
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.rules_hash
    assert feature.market_snapshot_ts == "2026-04-22T08:11:00Z"
    assert feature.rules_snapshot_ts == "2026-04-22T08:11:00Z"
    assert feature.source_type == "official"
    assert feature.clarification_seen is True
    assert feature.late_resolution_source_exposure is True


def test_parse_market_features_propagates_depth_metrics() -> None:
    features = parse_market_features(
        [
            {
                "market": {"id": "m-depth", "outcome_prices": ["0.5", "0.5"]},
                "midpoint": 0.5,
                "spread": 0.01,
                "book": {
                    "bids": [[0.49, 400], [0.48, 100]],
                    "asks": [[0.51, 200], [0.52, 50]],
                },
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.bid_depth_notional == pytest.approx(244.0)
    assert feature.ask_depth_notional == pytest.approx(128.0)
    assert feature.book_depth_notional == pytest.approx(372.0)
    assert feature.bid_book_levels == ((0.49, 400.0), (0.48, 100.0))
    assert feature.ask_book_levels == ((0.51, 200.0), (0.52, 50.0))


@pytest.mark.parametrize(
    "invalid_level",
    [
        pytest.param([True, 100], id="bool"),
        pytest.param([float("nan"), 100], id="non-finite"),
        pytest.param([0.0, 100], id="zero"),
        pytest.param([-0.01, 100], id="negative"),
        pytest.param([1.20, 100], id="greater-than-one"),
        pytest.param({"size": 999}, id="missing-price-dict"),
        pytest.param([], id="empty-level"),
        pytest.param("bad", id="malformed-level"),
    ],
)
@pytest.mark.parametrize("invalid_side", ["bids", "asks"])
def test_parse_market_features_fail_closed_on_invalid_book_level_probability_prices(
    invalid_side: str,
    invalid_level: object,
) -> None:
    book = {
        "bids": [[0.49, 400]],
        "asks": [[0.51, 200]],
    }
    book[invalid_side] = [invalid_level, book[invalid_side][0]]

    features = parse_market_features(
        [
            {
                "market": {"id": "m-invalid-book-probability", "outcome_prices": ["0.5", "0.5"]},
                "midpoint": 0.5,
                "spread": 0.01,
                "book": book,
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.bid_book_levels == ()
    assert feature.ask_book_levels == ()
    assert feature.bid_depth_notional == 0.0
    assert feature.ask_depth_notional == 0.0
    assert feature.book_depth_notional == 0.0
    assert feature.orderbook_imbalance_ratio == 0.0


@pytest.mark.parametrize(
    "invalid_level",
    [
        pytest.param([0.49, True], id="bool"),
        pytest.param([0.49, float("nan")], id="non-finite"),
        pytest.param([0.49, 0.0], id="zero"),
        pytest.param([0.49, -100], id="negative"),
        pytest.param({"price": 0.49}, id="missing-size-dict"),
        pytest.param([0.49], id="missing-size-sequence"),
    ],
)
@pytest.mark.parametrize("invalid_side", ["bids", "asks"])
def test_parse_market_features_fail_closed_on_invalid_book_level_sizes(
    invalid_side: str,
    invalid_level: object,
) -> None:
    book = {
        "bids": [[0.49, 400]],
        "asks": [[0.51, 200]],
    }
    book[invalid_side] = [invalid_level, book[invalid_side][0]]

    features = parse_market_features(
        [
            {
                "market": {"id": "m-invalid-book-size", "outcome_prices": ["0.5", "0.5"]},
                "midpoint": 0.5,
                "spread": 0.01,
                "executable_outcome_parity_gap_bps": 250.0,
                "book": book,
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.bid_book_levels == ()
    assert feature.ask_book_levels == ()
    assert feature.bid_depth_notional == 0.0
    assert feature.ask_depth_notional == 0.0
    assert feature.book_depth_notional == 0.0
    assert feature.orderbook_imbalance_ratio == 0.0
    assert feature.outcome_parity_gap_bps == 0.0


@pytest.mark.parametrize("invalid_side", ["bids", "asks"])
def test_parse_market_features_fail_closed_on_malformed_book_side_containers(invalid_side: str) -> None:
    book = {
        "bids": [[0.49, 400]],
        "asks": [[0.51, 200]],
    }
    book[invalid_side] = "bad"

    features = parse_market_features(
        [
            {
                "market": {"id": "m-invalid-book-side", "outcome_prices": ["0.5", "0.5"]},
                "midpoint": 0.5,
                "spread": 0.01,
                "book": book,
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.bid_book_levels == ()
    assert feature.ask_book_levels == ()
    assert feature.book_depth_notional == 0.0
    assert feature.orderbook_imbalance_ratio == 0.0


def test_parse_market_features_propagates_market_info_constraints_with_book_fallback() -> None:
    features = parse_market_features(
        [
            {
                "market": {"id": "m-constraints", "outcome_prices": ["0.5", "0.5"]},
                "market_info": {
                    "minimum_tick_size": "0.001",
                    "minimum_order_size": "5",
                    "seconds_delay": "7",
                    "maker_base_fee": 0,
                    "taker_base_fee": 300,
                    "rewards": {"min_size": "25", "max_spread": "2.5"},
                    "tags": ["sports", "nba"],
                    "clearBookOnStart": True,
                },
                "midpoint": 0.5,
                "spread": 0.01,
                "book": {
                    "bids": [[0.49, 400]],
                    "asks": [[0.51, 200]],
                    "tick_size": "0.01",
                    "min_order_size": "10",
                },
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.minimum_tick_size == pytest.approx(0.001)
    assert feature.minimum_order_size == pytest.approx(5.0)
    assert feature.seconds_delay == pytest.approx(7.0)
    assert feature.maker_base_fee == pytest.approx(0.0)
    assert feature.taker_base_fee == pytest.approx(300.0)
    assert feature.rewards_min_size == pytest.approx(25.0)
    assert feature.rewards_max_spread == pytest.approx(2.5)
    assert feature.clear_book_on_start is True
    assert feature.market_tags == ("sports", "nba")


def test_parse_market_features_propagates_tradability_and_official_fee_metadata() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-nontradable",
                    "active": True,
                    "closed": False,
                    "archived": False,
                    "enable_order_book": True,
                    "accepting_orders": False,
                    "fees_enabled": True,
                    "liquidity": 123.0,
                    "volume_24hr": 45.0,
                    "open_interest": 67.0,
                    "outcome_prices": ["0.5", "0.5"],
                },
                "market_info": {"mos": "7.5", "mts": "0.005", "fd": {"r": "0.04"}, "feesEnabled": True},
                "midpoint": 0.5,
                "spread": 0.01,
                "book": {"bids": [[0.49, 400]], "asks": [[0.51, 200]]},
            }
        ]
    )

    assert len(features) == 1
    feature = features[0]
    assert feature.active is True
    assert feature.closed is False
    assert feature.archived is False
    assert feature.enable_order_book is True
    assert feature.accepting_orders is False
    assert feature.tradable is False
    assert feature.tradability_reasons == ("not_accepting_orders",)
    assert feature.fees_enabled is True
    assert feature.liquidity == pytest.approx(123.0)
    assert feature.volume_24hr == pytest.approx(45.0)
    assert feature.open_interest == pytest.approx(67.0)
    assert feature.minimum_tick_size == pytest.approx(0.005)
    assert feature.minimum_order_size == pytest.approx(7.5)
    assert feature.taker_base_fee == pytest.approx(400.0)


def test_parse_market_features_falls_back_to_book_tick_and_min_size() -> None:
    features = parse_market_features(
        [
            {
                "market": {"id": "m-book-constraints", "outcome_prices": ["0.5", "0.5"]},
                "midpoint": 0.5,
                "spread": 0.01,
                "book": {
                    "bids": [[0.49, 400]],
                    "asks": [[0.51, 200]],
                    "tick_size": "0.01",
                    "min_order_size": "10",
                },
            }
        ]
    )

    assert features[0].minimum_tick_size == pytest.approx(0.01)
    assert features[0].minimum_order_size == pytest.approx(10.0)

def test_parse_market_features_uses_executable_clob_asks_for_buy_all_parity() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-clob-underround",
                    "outcomes": ["Yes", "No"],
                    # Gamma says fairly priced; CLOB asks are executable underround.
                    "outcome_prices": ["0.50", "0.50"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {"book": {"bids": [[0.48, 100]], "asks": [[0.49, 100]]}, "midpoint": 0.485, "spread": 0.01},
                    "tok-no": {"book": {"bids": [[0.49, 100]], "asks": [[0.50, 100]]}, "midpoint": 0.495, "spread": 0.01},
                },
            }
        ]
    )

    assert [feature.outcome_parity_gap_bps for feature in features] == [pytest.approx(-100.0), pytest.approx(-100.0)]


def test_parse_market_features_does_not_use_gamma_prices_for_parity_without_complete_clob_books() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-gamma-false-parity",
                    "outcomes": ["Yes", "No"],
                    # Gamma would look like +400 bps, but one token has no executable ask/bid.
                    "outcome_prices": ["0.52", "0.52"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {"book": {"bids": [[0.51, 100]], "asks": [[0.53, 100]]}, "midpoint": 0.52, "spread": 0.02},
                    "tok-no": {"book": {"bids": [], "asks": [[0.50, 100]]}, "midpoint": 0.50, "spread": 0.0},
                },
            }
        ]
    )

    assert {feature.outcome_parity_gap_bps for feature in features} == {0.0}


@pytest.mark.parametrize(
    "invalid_level",
    [
        pytest.param([1.20, 100], id="greater-than-one"),
        pytest.param({"size": 999}, id="missing-price-dict"),
        pytest.param([], id="empty-level"),
        pytest.param("bad", id="malformed-level"),
    ],
)
def test_parse_market_features_fail_closed_on_invalid_token_book_prices_for_parity(invalid_level: object) -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-invalid-token-book-parity",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.50", "0.50"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {
                        "book": {"bids": [invalid_level, [0.60, 100]], "asks": [[0.60, 100]]},
                        "midpoint": 0.55,
                        "spread": 0.10,
                    },
                    "tok-no": {
                        "book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]},
                        "midpoint": 0.31,
                        "spread": 0.22,
                    },
                },
            }
        ]
    )

    assert len(features) == 2
    assert {feature.outcome_parity_gap_bps for feature in features} == {0.0}


def test_parse_market_features_fail_closed_on_invalid_token_book_sizes_for_parity() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-invalid-token-book-size-parity",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.50", "0.50"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {
                        "book": {"bids": [[0.60, 0], [0.59, 100]], "asks": [[0.60, 100]]},
                        "midpoint": 0.55,
                        "spread": 0.10,
                    },
                    "tok-no": {
                        "book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]},
                        "midpoint": 0.31,
                        "spread": 0.22,
                    },
                },
            }
        ]
    )

    assert len(features) == 2
    assert {feature.outcome_parity_gap_bps for feature in features} == {0.0}
    by_token = {feature.token_id: feature for feature in features}
    assert by_token["tok-yes"].book_depth_notional == 0.0
    assert by_token["tok-yes"].bid_book_levels == ()
    assert by_token["tok-yes"].ask_book_levels == ()
    assert by_token["tok-no"].book_depth_notional > 0.0


def test_parse_market_features_fail_closed_on_crossed_token_book_for_parity() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-crossed-token-book-parity",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.50", "0.50"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {
                        "book": {"bids": [[0.60, 100]], "asks": [[0.55, 100]]},
                        "midpoint": 0.575,
                        "spread": 0.0,
                    },
                    "tok-no": {
                        "book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]},
                        "midpoint": 0.46,
                        "spread": 0.0,
                    },
                },
            }
        ]
    )

    assert len(features) == 2
    assert {feature.outcome_parity_gap_bps for feature in features} == {0.0}


def test_parse_scenario_snapshot_fail_closes_explicit_parity_on_invalid_book_price() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {"id": "m-explicit-invalid-parity", "outcome_prices": ["0.5", "0.5"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [{"size": 999}, [0.49, 100]],
                "asks": [[0.51, 100]],
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_fail_closes_explicit_parity_on_invalid_book_size() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {"id": "m-explicit-invalid-size-parity", "outcome_prices": ["0.5", "0.5"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [[0.49, 0], [0.48, 100]],
                "asks": [[0.51, 100]],
            },
        }
    )

    assert snap.bid_book_levels == ()
    assert snap.ask_book_levels == ()
    assert snap.book_depth_notional == 0.0
    assert snap.orderbook_imbalance_ratio == 0.0
    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_fail_closes_explicit_parity_on_invalid_token_book_price() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-explicit-invalid-token-parity",
                "outcomes": ["Yes", "No"],
                "outcome_prices": ["0.5", "0.5"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [[0.49, 100]],
                "asks": [[0.51, 100]],
            },
            "token_data": {
                "tok-yes": {"book": {"bids": [[1.20, 100]], "asks": [[0.60, 100]]}},
                "tok-no": {"book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]}},
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_fail_closes_explicit_parity_on_incomplete_token_book() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-explicit-incomplete-token-parity",
                "outcomes": ["Yes", "No"],
                "outcome_prices": ["0.5", "0.5"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [[0.49, 100]],
                "asks": [[0.51, 100]],
            },
            "token_data": {
                "tok-yes": {"book": {"bids": [[0.60, 100]], "asks": []}},
                "tok-no": {"book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]}},
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_fail_closes_explicit_parity_on_crossed_token_book() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-explicit-crossed-token-parity",
                "outcomes": ["Yes", "No"],
                "outcome_prices": ["0.5", "0.5"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [[0.49, 100]],
                "asks": [[0.51, 100]],
            },
            "token_data": {
                "tok-yes": {"book": {"bids": [[0.60, 100]], "asks": [[0.55, 100]]}},
                "tok-no": {"book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]}},
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_fail_closes_token_data_fallback_on_malformed_book_side() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {"id": "m-token-fallback-invalid-side", "outcome_prices": ["0.5", "0.5"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "token_data": {
                "tok-yes": {"book": {"bids": "bad", "asks": [[0.53, 100]]}},
                "tok-no": {"book": {"bids": [[0.47, 100]], "asks": [[0.49, 100]]}},
            },
        }
    )

    assert snap.bid_book_levels == ()
    assert snap.ask_book_levels == ()
    assert snap.book_depth_notional == 0.0
    assert snap.orderbook_imbalance_ratio == 0.0


def test_parse_scenario_snapshot_fail_closes_explicit_parity_without_token_data() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-explicit-missing-token-data-parity",
                "outcomes": ["Yes", "No"],
                "outcome_prices": ["0.5", "0.5"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [[0.49, 100]],
                "asks": [[0.51, 100]],
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_ignores_user_supplied_explicit_parity_trust_marker() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {
                "id": "m-explicit-spoofed-trust-parity",
                "outcomes": ["Yes", "No"],
                "outcome_prices": ["0.5", "0.5"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "_executable_outcome_parity_gap_trusted": True,
            "book": {
                "bids": [[0.49, 100]],
                "asks": [[0.51, 100]],
            },
            "token_data": {
                "tok-yes": {"book": {"bids": [[0.60, 100]], "asks": []}},
                "tok-no": {"book": {"bids": [[0.50, 100]], "asks": [[0.42, 100]]}},
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 0.0


def test_parse_scenario_snapshot_preserves_explicit_parity_when_book_prices_are_valid() -> None:
    snap = parse_scenario_snapshot(
        {
            "market": {"id": "m-explicit-valid-parity", "outcome_prices": ["0.5", "0.5"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "executable_outcome_parity_gap_bps": 250.0,
            "book": {
                "bids": [[0.49, 100]],
                "asks": [[0.51, 100]],
            },
        }
    )

    assert snap.outcome_parity_gap_bps == 250.0
