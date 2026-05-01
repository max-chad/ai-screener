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
