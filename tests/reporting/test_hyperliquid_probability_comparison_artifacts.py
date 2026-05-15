import pytest

from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeRow
from src.reporting.hyperliquid_probability_artifacts import build_hyperliquid_probability_artifact
from src.reporting.hyperliquid_probability_comparison_artifacts import build_hyperliquid_probability_comparison_artifact
from src.venues.models import NormalizedOrderBook, OutcomeContractKey


def _row(
    *,
    side: int = 0,
    bids=None,
    asks=None,
    executable: bool = True,
    outcome_id: int = 42,
    normalized_event_id: str = "hyperliquid:HYPE:20260310-1100:34.5:3m",
    underlying: str = "HYPE",
    target_price: float = 34.5,
) -> HyperliquidOutcomeRow:
    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=outcome_id,
        side=side,
        normalized_event_id=normalized_event_id,
        underlying=underlying,
        expiry_ts_utc=1773133200,
        target_price=target_price,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = None
    if bids is not None or asks is not None:
        book = NormalizedOrderBook.from_levels(
            venue="hyperliquid",
            asset_id=str(key.asset_id),
            bids=bids or [],
            asks=asks or [],
            snapshot_ts_ms=1773133100000,
        )
    return HyperliquidOutcomeRow(
        contract_key=key,
        book=book,
        executable_evidence=executable,
        block_reason=None if executable else "one_sided_or_empty_book",
    )


def _report(rows: list[HyperliquidOutcomeRow]) -> HyperliquidOutcomeIngestReport:
    return HyperliquidOutcomeIngestReport(
        rows=rows,
        hyperliquid_outcomes_seen=len(rows),
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=sum(1 for row in rows if row.executable_evidence),
        hyperliquid_books_one_sided=sum(1 for row in rows if not row.executable_evidence),
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )


def test_hyperliquid_probability_comparison_reports_available_market_gaps_without_signals() -> None:
    report = _report([_row(bids=[{"px": "0.49", "sz": "100"}], asks=[{"px": "0.51", "sz": "100"}])])
    probability_artifact = build_hyperliquid_probability_artifact(
        report,
        spot_price=35.0,
        annualized_volatility=0.8,
        now_ts_utc=1773046800.0,
    )

    artifact = build_hyperliquid_probability_comparison_artifact(probability_artifact, report)

    assert artifact["schema"] == "hyperliquid_probability_market_comparison_v1"
    assert artifact["advisory_only"] is True
    assert artifact["compare_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["generates_signals"] is False
    assert artifact["all_mids_executable_evidence"] is False
    assert artifact["row_count"] == 1
    assert artifact["available_count"] == 1
    assert artifact["unavailable_count"] == 0

    comparison = artifact["rows"][0]
    assert comparison["status"] == "available"
    assert comparison["venue"] == "hyperliquid"
    assert comparison["asset_id"] == "100000420"
    assert comparison["forecast_probability"] == pytest.approx(
        probability_artifact["rows"][0]["probability_diagnostic"]["forecast_probability"]
    )
    assert comparison["market_mid_probability"] == pytest.approx(0.50)
    assert comparison["best_bid"] == pytest.approx(0.49)
    assert comparison["best_ask"] == pytest.approx(0.51)
    assert comparison["forecast_minus_mid_bps"] == pytest.approx(
        round((comparison["forecast_probability"] - 0.50) * 10_000, 6)
    )
    assert comparison["buy_gap_bps"] == pytest.approx(round((comparison["forecast_probability"] - 0.51) * 10_000, 6))
    assert comparison["sell_gap_bps"] == pytest.approx(round((0.49 - comparison["forecast_probability"]) * 10_000, 6))
    assert comparison["price_source"] == "best_bid_ask_depth"
    assert comparison["advisory_only"] is True
    assert comparison["not_for_runtime_policy"] is True


def test_hyperliquid_probability_comparison_marks_after_cost_edge_with_explicit_margin() -> None:
    report = _report([_row(bids=[{"px": "0.49", "sz": "100"}], asks=[{"px": "0.51", "sz": "100"}])])
    probability_artifact = build_hyperliquid_probability_artifact(
        report,
        spot_price=35.0,
        annualized_volatility=0.8,
        now_ts_utc=1773046800.0,
    )

    artifact = build_hyperliquid_probability_comparison_artifact(
        probability_artifact,
        report,
        uncertainty_margin_bps=50.0,
    )

    comparison = artifact["rows"][0]
    assert artifact["positive_after_cost_count"] == 1
    assert artifact["uncertainty_margin_bps"] == 50.0
    assert comparison["uncertainty_margin_bps"] == 50.0
    assert comparison["positive_after_cost"] is True
    assert comparison["positive_after_cost_side"] == "buy"
    assert comparison["after_cost_edge_bps"] == pytest.approx(comparison["buy_gap_bps"] - 50.0)
    assert comparison["advisory_only"] is True
    assert comparison["not_for_runtime_policy"] is True


def test_hyperliquid_probability_comparison_fails_closed_on_missing_probability_or_book() -> None:
    rows = [
        _row(side=0, bids=[{"px": "0.49", "sz": "100"}], asks=[] , executable=False),
        _row(side=1, bids=[{"px": "0.48", "sz": "100"}], asks=[{"px": "0.52", "sz": "100"}]),
    ]
    report = _report(rows)
    probability_artifact = build_hyperliquid_probability_artifact(
        report,
        spot_price=None,
        annualized_volatility=0.8,
        now_ts_utc=1773046800.0,
    )

    artifact = build_hyperliquid_probability_comparison_artifact(probability_artifact, report)

    assert artifact["available_count"] == 0
    assert artifact["unavailable_count"] == 2
    assert artifact["unavailable_reason_counts"] == {
        "invalid_spot_price": 2,
        "missing_executable_book_evidence": 1,
    }
    assert {row["status"] for row in artifact["rows"]} == {"unavailable"}
    assert all(row["forecast_probability"] is None for row in artifact["rows"])
    assert all(row["not_for_runtime_policy"] is True for row in artifact["rows"])


def test_hyperliquid_probability_comparison_requires_probability_artifact_guardrails() -> None:
    report = _report([_row(bids=[{"px": "0.49", "sz": "100"}], asks=[{"px": "0.51", "sz": "100"}])])
    probability_artifact = build_hyperliquid_probability_artifact(
        report,
        spot_price=35.0,
        annualized_volatility=0.8,
        now_ts_utc=1773046800.0,
    )
    probability_artifact["not_for_runtime_policy"] = False

    artifact = build_hyperliquid_probability_comparison_artifact(probability_artifact, report)

    assert artifact["available_count"] == 0
    assert artifact["unavailable_count"] == 1
    assert artifact["unavailable_reason_counts"] == {"source_guardrail_violation": 1}
    assert artifact["rows"][0]["status"] == "unavailable"
    assert artifact["rows"][0]["unavailable_reasons"] == ["source_guardrail_violation"]



def test_hyperliquid_probability_artifact_summarizes_provenance_and_runtime_guardrails() -> None:
    report = _report([_row(bids=[{"px": "0.49", "sz": "100"}], asks=[{"px": "0.51", "sz": "100"}])])

    artifact = build_hyperliquid_probability_artifact(
        report,
        spot_price=35.0,
        spot_price_source="oracle_snapshot:hype",
        annualized_volatility=0.8,
        annualized_volatility_source="realized_volatility:7d",
        now_ts_utc=1773046800.0,
        now_ts_utc_source="cycle_started_at",
    )

    assert artifact["available_count"] == 1
    assert artifact["probability_provenance_ready_count"] == 1
    assert artifact["probability_input_source_counts"] == {
        "annualized_volatility_source:realized_volatility:7d": 1,
        "now_ts_utc_source:cycle_started_at": 1,
        "spot_price_source:oracle_snapshot:hype": 1,
    }
    assert artifact["runtime_policy_probability_bridge_enabled"] is False
    row = artifact["rows"][0]
    assert row["probability_provenance_ready"] is True
    assert row["probability_input_provenance"] == {
        "spot_price_source": "oracle_snapshot:hype",
        "annualized_volatility_source": "realized_volatility:7d",
        "now_ts_utc_source": "cycle_started_at",
        "drift_source": "default_zero_drift",
    }
    assert row["forecast_probability_not_for_runtime_policy"] is True
    assert row["settlement_source"] == "hyperliquid_outcome_meta"
    assert row["best_bid"] == pytest.approx(0.49)
    assert row["best_ask"] == pytest.approx(0.51)
    assert row["depth_notional"] == pytest.approx(0.0)
    assert row["price_source"] == "best_bid_ask_depth"


def test_hyperliquid_probability_artifact_resolves_per_underlying_inputs_fail_closed() -> None:
    hype = _row(bids=[{"px": "0.49", "sz": "100"}], asks=[{"px": "0.51", "sz": "100"}])
    btc = _row(
        bids=[{"px": "0.48", "sz": "100"}],
        asks=[{"px": "0.52", "sz": "100"}],
        outcome_id=43,
        normalized_event_id="hyperliquid:BTC:20260310-1100:100000:3m",
        underlying="BTC",
        target_price=100000.0,
    )
    report = _report([hype, btc])

    artifact = build_hyperliquid_probability_artifact(
        report,
        spot_price={"HYPE": 35.0},
        spot_price_source={"HYPE": "oracle_snapshot:hype"},
        annualized_volatility={"HYPE": 0.8, "BTC": 0.55},
        annualized_volatility_source={"HYPE": "realized_volatility:hype:7d", "BTC": "realized_volatility:btc:7d"},
        now_ts_utc=1773046800.0,
        now_ts_utc_source="cycle_started_at",
    )

    assert artifact["available_count"] == 1
    assert artifact["unavailable_count"] == 1
    assert artifact["unavailable_reason_counts"] == {"invalid_spot_price": 1}
    assert artifact["probability_input_source_counts"] == {
        "annualized_volatility_source:realized_volatility:hype:7d": 1,
        "now_ts_utc_source:cycle_started_at": 1,
        "spot_price_source:oracle_snapshot:hype": 1,
    }
    hype_row, btc_row = artifact["rows"]
    assert hype_row["probability_provenance_ready"] is True
    assert hype_row["probability_input_provenance"]["spot_price_source"] == "oracle_snapshot:hype"
    assert btc_row["probability_provenance_ready"] is False
    assert btc_row["probability_diagnostic"]["unavailable_reasons"] == ["invalid_spot_price"]
