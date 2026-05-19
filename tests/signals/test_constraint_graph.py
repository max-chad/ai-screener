from __future__ import annotations

from src.signals.constraint_graph import (
    build_polymarket_constraint_graph_artifact,
    materialize_polymarket_constraint_graph_source_rows,
)


def _row(
    *,
    event_id: str = "event-btc-range",
    market_id: str,
    outcome_id: str,
    best_bid: float | None,
    best_ask: float | None,
    depth_notional: float = 25.0,
    relation_group: str = "btc-close-range",
    threshold: float | None = None,
    rules_source: str = "Coinbase BTC-USD index",
) -> dict[str, object]:
    return {
        "venue": "polymarket",
        "event_id": event_id,
        "market_id": market_id,
        "outcome_id": outcome_id,
        "outcome_label": outcome_id,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "depth_notional": depth_notional,
        "relation_group": relation_group,
        "threshold": threshold,
        "public_source_provenance": "polymarket_gamma_event",
        "rules_source": rules_source,
        "basket_complete": True,
        "expected_outcome_count": 3,
        "threshold_predicate": "gt",
        "quote_freshness_ready": True,
        "fill_replay_ready": False,
        "resolution_risk_status": "clear",
    }


def test_constraint_graph_emits_basket_underround_from_executable_asks() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=201,
        rows=[
            _row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30),
            _row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33),
            _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["candidate_count"] == 1
    candidate = artifact["candidates"][0]
    assert candidate["family"] == "constraint_violation"
    assert candidate["constraint_type"] == "multi_outcome_underround"
    assert candidate["candidate_key"] == "constraint_violation|polymarket|event-btc-range|btc-close-range|multi_outcome_underround"
    assert candidate["expected_edge_after_costs_bps"] == 600.0
    assert candidate["price_source"] == "best_bid_ask_depth"
    assert candidate["advisory_only"] is True
    assert candidate["not_for_runtime_policy"] is True
    assert candidate["paper_execution_authorized"] is False


def test_constraint_graph_classifies_named_resolution_source_as_clear_but_blocks_generic_source() -> None:
    named = build_polymarket_constraint_graph_artifact(
        cycle_id=208,
        rows=[
            _row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30, rules_source="Coinbase BTC-USD index"),
            _row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33, rules_source="Coinbase BTC-USD index"),
            _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31, rules_source="Coinbase BTC-USD index"),
        ],
        min_edge_bps=100.0,
    )
    assert named["candidate_count"] == 1
    named_candidate = named["candidates"][0]
    assert named_candidate["resolution_risk_status"] == "clear"
    assert named_candidate["resolution_source_name"] == "Coinbase BTC-USD index"

    generic = build_polymarket_constraint_graph_artifact(
        cycle_id=209,
        rows=[
            _row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30, rules_source="polymarket gamma placeholder"),
            _row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33, rules_source="polymarket gamma placeholder"),
            _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31, rules_source="polymarket gamma placeholder"),
        ],
        min_edge_bps=100.0,
    )
    assert generic["candidate_count"] == 0
    assert generic["blocked_count"] == 1
    generic_blocked = generic["blocked_rows"][0]
    assert generic_blocked["blockers"] == ["generic_rules_provenance"]
    assert generic["blocker_counts"] == {"generic_rules_provenance": 1}
    assert generic_blocked["paper_execution_authorized"] is False
    assert generic_blocked["live_execution_authorized"] is False


def test_constraint_graph_marks_fill_replay_ready_only_with_complete_row_level_replay_proof() -> None:
    rows = [
        _row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30, rules_source="Coinbase BTC-USD index"),
        _row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33, rules_source="Coinbase BTC-USD index"),
        _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31, rules_source="Coinbase BTC-USD index"),
    ]
    for row, price in zip(rows, (0.30, 0.33, 0.31), strict=True):
        row.update(
            {
                "fill_replay_ready": True,
                "fill_replay_source": "historical_order_book_replay",
                "fill_replay_price": price,
                "fill_replay_notional": 25.0,
            }
        )

    ready = build_polymarket_constraint_graph_artifact(cycle_id=210, rows=rows, min_edge_bps=100.0)
    ready_candidate = ready["candidates"][0]
    assert ready_candidate["fill_replay_ready"] is True
    assert ready_candidate["fill_replay_source"] == "historical_order_book_replay"
    assert ready_candidate["fill_replay_leg_count"] == 3
    assert ready_candidate["fill_replay_notional"] == 75.0

    missing_one_replay = [dict(row) for row in rows]
    missing_one_replay[1].pop("fill_replay_price")
    blocked = build_polymarket_constraint_graph_artifact(cycle_id=211, rows=missing_one_replay, min_edge_bps=100.0)
    blocked_candidate = blocked["candidates"][0]
    assert blocked_candidate["fill_replay_ready"] is False
    assert blocked_candidate["fill_replay_blocker"] == "missing_or_incomplete_fill_replay_evidence"

    non_string_source = [dict(row) for row in rows]
    non_string_source[0]["fill_replay_source"] = 123
    malformed = build_polymarket_constraint_graph_artifact(cycle_id=212, rows=non_string_source, min_edge_bps=100.0)
    malformed_candidate = malformed["candidates"][0]
    assert malformed_candidate["fill_replay_ready"] is False
    assert malformed_candidate["fill_replay_blocker"] == "missing_or_incomplete_fill_replay_evidence"


def test_constraint_graph_marks_manipulation_risk_low_only_with_complete_row_level_proof() -> None:
    rows = [
        _row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30, rules_source="Coinbase BTC-USD index"),
        _row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33, rules_source="Coinbase BTC-USD index"),
        _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31, rules_source="Coinbase BTC-USD index"),
    ]
    for row in rows:
        row.update(
            {
                "manipulation_risk_status": "low",
                "manipulation_risk_source": "order_book_self_trade_screen_v1",
                "wash_trading_check_passed": True,
                "thin_book_check_passed": True,
            }
        )

    ready = build_polymarket_constraint_graph_artifact(cycle_id=213, rows=rows, min_edge_bps=100.0)
    ready_candidate = ready["candidates"][0]
    assert ready_candidate["manipulation_risk_status"] == "low"
    assert ready_candidate["manipulation_risk_source"] == "order_book_self_trade_screen_v1"
    assert ready_candidate["manipulation_risk_leg_count"] == 3

    missing_proof = [dict(row) for row in rows]
    missing_proof[0]["manipulation_risk_source"] = "placeholder-source"
    blocked = build_polymarket_constraint_graph_artifact(cycle_id=214, rows=missing_proof, min_edge_bps=100.0)
    blocked_candidate = blocked["candidates"][0]
    assert blocked_candidate["manipulation_risk_status"] == "blocked"
    assert blocked_candidate["manipulation_risk_blocker"] == "missing_or_incomplete_manipulation_risk_evidence"


def test_constraint_graph_reports_no_edge_when_basket_is_clean_after_costs() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=202,
        rows=[
            _row(market_id="m-a", outcome_id="A", best_bid=0.31, best_ask=0.34),
            _row(market_id="m-b", outcome_id="B", best_bid=0.32, best_ask=0.35),
            _row(market_id="m-c", outcome_id="C", best_bid=0.30, best_ask=0.35),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["no_edge_count"] == 1
    assert artifact["no_edge_reason_counts"] == {"true_no_constraint_violation_after_costs": 1}


def test_constraint_graph_evaluates_binary_complement_pairs_as_no_edge_or_candidate() -> None:
    no_edge = build_polymarket_constraint_graph_artifact(
        cycle_id=215,
        rows=[
            _row(
                market_id="eth-up-down",
                outcome_id="Up",
                best_bid=0.50,
                best_ask=0.51,
                relation_group="eth-updown-5m",
                rules_source="https://data.chain.link/streams/eth-usd",
            ),
            _row(
                market_id="eth-up-down",
                outcome_id="Down",
                best_bid=0.49,
                best_ask=0.50,
                relation_group="eth-updown-5m",
                rules_source="https://data.chain.link/streams/eth-usd",
            ),
        ],
        min_edge_bps=100.0,
    )

    assert no_edge["candidate_count"] == 0
    assert no_edge["no_edge_count"] == 1
    assert no_edge["no_edge_rows"][0]["constraint_type"] == "binary_complement_underround"
    assert no_edge["no_edge_reason_counts"] == {"true_no_constraint_violation_after_costs": 1}

    candidate = build_polymarket_constraint_graph_artifact(
        cycle_id=216,
        rows=[
            _row(
                market_id="eth-up-down",
                outcome_id="Up",
                best_bid=0.45,
                best_ask=0.46,
                relation_group="eth-updown-5m",
                rules_source="https://data.chain.link/streams/eth-usd",
            ),
            _row(
                market_id="eth-up-down",
                outcome_id="Down",
                best_bid=0.42,
                best_ask=0.43,
                relation_group="eth-updown-5m",
                rules_source="https://data.chain.link/streams/eth-usd",
            ),
        ],
        min_edge_bps=100.0,
    )

    assert candidate["candidate_count"] == 1
    row = candidate["candidates"][0]
    assert row["constraint_type"] == "binary_complement_underround"
    assert row["expected_edge_after_costs_bps"] == 1100.0
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False


def test_constraint_graph_blocks_binary_complement_pairs_without_rules_provenance() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=217,
        rows=[
            _row(market_id="eth-up-down", outcome_id="Up", best_bid=0.45, best_ask=0.46, relation_group="eth-updown-5m", rules_source=""),
            _row(market_id="eth-up-down", outcome_id="Down", best_bid=0.42, best_ask=0.43, relation_group="eth-updown-5m", rules_source=""),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocked_rows"][0]["constraint_type"] == "binary_complement_underround"
    assert artifact["blocker_counts"] == {"missing_rules_provenance": 1}


def test_constraint_graph_blocks_binary_complement_without_exact_binary_pair_evidence() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=218,
        rows=[
            _row(
                market_id="market-a",
                outcome_id="Team A",
                best_bid=0.45,
                best_ask=0.46,
                relation_group="shared-event-group",
                rules_source="Official League Result",
            ),
            _row(
                market_id="market-b",
                outcome_id="Team B",
                best_bid=0.42,
                best_ask=0.43,
                relation_group="shared-event-group",
                rules_source="Official League Result",
            ),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocked_rows"][0]["constraint_type"] == "binary_complement_underround"
    assert artifact["blocker_counts"] == {"constraint_not_exact": 1}


def test_constraint_graph_blocks_basket_with_missing_executable_price() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=203,
        rows=[
            _row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30),
            _row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=None),
            _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {"missing_executable_price": 1}


def test_constraint_graph_emits_monotonic_threshold_violation() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=204,
        rows=[
            _row(
                market_id="btc-100k",
                outcome_id="BTC > 100k",
                best_bid=0.54,
                best_ask=0.57,
                relation_group="btc-close-threshold",
                threshold=100_000.0,
            ),
            _row(
                market_id="btc-110k",
                outcome_id="BTC > 110k",
                best_bid=0.61,
                best_ask=0.64,
                relation_group="btc-close-threshold",
                threshold=110_000.0,
            ),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 1
    candidate = artifact["candidates"][0]
    assert candidate["constraint_type"] == "threshold_monotonicity_violation"
    assert candidate["expected_edge_after_costs_bps"] == 400.0
    assert candidate["long_market_id"] == "btc-100k"
    assert candidate["short_market_id"] == "btc-110k"


def test_constraint_graph_blocks_missing_identity_or_public_provenance() -> None:
    missing_identity = _row(market_id="", outcome_id="A", best_bid=0.28, best_ask=0.30)
    missing_provenance = dict(_row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33))
    missing_provenance["public_source_provenance"] = ""
    good = _row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31)

    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=205,
        rows=[missing_identity, missing_provenance, good],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {"missing_candidate_identity": 1, "missing_public_source_provenance": 1}


def test_constraint_graph_requires_complete_basket_metadata_before_underround_candidate() -> None:
    partial_rows = [
        dict(_row(market_id="m-a", outcome_id="A", best_bid=0.28, best_ask=0.30)),
        dict(_row(market_id="m-b", outcome_id="B", best_bid=0.31, best_ask=0.33)),
        dict(_row(market_id="m-c", outcome_id="C", best_bid=0.29, best_ask=0.31)),
    ]
    partial_rows[0]["basket_complete"] = False

    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=206,
        rows=partial_rows,
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {"constraint_not_exact": 1}


def test_constraint_graph_requires_threshold_predicate_polarity() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=207,
        rows=[
            dict(
                _row(
                    market_id="btc-100k",
                    outcome_id="BTC <= 100k",
                    best_bid=0.54,
                    best_ask=0.57,
                    relation_group="btc-close-threshold",
                    threshold=100_000.0,
                ),
                threshold_predicate="lte",
            ),
            dict(
                _row(
                    market_id="btc-110k",
                    outcome_id="BTC <= 110k",
                    best_bid=0.61,
                    best_ask=0.64,
                    relation_group="btc-close-threshold",
                    threshold=110_000.0,
                ),
                threshold_predicate="lte",
            ),
        ],
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {"side_polarity_unknown": 1}



def test_constraint_graph_materializes_source_rows_from_polymarket_bundles() -> None:
    artifact = materialize_polymarket_constraint_graph_source_rows(
        cycle_id=301,
        bundles=[
            {
                "market": {
                    "id": "market-a",
                    "event_id": "event-election",
                    "event_slug": "election-basket",
                    "outcomes": ["A", "B"],
                    "clob_token_ids": ["token-a", "token-b"],
                    "rules_text": "Resolves from the official election authority.",
                    "resolution_source": "Official Election Authority",
                    "basket_complete": True,
                    "expected_outcome_count": 2,
                },
                "token_data": {
                    "token-a": {"book": {"bids": [{"price": "0.31", "size": "20"}], "asks": [{"price": "0.33", "size": "15"}]}},
                    "token-b": {"book": {"bids": [{"price": "0.60", "size": "10"}], "asks": [{"price": "0.62", "size": "12"}]}},
                },
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            }
        ],
    )

    assert artifact["schema"] == "polymarket_constraint_graph_source_rows_v2"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["source_row_count"] == 2
    assert artifact["skipped_bundle_count"] == 0
    assert artifact["skipped_token_count"] == 0
    first = artifact["rows"][0]
    assert first["venue"] == "polymarket"
    assert first["event_id"] == "event-election"
    assert first["relation_group"] == "election-basket"
    assert first["market_id"] == "market-a"
    assert first["outcome_id"] == "token-a"
    assert first["outcome_label"] == "A"
    assert first["best_bid"] == 0.31
    assert first["best_ask"] == 0.33
    assert first["depth_notional"] == 4.95
    assert first["public_source_provenance"] == "polymarket_gamma_event"
    assert first["rules_source"] == "Official Election Authority"
    assert first["basket_complete"] is True
    assert first["expected_outcome_count"] == 2
    assert first["advisory_only"] is True
    assert first["not_for_runtime_policy"] is True
    assert first["paper_execution_authorized"] is False
    assert first["live_execution_authorized"] is False


def test_constraint_graph_materializes_named_resolution_source_from_explicit_upstream_event_fields() -> None:
    artifact = materialize_polymarket_constraint_graph_source_rows(
        cycle_id=305,
        bundles=[
            {
                "market": {
                    "id": "market-chainlink",
                    "event_id": "event-chainlink",
                    "event_slug": "crypto-updown",
                    "outcomes": ["Up", "Down"],
                    "clob_token_ids": ["token-up", "token-down"],
                    "rules_text": "Rules mention Chainlink, but prose alone must not be proof.",
                    "events": [
                        {
                            "resolutionSource": "https://data.chain.link/streams/btc-usd",
                            "rules": "Nested rules text should remain diagnostic only.",
                        }
                    ],
                },
                "token_data": {
                    "token-up": {"book": {"bids": [{"price": "0.40", "size": "10"}], "asks": [{"price": "0.41", "size": "10"}]}},
                    "token-down": {"book": {"bids": [{"price": "0.55", "size": "10"}], "asks": [{"price": "0.56", "size": "10"}]}},
                },
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            }
        ],
    )

    assert artifact["schema"] == "polymarket_constraint_graph_source_rows_v2"
    assert artifact["rules_source_status_counts"] == {"named_resolution_source": 2}
    assert artifact["source_materialization_counts"] == {"explicit_upstream_named_resolution_source": 2}
    first = artifact["rows"][0]
    assert first["rules_source"] == "https://data.chain.link/streams/btc-usd"
    assert first["rules_source_status"] == "named_resolution_source"
    assert first["rules_source_materialization"] == "explicit_upstream_named_resolution_source"
    assert first["accepted_source_field"] == "events[0].resolutionSource"
    assert first["rules_text_available"] is True
    assert first["paper_execution_authorized"] is False
    assert first["live_execution_authorized"] is False



def test_constraint_graph_materializer_requires_executable_book_prices() -> None:
    artifact = materialize_polymarket_constraint_graph_source_rows(
        cycle_id=302,
        bundles=[
            {
                "market": {
                    "id": "market-a",
                    "event_id": "event-a",
                    "outcomes": ["A"],
                    "clob_token_ids": ["token-a"],
                    "outcome_prices": ["0.42"],
                    "rules_text": "rules",
                    "resolution_source": "official",
                },
                "token_data": {"token-a": {"book": {"bids": [], "asks": [{"price": "0.43", "size": "1"}]}}},
            },
            {
                "market": {
                    "id": "market-b",
                    "event_id": "event-b",
                    "outcomes": ["B"],
                    "clob_token_ids": ["token-b"],
                    "rules_text": "rules",
                    "resolution_source": "official",
                },
                "token_data": {"token-b": {"book": {"bids": [{"price": "0.7", "size": "1"}], "asks": [{"price": "0.6", "size": "1"}]}}},
            },
        ],
    )

    assert artifact["source_row_count"] == 0
    assert artifact["skipped_token_count"] == 2
    assert artifact["skip_reason_counts"] == {"non_executable_book": 2}


def test_constraint_graph_materializer_does_not_mint_rules_source_from_rules_text() -> None:
    artifact = materialize_polymarket_constraint_graph_source_rows(
        cycle_id=303,
        bundles=[
            {
                "market": {
                    "id": "market-a",
                    "event_id": "event-a",
                    "event_slug": "event-a-slug",
                    "outcomes": ["Yes", "No"],
                    "clob_token_ids": ["token-yes", "token-no"],
                    "rules_text": "This market resolves according to a public official source.",
                },
                "token_data": {
                    "token-yes": {"book": {"bids": [{"price": "0.40", "size": "10"}], "asks": [{"price": "0.41", "size": "10"}]}},
                    "token-no": {"book": {"bids": [{"price": "0.55", "size": "10"}], "asks": [{"price": "0.56", "size": "10"}]}},
                },
            }
        ],
    )

    assert artifact["source_row_count"] == 2
    assert artifact["rules_source_status_counts"] == {"missing_named_resolution_source": 2}
    first = artifact["rows"][0]
    assert first["rules_source"] == ""
    assert first["rules_source_status"] == "missing_named_resolution_source"
    assert first["rules_text_available"] is True
    assert first["rules_text_excerpt"] == "This market resolves according to a public official source."
    assert first["paper_execution_authorized"] is False
    assert first["live_execution_authorized"] is False


def test_constraint_graph_blocked_rows_include_fail_closed_rules_source_diagnostics() -> None:
    artifact = build_polymarket_constraint_graph_artifact(
        cycle_id=304,
        rows=[
            _row(
                event_id="event-a",
                market_id="market-a",
                outcome_id="Yes",
                best_bid=0.45,
                best_ask=0.46,
                relation_group="event-a-slug",
                rules_source="",
            )
            | {"rules_source_status": "missing_named_resolution_source", "rules_text_available": True},
            _row(
                event_id="event-a",
                market_id="market-a",
                outcome_id="No",
                best_bid=0.42,
                best_ask=0.43,
                relation_group="event-a-slug",
                rules_source="",
            )
            | {"rules_source_status": "missing_named_resolution_source", "rules_text_available": True},
        ],
        min_edge_bps=100.0,
    )

    blocked = artifact["blocked_rows"][0]
    assert blocked["blockers"] == ["missing_rules_provenance"]
    assert blocked["source_row_count"] == 2
    assert blocked["rules_source_status_counts"] == {"missing_named_resolution_source": 2}
    assert blocked["rules_text_available_count"] == 2
    assert blocked["paper_execution_authorized"] is False
    assert blocked["live_execution_authorized"] is False
