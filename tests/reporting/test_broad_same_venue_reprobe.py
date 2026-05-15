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
