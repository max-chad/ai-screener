from __future__ import annotations

from src.reporting.broad_same_venue_reprobe import build_broad_same_venue_reprobe_artifact


def test_broad_same_venue_reprobe_builds_advisory_fresh_quote_rows() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=42,
        candidates=[
            {
                "candidate_key": "c1",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "adjusted_validation_score": 0.9,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_010_000,
        max_quote_age_ms=30_000,
    )

    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["candidate_count"] == 1
    assert artifact["fresh_quote_candidate_count"] == 1
    row = artifact["rows"][0]
    assert row["candidate_key"] == "c1"
    assert row["best_bid"] == 0.4
    assert row["best_ask"] == 0.42
    assert row["mid_price"] == 0.41
    assert row["spread_bps"] == 487.804878
    assert row["quote_age_ms"] == 10_000
    assert row["fresh_quote_ready"] is True
    assert row["blockers"] == []
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False


def test_broad_same_venue_reprobe_blocks_stale_or_missing_books_fail_closed() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=43,
        candidates=[
            {"candidate_key": "stale", "market_id": "m1", "token_id": "t1", "source_type": "official"},
            {"candidate_key": "missing", "market_id": "m2", "token_id": "t2", "source_type": "platform"},
            {"candidate_key": 123, "market_id": "m3", "token_id": "t3", "source_type": "official"},
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_090_000,
        max_quote_age_ms=30_000,
    )

    assert artifact["candidate_count"] == 3
    assert artifact["fresh_quote_candidate_count"] == 0
    assert artifact["blocker_counts"] == {
        "invalid_identity": 1,
        "missing_fresh_book": 1,
        "stale_quote_book": 1,
    }
    rows = {row["candidate_key"]: row for row in artifact["rows"]}
    assert rows["stale"]["fresh_quote_ready"] is False
    assert rows["stale"]["blockers"] == ["stale_quote_book"]
    assert rows["missing"]["blockers"] == ["missing_fresh_book"]
    assert all(row["paper_execution_authorized"] is False for row in artifact["rows"])
    assert all(row["live_execution_authorized"] is False for row in artifact["rows"])


def test_broad_same_venue_reprobe_adds_after_cost_and_fill_capacity_diagnostics() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=44,
        candidates=[
            {
                "candidate_key": "buy-edge",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability": 0.55,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_available": True,
                "fair_value_probability_advisory_only": True,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
                "taker_fee_bps": 25,
                "slippage_bps": 5,
                "adverse_selection_bps": 10,
            },
            {
                "candidate_key": "sell-edge",
                "market_id": "m2",
                "token_id": "t2",
                "trade_side": "sell",
                "source_type": "platform",
                "fair_value_probability": 0.35,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_available": True,
                "fair_value_probability_advisory_only": True,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
                "taker_fee_bps": 25,
                "slippage_bps": 5,
                "adverse_selection_bps": 10,
            },
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            },
            "t2": {
                "bids": [{"price": "0.48", "size": "12"}],
                "asks": [{"price": "0.50", "size": "9"}],
                "timestamp_ms": 1_700_000_000_000,
            },
        },
        observed_ts_ms=1_700_000_005_000,
    )

    assert artifact["fill_capacity_ready_count"] == 2
    assert artifact["fair_value_available_count"] == 2
    assert artifact["after_cost_edge_available_count"] == 2
    assert artifact["positive_after_cost_edge_count"] == 2
    assert artifact["total_top_of_book_capacity_notional"] == 9.12
    rows = {row["candidate_key"]: row for row in artifact["rows"]}
    assert rows["buy-edge"]["executable_price"] == 0.42
    assert rows["buy-edge"]["top_of_book_capacity_notional"] == 3.36
    assert rows["buy-edge"]["gross_edge_bps"] == 3095.238095
    assert rows["buy-edge"]["spread_cost_bps"] == 243.902439
    assert rows["buy-edge"]["total_probability_cost_bps"] == 283.902439
    assert rows["buy-edge"]["break_even_probability"] == 0.431924
    assert rows["buy-edge"]["probability_margin_bps"] == 1180.760976
    assert rows["buy-edge"]["net_ev_per_share"] == 0.118076
    assert rows["buy-edge"]["net_after_cost_edge_bps"] == 2811.335656
    assert rows["buy-edge"]["after_cost_edge_positive"] is True
    assert rows["sell-edge"]["executable_price"] == 0.48
    assert rows["sell-edge"]["top_of_book_capacity_notional"] == 5.76
    assert rows["sell-edge"]["gross_edge_bps"] == 2708.333333
    assert rows["sell-edge"]["spread_cost_bps"] == 204.081633
    assert rows["sell-edge"]["total_probability_cost_bps"] == 244.081633
    assert rows["sell-edge"]["break_even_probability"] == 0.468284
    assert rows["sell-edge"]["probability_margin_bps"] == 1182.840816
    assert rows["sell-edge"]["net_ev_per_share"] == 0.118284
    assert rows["sell-edge"]["net_after_cost_edge_bps"] == 2464.251701
    assert rows["sell-edge"]["after_cost_edge_positive"] is True
    assert artifact["after_cost_segment_rollups"] == {
        "unknown|buy": {
            "candidate_count": 1,
            "positive_after_cost_edge_count": 1,
            "mean_probability_margin_bps": 1180.760976,
            "mean_total_probability_cost_bps": 283.902439,
        },
        "unknown|sell": {
            "candidate_count": 1,
            "positive_after_cost_edge_count": 1,
            "mean_probability_margin_bps": 1182.840816,
            "mean_total_probability_cost_bps": 244.081633,
        },
    }
    assert all(row["paper_execution_authorized"] is False for row in artifact["rows"])
    assert all(row["live_execution_authorized"] is False for row in artifact["rows"])


def test_broad_same_venue_reprobe_adds_fill_realism_capacity_labels() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=445,
        candidates=[
            {
                "candidate_key": "supported",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "requested_notional": 5.0,
                "max_spread_bps": 600,
                "max_depth_utilization": 0.6,
            },
            {
                "candidate_key": "wide-thin",
                "market_id": "m2",
                "token_id": "t2",
                "trade_side": "buy",
                "requested_notional": 8.0,
                "max_spread_bps": 300,
                "max_depth_utilization": 0.45,
            },
            {
                "candidate_key": "missing-request",
                "market_id": "m3",
                "token_id": "t3",
                "trade_side": "sell",
            },
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.49", "size": "100"}],
                "asks": [{"price": "0.50", "size": "20"}, {"price": "0.51", "size": "20"}],
                "timestamp_ms": 1_700_000_000_000,
            },
            "t2": {
                "bids": [{"price": "0.40", "size": "20"}],
                "asks": [{"price": "0.45", "size": "10"}],
                "timestamp_ms": 1_700_000_000_000,
            },
            "t3": {
                "bids": [{"price": "0.60", "size": "10"}],
                "asks": [{"price": "0.62", "size": "10"}],
                "timestamp_ms": 1_700_000_000_000,
            },
        },
        observed_ts_ms=1_700_000_001_000,
    )

    rows = {row["candidate_key"]: row for row in artifact["rows"]}
    assert artifact["fill_realism_label_counts"] == {
        "capacity_constrained": 1,
        "capacity_supported": 1,
        "missing_fill_capacity_inputs": 1,
    }
    assert artifact["capacity_supported_count"] == 1
    assert rows["supported"]["fill_realism_label"] == "capacity_supported"
    assert rows["supported"]["requested_notional"] == 5.0
    assert rows["supported"]["executable_notional"] == 5.0
    assert rows["supported"]["capacity_depth_notional"] == 20.2
    assert rows["supported"]["fill_ratio"] == 1.0
    assert rows["supported"]["depth_utilization"] == 0.247525
    assert rows["supported"]["fill_realism_blockers"] == []
    assert rows["wide-thin"]["fill_realism_label"] == "capacity_constrained"
    assert rows["wide-thin"]["executable_notional"] == 4.5
    assert rows["wide-thin"]["fill_ratio"] == 0.5625
    assert rows["wide-thin"]["fill_realism_blockers"] == [
        "wide_spread",
        "thin_book",
        "high_depth_utilization",
    ]
    assert rows["missing-request"]["fill_realism_label"] == "missing_fill_capacity_inputs"
    assert rows["missing-request"]["fill_realism_blockers"] == ["missing_requested_notional"]
    assert all(row["paper_execution_authorized"] is False for row in artifact["rows"])
    assert all(row["live_execution_authorized"] is False for row in artifact["rows"])


def test_broad_same_venue_reprobe_diagnostics_fail_closed_without_probability_or_fee() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=45,
        candidates=[
            {"candidate_key": "missing-prob", "market_id": "m1", "token_id": "t1", "trade_side": "buy", "source_type": "official", "taker_fee_bps": 25},
            {
                "candidate_key": "missing-fee",
                "market_id": "m2",
                "token_id": "t2",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability": 0.55,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_available": True,
                "fair_value_probability_advisory_only": True,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
            },
        ],
        quote_books={
            "t1": {"bids": [{"price": "0.40", "size": "10"}], "asks": [{"price": "0.42", "size": "8"}], "timestamp_ms": 1_700_000_000_000},
            "t2": {"bids": [{"price": "0.40", "size": "10"}], "asks": [{"price": "0.42", "size": "8"}], "timestamp_ms": 1_700_000_000_000},
        },
        observed_ts_ms=1_700_000_005_000,
    )

    assert artifact["fresh_quote_candidate_count"] == 2
    assert artifact["fill_capacity_ready_count"] == 2
    assert artifact["fair_value_available_count"] == 1
    assert artifact["after_cost_edge_available_count"] == 0
    assert artifact["positive_after_cost_edge_count"] == 0
    rows = {row["candidate_key"]: row for row in artifact["rows"]}
    assert rows["missing-prob"]["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]
    assert rows["missing-fee"]["diagnostic_blockers"] == [
        "missing_taker_fee_bps",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]
    assert rows["missing-prob"]["net_after_cost_edge_bps"] is None
    assert rows["missing-fee"]["net_after_cost_edge_bps"] is None
    assert rows["missing-prob"]["after_cost_edge_positive"] is False
    assert rows["missing-fee"]["after_cost_edge_positive"] is False


def test_broad_same_venue_reprobe_requires_explicit_fair_value_probability() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=46,
        candidates=[
            {
                "candidate_key": "alias-prob",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "probability": 0.55,
                "forecast_probability": 0.56,
                "taker_fee_bps": 25,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_005_000,
    )

    row = artifact["rows"][0]
    assert row["fresh_quote_ready"] is True
    assert row["fill_capacity_ready"] is True
    assert row["fair_value_probability"] is None
    assert row["after_cost_edge_available"] is False
    assert row["after_cost_edge_positive"] is False
    assert row["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]
    assert artifact["after_cost_edge_available_count"] == 0
    assert artifact["positive_after_cost_edge_count"] == 0


def test_broad_same_venue_reprobe_requires_available_fair_value_provenance_flag() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=47,
        candidates=[
            {
                "candidate_key": "missing-available",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability": 0.55,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_advisory_only": True,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
                "taker_fee_bps": 25,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_005_000,
    )

    row = artifact["rows"][0]
    assert row["fair_value_probability_provenance_ready"] is False
    assert row["after_cost_edge_available"] is False
    assert row["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]
    assert artifact["fair_value_available_count"] == 0


def test_broad_same_venue_reprobe_surfaces_fair_value_unavailable_repair_diagnostics() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=48,
        candidates=[
            {
                "candidate_key": "needs-forecast-repair",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
                "fair_value_probability_repair_label": "run_market_baseline_calibration_shadow_experiment_offline",
                "taker_fee_bps": 25,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_005_000,
    )

    row = artifact["rows"][0]
    assert row["fresh_quote_ready"] is True
    assert row["fill_capacity_ready"] is True
    assert row["fair_value_probability_provenance_ready"] is False
    assert row["fair_value_probability_unavailable_reason"] == "no_accepted_forecast_scorecard_segments"
    assert row["fair_value_probability_repair_label"] == "run_market_baseline_calibration_shadow_experiment_offline"
    assert row["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]
    assert artifact["fair_value_unavailable_reason_counts"] == {"no_accepted_forecast_scorecard_segments": 1}
    assert artifact["fair_value_repair_label_counts"] == {"run_market_baseline_calibration_shadow_experiment_offline": 1}
    assert artifact["after_cost_edge_available_count"] == 0


def test_broad_same_venue_reprobe_requires_explicit_slippage_and_adverse_selection_allowances() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=49,
        candidates=[
            {
                "candidate_key": "missing-cost-allowances",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability": 0.55,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_available": True,
                "fair_value_probability_advisory_only": True,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
                "taker_fee_bps": 25,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_005_000,
    )

    row = artifact["rows"][0]
    assert row["fresh_quote_ready"] is True
    assert row["fair_value_probability_provenance_ready"] is True
    assert row["fill_capacity_ready"] is True
    assert row["diagnostic_blockers"] == ["missing_slippage_bps", "missing_adverse_selection_bps"]
    assert row["spread_cost_bps"] == 243.902439
    assert row["total_probability_cost_bps"] is None
    assert row["break_even_probability"] is None
    assert row["probability_margin_bps"] is None
    assert row["net_ev_per_share"] is None
    assert row["after_cost_edge_available"] is False
    assert row["after_cost_edge_positive"] is False
    assert artifact["after_cost_edge_available_count"] == 0
    assert artifact["after_cost_segment_rollups"] == {}


def test_broad_same_venue_reprobe_does_not_compute_ev_from_untrusted_fair_value_provenance() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=50,
        candidates=[
            {
                "candidate_key": "untrusted-fv",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability": 0.55,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_available": True,
                "fair_value_probability_advisory_only": False,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
                "taker_fee_bps": 25,
                "slippage_bps": 5,
                "adverse_selection_bps": 10,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_005_000,
    )

    row = artifact["rows"][0]
    assert row["fair_value_probability"] == 0.55
    assert row["fair_value_probability_provenance_ready"] is False
    assert row["diagnostic_blockers"] == ["missing_fair_value_probability"]
    assert row["gross_edge_bps"] is None
    assert row["net_after_cost_edge_bps"] is None
    assert row["break_even_probability"] is None
    assert row["probability_margin_bps"] is None
    assert row["net_ev_per_share"] is None
    assert row["after_cost_edge_available"] is False
    assert artifact["after_cost_edge_available_count"] == 0
    assert artifact["positive_after_cost_edge_count"] == 0
    assert artifact["after_cost_segment_rollups"] == {}


def test_broad_same_venue_reprobe_does_not_compute_ev_from_negative_cost_inputs() -> None:
    artifact = build_broad_same_venue_reprobe_artifact(
        cycle_id=51,
        candidates=[
            {
                "candidate_key": "negative-cost",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "fair_value_probability": 0.45,
                "fair_value_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "fair_value_probability_available": True,
                "fair_value_probability_advisory_only": True,
                "fair_value_probability_compare_only": True,
                "fair_value_probability_not_for_runtime_policy": True,
                "taker_fee_bps": 25,
                "slippage_bps": -1000,
                "adverse_selection_bps": 10,
            }
        ],
        quote_books={
            "t1": {
                "bids": [{"price": "0.40", "size": "10"}],
                "asks": [{"price": "0.42", "size": "8"}],
                "timestamp_ms": 1_700_000_000_000,
            }
        },
        observed_ts_ms=1_700_000_005_000,
    )

    row = artifact["rows"][0]
    assert row["diagnostic_blockers"] == ["missing_slippage_bps"]
    assert row["slippage_bps"] is None
    assert row["total_probability_cost_bps"] is None
    assert row["break_even_probability"] is None
    assert row["probability_margin_bps"] is None
    assert row["net_ev_per_share"] is None
    assert row["net_after_cost_edge_bps"] is None
    assert row["after_cost_edge_available"] is False
    assert artifact["after_cost_segment_rollups"] == {}
