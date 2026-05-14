from src.validation.cross_venue_ev import build_cross_venue_ev_artifact


def _fee_mechanics(venue="polymarket", side="taker", source="artifacts/fees/polymarket-market-fees.json", verified="2026-05-14T00:00:00Z"):
    return {
        "venue": venue,
        "fee_schedule_id": f"{venue}:taker:market_fee",
        "fee_side": side,
        "fee_formula": "taker_fee_bps * matched_notional",
        "fee_currency": "probability_notional",
        "fee_rounding_mode": "not_applied_in_probability_diagnostic",
        "fee_minimum": 0.0,
        "settlement_fee": 0.0,
        "redemption_fee": 0.0,
        "gas_or_chain_cost_estimate": 0.0,
        "withdrawal_or_transfer_cost_if_applicable": 0.0,
        "rebate_bps": 0.0,
        "fee_source_url_or_artifact": source,
        "fee_last_verified_at": verified,
        "taker_fee_bps": 25.0,
    }


def _opportunity_row(**overrides):
    row = {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "price_source": "best_bid_ask_depth",
        "paper_trade_allowed": True,
        "blocked_reason": None,
        "equivalence_class": "EXACT",
        "arbitrage_type": "buy_left_sell_right",
        "buy_venue": "polymarket",
        "sell_venue": "hyperliquid",
        "buy_price": 0.48,
        "sell_price": 0.52,
        "fee_cost": 0.0025,
        "fee_bps": 25.0,
        "fee_source": "artifacts/fees/polymarket-market-fees.json",
        "fee_state": "market_fee",
        "fee_provenance_ready": True,
        "fee_provenance_reason": "ready",
        "fee_mechanics": _fee_mechanics(),
        "quote_freshness_ready": True,
        "quote_age_seconds": 1.0,
        "max_quote_age_seconds": 10.0,
        "after_cost_edge": 0.0375,
        "capacity_notional": 100.0,
    }
    row.update(overrides)
    return row


def test_cross_venue_ev_marks_exact_executable_positive_after_cost_rows() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "taker_fee_bps": 25.0,
            "rows": [_opportunity_row()],
        },
        min_after_cost_edge_bps=10.0,
    )

    assert artifact["schema"] == "cross_venue_ev_v1"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["generates_signals"] is False
    assert artifact["all_mids_executable_evidence"] is False
    assert artifact["requires_exact_equivalence"] is True
    assert artifact["source_schema"] == "cross_venue_outcome_arbitrage_v1"
    assert artifact["row_count"] == 1
    assert artifact["ev_available_count"] == 1
    assert artifact["positive_after_cost_count"] == 1
    assert artifact["blocked_count"] == 0
    assert artifact["blocked_reason_counts"] == {}
    [row] = artifact["rows"]
    assert row["ev_available"] is True
    assert row["positive_after_cost"] is True
    assert row["blocked_reason"] is None
    assert row["net_edge_bps"] == 375.0
    assert row["net_edge_per_share"] == 0.0375
    assert row["expected_net_notional_edge"] == 3.75
    assert row["fee_model_available"] is True
    assert row["paper_trade_allowed"] is True


def test_cross_venue_ev_blocks_non_exact_or_non_paper_rows_without_fabricating_ev() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(paper_trade_allowed=False, blocked_reason="non_exact_equivalence", equivalence_class="SOURCE_MISMATCH"),
                _opportunity_row(after_cost_edge=-0.001, fee_cost=0.001),
                _opportunity_row(fee_cost=None),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["positive_after_cost_count"] == 0
    assert artifact["blocked_count"] == 3
    assert artifact["blocked_reason_counts"] == {
        "missing_fee_model": 1,
        "non_exact_equivalence": 1,
        "non_positive_after_cost_edge": 1,
    }
    assert [row["ev_available"] for row in artifact["rows"]] == [False, False, False]
    assert artifact["rows"][0]["blocked_reason"] == "non_exact_equivalence"
    assert artifact["rows"][1]["blocked_reason"] == "non_positive_after_cost_edge"
    assert artifact["rows"][2]["blocked_reason"] == "missing_fee_model"


def test_cross_venue_ev_preserves_source_coverage_and_reason_taxonomy() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "pair_count": 7,
            "exact_pair_count": 3,
            "opportunity_count": 0,
            "blocked_reason_counts": {
                "non_exact_equivalence": 4,
                "stale_quote": 2,
                "insufficient_capacity": 1,
            },
            "rows": [
                _opportunity_row(after_cost_edge=-0.001, fee_cost=0.001),
                _opportunity_row(fee_cost=None),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["source_pair_count"] == 7
    assert artifact["source_exact_pair_count"] == 3
    assert artifact["source_opportunity_count"] == 0
    assert artifact["source_blocked_reason_counts"] == {
        "insufficient_capacity": 1,
        "non_exact_equivalence": 4,
        "stale_quote": 2,
    }
    assert artifact["coverage_reason_counts"] == {
        "insufficient_notional": 1,
        "missing_fee": 1,
        "negative_after_cost_edge": 1,
        "no_exact_equivalence": 4,
        "stale_quote": 2,
    }


def test_cross_venue_ev_requires_advisory_arbitrage_guardrails() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": False,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [_opportunity_row()],
        }
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocked_reason_counts"] == {"source_not_advisory_only": 1}
    assert artifact["rows"][0]["blocked_reason"] == "source_not_advisory_only"
    assert artifact["rows"][0]["not_for_runtime_policy"] is True



def test_cross_venue_ev_rejects_boolean_numeric_fields() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(
                    fee_cost=True,
                    after_cost_edge=True,
                    capacity_notional=True,
                )
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["positive_after_cost_count"] == 0
    assert artifact["blocked_reason_counts"] == {"missing_fee_model": 1}
    assert artifact["rows"][0]["blocked_reason"] == "missing_fee_model"
    assert artifact["rows"][0]["fee_model_available"] is False


def test_cross_venue_ev_blocks_fallback_and_missing_fee_provenance_even_with_positive_edge() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(fee_state="fallback_fee", fee_cost=0.0, after_cost_edge=0.05),
                _opportunity_row(fee_state="missing_fee", fee_cost=0.0, after_cost_edge=0.05),
                _opportunity_row(fee_state="known_zero_fee", fee_cost=0.0, after_cost_edge=0.05),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 1
    assert artifact["positive_after_cost_count"] == 1
    assert artifact["blocked_reason_counts"] == {"fallback_fee": 1, "missing_fee": 1}
    assert artifact["fee_state_counts"] == {"fallback_fee": 1, "known_zero_fee": 1, "missing_fee": 1}
    assert artifact["fee_provenance_blocked_count"] == 2
    assert [row["blocked_reason"] for row in artifact["rows"]] == ["fallback_fee", "missing_fee", None]
    assert [row["fee_provenance_ready"] for row in artifact["rows"]] == [False, False, True]




def test_cross_venue_ev_rejects_synthetic_or_incomplete_fee_mechanics() -> None:
    incomplete = _fee_mechanics()
    incomplete["fee_schedule_id"] = ""
    malformed_numeric = _fee_mechanics()
    malformed_numeric["settlement_fee"] = float("nan")
    malformed_fee_bps = _fee_mechanics()
    malformed_fee_bps["taker_fee_bps"] = True
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(
                    fee_source="fee_schedule_artifact",
                    fee_mechanics=_fee_mechanics(source="fee_schedule_artifact", verified="artifact_runtime"),
                ),
                _opportunity_row(fee_mechanics=incomplete),
                _opportunity_row(fee_mechanics=malformed_numeric),
                _opportunity_row(fee_bps=True, fee_mechanics=malformed_fee_bps),
                _opportunity_row(fee_bps=True),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["positive_after_cost_count"] == 0
    assert artifact["blocked_reason_counts"] == {"fee_provenance_not_ready": 5}
    assert [row["fee_provenance_ready"] for row in artifact["rows"]] == [False, False, False, False, False]

def test_cross_venue_ev_blocks_explicit_unready_fee_provenance_flag() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [_opportunity_row(fee_state="market_fee", fee_provenance_ready=False)],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["positive_after_cost_count"] == 0
    assert artifact["blocked_reason_counts"] == {"fee_provenance_not_ready": 1}
    assert artifact["coverage_reason_counts"] == {"missing_fee": 1}
    assert artifact["fee_state_counts"] == {"market_fee": 1}
    assert artifact["fee_provenance_blocked_count"] == 1
    assert artifact["rows"][0]["fee_provenance_ready"] is False


def test_cross_venue_ev_requires_complete_fee_mechanics_for_ready_fee_state() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(fee_mechanics={}),
                _opportunity_row(fee_mechanics=_fee_mechanics(side="unknown")),
                _opportunity_row(fee_mechanics=_fee_mechanics(source="fallback_config")),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["blocked_reason_counts"] == {"fee_provenance_not_ready": 3}
    assert artifact["coverage_reason_counts"] == {"missing_fee": 3}
    assert [row["fee_provenance_ready"] for row in artifact["rows"]] == [False, False, False]


def test_cross_venue_ev_requires_well_formed_fee_source_and_timestamp() -> None:
    malformed_source = _fee_mechanics(source="not-a-url-or-artifact")
    malformed_timestamp = _fee_mechanics(verified="not-a-timestamp")
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(fee_mechanics=malformed_source),
                _opportunity_row(fee_mechanics=malformed_timestamp),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["positive_after_cost_count"] == 0
    assert artifact["blocked_reason_counts"] == {"fee_provenance_not_ready": 2}
    assert artifact["fee_provenance_blocked_count"] == 2
    assert [row["fee_provenance_ready"] for row in artifact["rows"]] == [False, False]


def test_cross_venue_ev_strict_malformed_cost_inputs_block_explicitly() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(after_cost_edge="NaN"),
                _opportunity_row(after_cost_edge=True),
                _opportunity_row(capacity_notional=float("inf")),
                _opportunity_row(capacity_notional=0.0),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["blocked_reason_counts"] == {
        "missing_capacity": 2,
        "non_positive_after_cost_edge": 2,
    }
    assert artifact["coverage_reason_counts"] == {
        "insufficient_notional": 2,
        "negative_after_cost_edge": 2,
    }



def test_cross_venue_ev_requires_explicit_fresh_quote_evidence_for_positive_ev() -> None:
    artifact = build_cross_venue_ev_artifact(
        {
            "schema": "cross_venue_outcome_arbitrage_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "requires_exact_equivalence": True,
            "rows": [
                _opportunity_row(quote_freshness_ready=False),
                _opportunity_row(quote_age_seconds=30.0, max_quote_age_seconds=10.0),
                _opportunity_row(quote_age_seconds=None),
            ],
        },
        min_after_cost_edge_bps=0.0,
    )

    assert artifact["ev_available_count"] == 0
    assert artifact["positive_after_cost_count"] == 0
    assert artifact["blocked_reason_counts"] == {
        "missing_quote_freshness": 2,
        "stale_quote_freshness": 1,
    }
    assert artifact["coverage_reason_counts"] == {"stale_quote": 3}
    assert [row["quote_freshness_ready"] for row in artifact["rows"]] == [False, False, False]
    assert [row["blocked_reason"] for row in artifact["rows"]] == [
        "missing_quote_freshness",
        "stale_quote_freshness",
        "missing_quote_freshness",
    ]
