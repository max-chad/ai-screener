from __future__ import annotations

from typing import Any, cast

from src.signals.crypto_outcome_pricing import build_crypto_outcome_pricing_artifact


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "venue": "hyperliquid",
        "venue_market_id": "hl-outcome-1",
        "venue_token_id": "1000010",
        "asset_id": "1000010",
        "normalized_event_id": "hyperliquid|btc|2026-06-01|100000",
        "side": "above",
        "underlying": "BTC",
        "expiry_ts_utc": 1_780_000_000,
        "target_price": 100_000.0,
        "settlement_source": "hyperliquid_outcome_meta",
        "contract_class": "priceBinary",
        "executable_evidence": True,
        "block_reason": None,
        "best_bid": 0.41,
        "best_ask": 0.44,
        "depth_notional": 500.0,
        "probability_diagnostic": {
            "status": "available",
            "forecast_probability": 0.51,
            "probability_provenance_ready": True,
            "input_provenance": {
                "spot_price_source": "hyperliquid_mid_snapshot:BTC",
                "annualized_volatility_source": "deribit_iv_snapshot:BTC",
                "now_ts_utc_source": "collector_clock",
                "drift_source": "default_zero_drift",
            },
            "price_model_inputs": {
                "spot_price": 101_000.0,
                "target_price": 100_000.0,
                "annualized_volatility": 0.7,
                "drift": 0.0,
                "time_to_expiry_years": 0.01,
            },
        },
    }
    row.update(overrides)
    return row


def test_crypto_outcome_pricing_emits_advisory_candidate_after_costs() -> None:
    artifact = build_crypto_outcome_pricing_artifact(
        cycle_id=301,
        probability_rows=[_row()],
        fee_bps=5.0,
        slippage_bps=10.0,
        resolution_risk_haircut_bps=20.0,
        min_edge_bps=100.0,
    )

    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["candidate_count"] == 1
    candidate = artifact["candidates"][0]
    assert candidate["candidate_key"] == "crypto_timestamp_binary_pricing|hyperliquid|hl-outcome-1|1000010|above"
    assert candidate["family"] == "crypto_timestamp_binary_pricing"
    assert candidate["expected_edge_after_costs_bps"] == 665.0
    assert candidate["public_source_provenance"] == "hyperliquid_mid_snapshot:BTC|deribit_iv_snapshot:BTC|collector_clock"
    assert candidate["price_source"] == "best_bid_ask_depth"
    assert candidate["advisory_only"] is True
    assert candidate["paper_execution_authorized"] is False


def test_crypto_outcome_pricing_blocks_missing_source_provenance_and_no_probability() -> None:
    bad_diag = cast(dict[str, Any], dict(cast(dict[str, Any], _row()["probability_diagnostic"])))
    bad_diag["status"] = "unavailable"
    bad_diag["forecast_probability"] = None
    bad_diag["probability_provenance_ready"] = False
    bad_diag["input_provenance"] = {
        "spot_price_source": "",
        "annualized_volatility_source": "deribit_iv_snapshot:BTC",
        "now_ts_utc_source": "collector_clock",
        "drift_source": "default_zero_drift",
    }

    artifact = build_crypto_outcome_pricing_artifact(
        cycle_id=302,
        probability_rows=[_row(probability_diagnostic=bad_diag)],
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {
        "edge_unavailable": 1,
        "missing_public_source_provenance": 1,
    }


def test_crypto_outcome_pricing_blocks_missing_identity_settlement_and_side_polarity() -> None:
    artifact = build_crypto_outcome_pricing_artifact(
        cycle_id=303,
        probability_rows=[
            _row(
                venue_market_id="",
                venue_token_id="",
                side="confidence",
                settlement_source="",
                expiry_ts_utc=None,
                target_price=None,
                executable_evidence=True,
            )
        ],
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {
        "missing_candidate_identity": 1,
        "missing_settlement_source": 1,
        "missing_target_or_expiry": 1,
        "side_polarity_unknown": 1,
    }


def test_crypto_outcome_pricing_reports_no_edge_after_costs() -> None:
    artifact = build_crypto_outcome_pricing_artifact(
        cycle_id=304,
        probability_rows=[_row(best_ask=0.505)],
        fee_bps=5.0,
        slippage_bps=10.0,
        resolution_risk_haircut_bps=20.0,
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["no_edge_count"] == 1
    assert artifact["no_edge_reason_counts"] == {"true_no_model_edge_after_costs": 1}
    assert artifact["no_edge_rows"][0]["paper_execution_authorized"] is False
    assert artifact["no_edge_rows"][0]["live_execution_authorized"] is False


def test_crypto_outcome_pricing_reports_no_edge_for_below_token_when_ask_is_too_high() -> None:
    artifact = build_crypto_outcome_pricing_artifact(
        cycle_id=305,
        probability_rows=[_row(side="below", venue_token_id="1000011", best_bid=0.90, best_ask=0.95)],
        fee_bps=0.0,
        slippage_bps=0.0,
        resolution_risk_haircut_bps=0.0,
        min_edge_bps=100.0,
    )

    assert artifact["candidate_count"] == 0
    assert artifact["no_edge_count"] == 1
    assert artifact["no_edge_reason_counts"] == {"true_no_model_edge_after_costs": 1}


def test_crypto_outcome_pricing_blocks_non_positive_expiry() -> None:
    artifact = build_crypto_outcome_pricing_artifact(
        cycle_id=306,
        probability_rows=[_row(expiry_ts_utc=0)],
    )

    assert artifact["candidate_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {"missing_target_or_expiry": 1}
