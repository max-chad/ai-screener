from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.reporting.probability_feature_snapshot import collect_probability_feature_snapshots


class FakePolymarketClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    def get_price_history(self, token_id: str, **kwargs: object) -> list[dict[str, object]]:
        self.calls.append(("get_price_history", (token_id,), kwargs))
        return [
            {"t": 100, "p": 0.44},
            {"t": 200, "p": 0.49},
        ]

    def get_book(self, token_id: str) -> dict[str, object]:
        self.calls.append(("get_book", (token_id,), {}))
        return {
            "bids": [{"price": "0.48", "size": "100"}],
            "asks": [{"price": "0.52", "size": "80"}],
            "minimum_tick_size": "0.01",
            "minimum_order_size": "5",
        }

    def get_clob_market_info(self, condition_id: str) -> dict[str, object]:
        self.calls.append(("get_clob_market_info", (condition_id,), {}))
        return {
            "minimum_tick_size": 0.01,
            "minimum_order_size": 5.0,
            "maker_base_fee": 0,
            "taker_base_fee": 0,
        }

    def get_trades(self, condition_id: str, limit: int = 50) -> list[dict[str, object]]:
        self.calls.append(("get_trades", (condition_id,), {"limit": limit}))
        return [
            {"side": "BUY", "price": "0.51", "size": "10", "timestamp": 190},
            {"side": "SELL", "price": "0.50", "size": "7", "timestamp": 195},
        ]


class FeaturePayloadClient(FakePolymarketClient):
    def __init__(
        self,
        *,
        price_history: list[dict[str, object]] | None = None,
        book: dict[str, object] | None = None,
        trades: list[dict[str, object]] | None = None,
    ) -> None:
        super().__init__()
        self.price_history = price_history
        self.book = book
        self.trades = trades

    def get_price_history(self, token_id: str, **kwargs: object) -> list[dict[str, object]]:
        if self.price_history is None:
            return super().get_price_history(token_id, **kwargs)
        self.calls.append(("get_price_history", (token_id,), kwargs))
        return self.price_history

    def get_book(self, token_id: str) -> dict[str, object]:
        if self.book is None:
            return super().get_book(token_id)
        self.calls.append(("get_book", (token_id,), {}))
        return self.book

    def get_trades(self, condition_id: str, limit: int = 50) -> list[dict[str, object]]:
        if self.trades is None:
            return super().get_trades(condition_id, limit=limit)
        self.calls.append(("get_trades", (condition_id,), {"limit": limit}))
        return self.trades


def _ready_queue_row() -> dict[str, object]:
    return {
        "parent_priority_tier": "P1",
        "segment_id": "family:momentum_exhaustion_reversal",
        "subsegment_id": "family:momentum_exhaustion_reversal|side:buy",
        "token_id_asset_id": "tok-ready",
        "condition_id": "cond-ready",
        "best_shadow_outcome_horizon": "30m",
        "best_shadow_outcome_net_markout_bps": 1282.05,
    }


def _single_snapshot(client: FakePolymarketClient) -> dict[str, object]:
    payload = collect_probability_feature_snapshots(
        [_ready_queue_row()],
        client=client,
        limit=1,
        price_history_interval="1d",
        price_history_fidelity=60,
        trades_limit=2,
    )
    return payload["snapshots"][0]


def test_collect_probability_feature_snapshots_uses_docs_aligned_token_and_condition_endpoints() -> None:
    client = FakePolymarketClient()
    queue_rows = [
        {
            "parent_priority_tier": "P1",
            "segment_id": "family:momentum_exhaustion_reversal",
            "subsegment_id": "family:momentum_exhaustion_reversal|side:buy",
            "token_id_asset_id": "tok-ready",
            "condition_id": "cond-ready",
            "best_shadow_outcome_horizon": "30m",
            "best_shadow_outcome_net_markout_bps": 1282.05,
        }
    ]

    payload = collect_probability_feature_snapshots(
        queue_rows,
        client=client,
        limit=1,
        price_history_interval="1d",
        price_history_fidelity=60,
        trades_limit=2,
    )

    assert payload["probability_feature_snapshot_version"] == 1
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["read_only_public_polymarket_data"] is True
    assert payload["live_submit_attempts"] == 0
    assert payload["snapshot_row_count"] == 1
    row = payload["snapshots"][0]
    assert row["parent_priority_tier"] == "P1"
    assert row["token_id_asset_id"] == "tok-ready"
    assert row["condition_id"] == "cond-ready"
    assert row["endpoint_statuses"] == {
        "prices_history_token": "ok",
        "book_token": "ok",
        "clob_market_info_condition": "ok",
        "trades_condition": "ok",
    }
    assert row["price_history_summary"]["point_count"] == 2
    assert row["price_history_summary"]["first_price"] == pytest.approx(0.44)
    assert row["price_history_summary"]["last_price"] == pytest.approx(0.49)
    assert row["price_history_summary"]["price_change_bps"] == pytest.approx(1136.363636, rel=1e-6)
    assert row["book_summary"]["best_bid"] == pytest.approx(0.48)
    assert row["book_summary"]["best_ask"] == pytest.approx(0.52)
    assert row["book_summary"]["spread_bps"] == pytest.approx(800.0)
    assert row["market_info_summary"]["minimum_tick_size"] == pytest.approx(0.01)
    assert row["trade_flow_summary"]["trade_count"] == 2
    assert row["trade_flow_summary"]["buy_count"] == 1
    assert row["trade_flow_summary"]["sell_count"] == 1
    assert row["collection_inputs"] == {
        "prices_history_market": "tok-ready",
        "book_token_id": "tok-ready",
        "clob_markets_condition_id": "cond-ready",
        "trades_market": "cond-ready",
    }

    assert client.calls == [
        ("get_price_history", ("tok-ready",), {"interval": "1d", "fidelity": 60}),
        ("get_book", ("tok-ready",), {}),
        ("get_clob_market_info", ("cond-ready",), {}),
        ("get_trades", ("cond-ready",), {"limit": 2}),
    ]


def test_collect_probability_feature_snapshots_blocks_invalid_book_price_without_executable_summary() -> None:
    client = FeaturePayloadClient(
        book={
            "bids": [{"price": "1.20", "size": "100"}],
            "asks": [{"price": "0.52", "size": "80"}],
        }
    )

    row = _single_snapshot(client)
    book = row["book_summary"]

    assert book["quote_block_reason"] == "invalid_book_price"
    assert book["executable_quote"] is False
    assert book["best_bid"] is None
    assert book["best_ask"] is None
    assert book["midpoint"] is None
    assert book["spread"] is None
    assert book["spread_bps"] is None


def test_collect_probability_feature_snapshots_blocks_invalid_book_size_without_executable_summary() -> None:
    client = FeaturePayloadClient(
        book={
            "bids": [{"price": "0.48", "size": "0"}],
            "asks": [{"price": "0.52", "size": "80"}],
        }
    )

    row = _single_snapshot(client)
    book = row["book_summary"]

    assert book["quote_block_reason"] == "invalid_book_size"
    assert book["executable_quote"] is False
    assert book["best_bid"] is None
    assert book["best_ask"] is None
    assert book["midpoint"] is None
    assert book["spread"] is None
    assert book["spread_bps"] is None


@pytest.mark.parametrize(
    ("book_payload", "expected_reason"),
    [
        (
            {"bids": [], "asks": [{"price": "0.52", "size": "80"}]},
            "one_sided_or_empty_book",
        ),
        (
            {
                "bids": [{"price": "0.55", "size": "100"}],
                "asks": [{"price": "0.52", "size": "80"}],
            },
            "crossed_book",
        ),
    ],
)
def test_collect_probability_feature_snapshots_reports_non_executable_book_blockers(
    book_payload: dict[str, object],
    expected_reason: str,
) -> None:
    client = FeaturePayloadClient(book=book_payload)

    row = _single_snapshot(client)
    book = row["book_summary"]

    assert book["quote_block_reason"] == expected_reason
    assert book["executable_quote"] is False
    assert book["midpoint"] is None
    assert book["spread"] is None
    assert book["spread_bps"] is None


def test_collect_probability_feature_snapshots_excludes_invalid_probability_history_rows() -> None:
    client = FeaturePayloadClient(
        price_history=[
            {"t": 100, "p": "0.20"},
            {"t": 200, "p": "1.20"},
            {"t": 300, "p": "0.40", "size": "0"},
            {"t": 400, "p": "0.50", "size": "3"},
        ]
    )

    row = _single_snapshot(client)
    history = row["price_history_summary"]

    assert history["point_count"] == 4
    assert history["finite_price_count"] == 2
    assert history["invalid_price_count"] == 1
    assert history["invalid_size_count"] == 1
    assert history["first_time"] == 100
    assert history["last_time"] == 400
    assert history["first_price"] == pytest.approx(0.20)
    assert history["last_price"] == pytest.approx(0.50)
    assert history["price_change_bps"] == pytest.approx(15000.0)


def test_collect_probability_feature_snapshots_excludes_invalid_probability_trade_rows() -> None:
    client = FeaturePayloadClient(
        trades=[
            {"side": "BUY", "price": "0.51", "size": "10", "timestamp": 190},
            {"side": "SELL", "price": "1.10", "size": "7", "timestamp": 195},
            {"side": "BUY", "price": "0.49", "size": "0", "timestamp": 200},
        ]
    )

    row = _single_snapshot(client)
    trades = row["trade_flow_summary"]

    assert trades["trade_count"] == 3
    assert trades["finite_price_count"] == 1
    assert trades["invalid_price_count"] == 1
    assert trades["invalid_size_count"] == 1
    assert trades["min_price"] == pytest.approx(0.51)
    assert trades["max_price"] == pytest.approx(0.51)
    assert trades["total_size"] == pytest.approx(10.0)


def test_collect_probability_feature_snapshots_skips_rows_missing_identifiers_without_network_calls() -> None:
    client = FakePolymarketClient()

    payload = collect_probability_feature_snapshots(
        [{"token_id_asset_id": "tok-only", "condition_id": ""}],
        client=client,
    )

    assert payload["snapshot_row_count"] == 0
    assert payload["skipped_row_count"] == 1
    assert payload["skipped_rows"][0]["skip_reason"] == "missing_token_or_condition_id"
    assert client.calls == []


def test_probability_feature_snapshot_cli_supports_script_path_invocation(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]

    result = subprocess.run(
        [
            sys.executable,
            "src/reporting/probability_feature_snapshot.py",
            str(tmp_path),
            "--limit",
            "0",
            "--format",
            "json",
        ],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(result.stdout)
    assert payload["probability_feature_snapshot_version"] == 1
    assert payload["advisory_only"] is True
    assert payload["snapshot_row_count"] == 0
