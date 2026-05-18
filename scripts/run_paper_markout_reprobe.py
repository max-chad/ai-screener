#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import time
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

CLOB_BOOK_ENDPOINT = "https://clob.polymarket.com/book"
USER_AGENT = "ai-screener-paper-markout-reprobe/1.0"


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _levels(book: Mapping[str, Any], side: str) -> list[tuple[float, float]]:
    raw = book.get(side, [])
    if not isinstance(raw, list):
        return []
    levels: list[tuple[float, float]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        price = _finite_float(item.get("price"))
        size = _finite_float(item.get("size"))
        if price is None or size is None or price <= 0.0 or size <= 0.0:
            continue
        levels.append((price, size))
    return levels


def _best_bid(book: Mapping[str, Any]) -> tuple[float, float] | None:
    bids = _levels(book, "bids")
    return max(bids, key=lambda item: item[0]) if bids else None


def _best_ask(book: Mapping[str, Any]) -> tuple[float, float] | None:
    asks = _levels(book, "asks")
    return min(asks, key=lambda item: item[0]) if asks else None


def _book_timestamp_seconds(book: Mapping[str, Any], fallback: int) -> int:
    timestamp = _finite_float(book.get("timestamp"))
    if timestamp is None or timestamp <= 0.0:
        return fallback
    if timestamp > 10_000_000_000:
        timestamp /= 1000.0
    return int(timestamp)


def _markout_row_from_book(
    paper_row: Mapping[str, Any],
    book: Mapping[str, Any],
    *,
    collected_at_epoch_seconds: int,
) -> dict[str, Any]:
    side = str(paper_row.get("side") or "").strip().lower()
    token_id = str(paper_row.get("token_id") or "").strip()
    market_id = str(paper_row.get("market_id") or "").strip()
    condition_id = str(paper_row.get("condition_id") or book.get("market") or "").strip()
    if side == "buy":
        level = _best_bid(book)
        price_source = "public_clob_best_bid_conservative_exit"
    elif side == "sell":
        level = _best_ask(book)
        price_source = "public_clob_best_ask_conservative_exit"
    else:
        level = None
        price_source = "unsupported_side"

    row: dict[str, Any] = {
        "candidate_key": str(paper_row.get("candidate_key") or ""),
        "segment": str(paper_row.get("segment") or paper_row.get("family") or ""),
        "family": str(paper_row.get("family") or ""),
        "market_id": market_id,
        "condition_id": condition_id,
        "token_id": token_id,
        "trade_side": side,
        "side": side,
        "paper_decision_timestamp_utc": paper_row.get("decision_timestamp_utc"),
        "book_timestamp": book.get("timestamp"),
        "book_timestamp_epoch_seconds": _book_timestamp_seconds(book, collected_at_epoch_seconds),
        "collected_at_epoch_seconds": int(collected_at_epoch_seconds),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "trading_ready": False,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "markout_price_source": price_source,
        "capacity_source": "public_clob_top_of_book_notional",
    }
    if level is None:
        row["blockers"] = ["public_clob_markout_book_side_missing"]
        return row

    price, size = level
    notional = price * size
    row.update(
        {
            "reference_price": round(price, 8),
            "entry_price": round(price, 8),
            "capacity_notional_p10": round(notional, 8),
            "max_safe_order_size": round(notional, 8),
            "capacity_divergence_bps": 0.0,
            "top_of_book_size": round(size, 8),
            "blockers": [],
        }
    )
    return row


def build_markout_reprobe_artifact(
    *,
    paper_rows: Sequence[Mapping[str, Any]],
    books_by_token_id: Mapping[str, Mapping[str, Any]],
    collected_at_epoch_seconds: int,
    source_artifact: str,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    missing_books = 0
    for paper_row in paper_rows:
        token_id = str(paper_row.get("token_id") or "").strip()
        book = books_by_token_id.get(token_id)
        if not isinstance(book, Mapping):
            missing_books += 1
            continue
        rows.append(
            _markout_row_from_book(
                paper_row,
                book,
                collected_at_epoch_seconds=int(collected_at_epoch_seconds),
            )
        )
    blockers = []
    if missing_books:
        blockers.append("public_clob_book_missing_for_paper_rows")
    blocked_rows = sum(1 for row in rows if row.get("blockers"))
    return {
        "version": 1,
        "schema_version": "paper_markout_reprobe_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_to_load_funds": False,
        "ready_for_live_submit": False,
        "trading_ready": False,
        "source_artifact": source_artifact,
        "cycle_id": int(collected_at_epoch_seconds),
        "row_count": len(rows),
        "blocked_row_count": blocked_rows,
        "missing_book_count": missing_books,
        "blockers": blockers,
        "monetization_candidate_distribution_rows": rows,
    }


def _read_json(path: Path) -> Mapping[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    return payload if isinstance(payload, Mapping) else {}


def _latest_paper_execution_path(artifacts_dir: Path) -> Path:
    paths = sorted(
        artifacts_dir.glob("paper-only-canary-execution-*.json"),
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    )
    if not paths:
        raise SystemExit("paper_canary_execution_artifact_missing")
    return paths[-1]


def _fetch_public_book(token_id: str, *, timeout_seconds: float) -> Mapping[str, Any]:
    query = urllib.parse.urlencode({"token_id": token_id})
    request = urllib.request.Request(
        f"{CLOB_BOOK_ENDPOINT}?{query}",
        headers={"User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        payload = json.load(response)
    return payload if isinstance(payload, Mapping) else {}


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect targeted public CLOB markouts for latest paper-only canary rows.")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("data/observe/artifacts"))
    parser.add_argument("--paper-artifact", type=Path, default=None)
    parser.add_argument("--timeout-seconds", type=float, default=10.0)
    args = parser.parse_args()

    artifacts_dir = args.artifacts_dir
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    paper_path = args.paper_artifact or _latest_paper_execution_path(artifacts_dir)
    paper_payload = _read_json(paper_path)
    raw_rows = paper_payload.get("rows", [])
    paper_rows = [row for row in raw_rows if isinstance(row, Mapping)] if isinstance(raw_rows, list) else []
    collected_at = int(time.time())
    books: dict[str, Mapping[str, Any]] = {}
    for row in paper_rows:
        token_id = str(row.get("token_id") or "").strip()
        if token_id and token_id not in books:
            books[token_id] = _fetch_public_book(token_id, timeout_seconds=args.timeout_seconds)
    artifact = build_markout_reprobe_artifact(
        paper_rows=paper_rows,
        books_by_token_id=books,
        collected_at_epoch_seconds=collected_at,
        source_artifact=paper_path.name,
    )
    out_path = artifacts_dir / f"paper-markout-reprobe-{collected_at}.json"
    out_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"artifact": str(out_path), "rows": artifact["row_count"], "blockers": artifact["blockers"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
