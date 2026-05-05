from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeRow
from src.reporting.venue_artifacts import build_venue_evidence_artifact
from src.venues.models import NormalizedOrderBook, OutcomeContractKey


def test_venue_artifact_combines_polymarket_and_hyperliquid_rows_without_runtime_policy() -> None:
    polymarket_bundle = {
        "market": {
            "id": "pm-1",
            "condition_id": "cond-1",
            "event_id": "event-1",
            "question": "Will HYPE be above 35?",
            "rules_text": "Polymarket rules.",
            "resolution_source": "Polymarket Resolution Source",
            "outcomes": ["Yes"],
            "clob_token_ids": ["pm-yes"],
            "token_outcome_map": {"pm-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "pm-yes": {
                "book": {
                    "bids": [{"price": "0.45", "size": "10"}],
                    "asks": [{"price": "0.47", "size": "10"}],
                }
            }
        },
    }
    hl_key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=7,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:35:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=35.0,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    hl_book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(hl_key.asset_id),
        bids=[{"px": "0.46", "sz": "9"}],
        asks=[{"px": "0.48", "sz": "9"}],
        snapshot_ts_ms=1,
    )
    hl_report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=hl_key, book=hl_book, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
    )

    artifact = build_venue_evidence_artifact(
        polymarket_bundles=[polymarket_bundle],
        hyperliquid_report=hl_report,
    )

    assert artifact["schema"] == "venue_evidence_v1"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["venue_counts"] == {"hyperliquid": 1, "polymarket": 1}
    assert artifact["executable_evidence_counts"] == {"hyperliquid": 1, "polymarket": 1}
    assert artifact["blocked_counts"] == {}
    assert [row["venue"] for row in artifact["rows"]] == ["polymarket", "hyperliquid"]
    assert all(row["advisory_only"] is True for row in artifact["rows"])
    assert all(row["not_for_runtime_policy"] is True for row in artifact["rows"])
    assert all(row["all_mids_executable_evidence"] is False for row in artifact["rows"])


def test_venue_artifact_reports_blocked_and_degraded_rows_as_evidence_quality() -> None:
    hl_key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=8,
        side=1,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:35:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=35.0,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    hl_report = HyperliquidOutcomeIngestReport(
        rows=[
            HyperliquidOutcomeRow(
                contract_key=hl_key,
                book=None,
                executable_evidence=False,
                block_reason="schema_miss:l2Book.levels",
            )
        ],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=0,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=1,
        schema_miss_counts={"l2Book.levels": 1},
        hyperliquid_degraded=True,
        hyperliquid_degradation_reasons=("schema_miss:l2Book.levels",),
    )

    artifact = build_venue_evidence_artifact(polymarket_bundles=[], hyperliquid_report=hl_report)

    assert artifact["venue_counts"] == {"hyperliquid": 1}
    assert artifact["executable_evidence_counts"] == {}
    assert artifact["blocked_counts"] == {"schema_miss:l2Book.levels": 1}
    assert artifact["hyperliquid_degraded"] is True
    assert artifact["hyperliquid_schema_miss_counts"] == {"l2Book.levels": 1}
    assert artifact["rows"][0]["quote_evidence_status"] == "blocked"
    assert artifact["rows"][0]["quote_block_reason"] == "schema_miss:l2Book.levels"


def test_venue_artifact_counts_crossed_polymarket_book_as_blocked_evidence() -> None:
    polymarket_bundle = {
        "market": {
            "id": "pm-crossed",
            "condition_id": "cond-crossed",
            "outcomes": ["Yes"],
            "clob_token_ids": ["pm-crossed"],
            "token_outcome_map": {"pm-crossed": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "pm-crossed": {
                "book": {
                    "bids": [{"price": "0.60", "size": "10"}],
                    "asks": [{"price": "0.55", "size": "10"}],
                }
            }
        },
    }

    artifact = build_venue_evidence_artifact(
        polymarket_bundles=[polymarket_bundle],
        hyperliquid_report=None,
    )

    assert artifact["executable_evidence_counts"] == {}
    assert artifact["blocked_counts"] == {"crossed_book": 1}
    assert artifact["rows"][0]["quote_evidence_status"] == "blocked"
    assert artifact["rows"][0]["quote_block_reason"] == "crossed_book"
    assert artifact["rows"][0]["mid_executable"] is None
    assert artifact["rows"][0]["spread_bps"] is None


def test_venue_artifact_counts_invalid_polymarket_book_size_as_blocked_evidence() -> None:
    polymarket_bundle = {
        "market": {
            "id": "pm-invalid-size",
            "condition_id": "cond-invalid-size",
            "outcomes": ["Yes"],
            "clob_token_ids": ["pm-invalid-size"],
            "token_outcome_map": {"pm-invalid-size": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "pm-invalid-size": {
                "book": {
                    "bids": [{"price": "0.45", "size": "10"}],
                    "asks": [{"price": "0.47", "size": "nan"}],
                }
            }
        },
    }

    artifact = build_venue_evidence_artifact(
        polymarket_bundles=[polymarket_bundle],
        hyperliquid_report=None,
    )

    assert artifact["executable_evidence_counts"] == {}
    assert artifact["blocked_counts"] == {"invalid_book_size": 1}
    assert artifact["rows"][0]["best_bid"] is None
    assert artifact["rows"][0]["best_ask"] is None
    assert artifact["rows"][0]["quote_block_reason"] == "invalid_book_size"
