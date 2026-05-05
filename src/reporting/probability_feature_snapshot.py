from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterable, Mapping, Protocol, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.clients.polymarket_client import PolymarketClient
from src.clients.polymarket_constraints import (
    normalize_probability_book_levels,
    probability_book_payload_block_reason,
)
from src.reporting.cycle_artifacts import load_cycle_artifacts
from src.reporting.monetization_report import build_monetization_operator_report


class ProbabilityFeatureClient(Protocol):
    def get_price_history(self, token_id: str, **kwargs: object) -> list[dict[str, object]]: ...

    def get_book(self, token_id: str) -> dict[str, object]: ...

    def get_clob_market_info(self, condition_id: str) -> dict[str, object]: ...

    def get_trades(self, condition_id: str, limit: int = 50) -> list[dict[str, object]]: ...


def _text(value: object) -> str:
    return str(value or "").strip()


def _optional_float(value: object) -> float | None:
    try:
        if value is None or value == "":
            return None
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed != parsed or parsed in (float("inf"), float("-inf")):
        return None
    return parsed


def _optional_non_bool_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    return _optional_float(value)


def _optional_probability_price(value: object) -> float | None:
    parsed = _optional_non_bool_float(value)
    if parsed is None or not (0.0 < parsed <= 1.0):
        return None
    return parsed


def _optional_positive_size(value: object) -> float | None:
    parsed = _optional_non_bool_float(value)
    if parsed is None or parsed <= 0.0:
        return None
    return parsed


def _item_probability_price(
    row: Mapping[str, object],
    *,
    required: bool = False,
) -> tuple[float | None, bool]:
    saw_price = False
    for key in ("p", "price", "value"):
        if key not in row:
            continue
        raw = row.get(key)
        if raw in (None, ""):
            continue
        saw_price = True
        parsed = _optional_probability_price(raw)
        if parsed is not None:
            return parsed, False
    return None, required or saw_price


def _item_positive_size(
    row: Mapping[str, object],
    *,
    required: bool = False,
) -> tuple[float | None, bool]:
    for key in ("size", "s", "amount", "quantity"):
        if key not in row:
            continue
        parsed = _optional_positive_size(row.get(key))
        return parsed, parsed is None
    return None, required


def _item_time(row: Mapping[str, object]) -> object | None:
    for key in ("t", "timestamp", "time", "created_at", "createdAt"):
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def _price_history_summary(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    finite: list[tuple[Mapping[str, object], float]] = []
    invalid_price_count = 0
    invalid_size_count = 0
    for row in rows:
        price, invalid_price = _item_probability_price(row)
        _, invalid_size = _item_positive_size(row)
        if invalid_price:
            invalid_price_count += 1
            continue
        if invalid_size:
            invalid_size_count += 1
            continue
        if price is not None:
            finite.append((row, price))
    first_price = finite[0][1] if finite else None
    last_price = finite[-1][1] if finite else None
    change_bps = None
    if first_price not in (None, 0.0) and last_price is not None:
        change_bps = ((last_price - first_price) / first_price) * 10_000.0
    return {
        "point_count": len(rows),
        "finite_price_count": len(finite),
        "first_time": _item_time(finite[0][0]) if finite else None,
        "last_time": _item_time(finite[-1][0]) if finite else None,
        "first_price": first_price,
        "last_price": last_price,
        "min_price": min((price for _, price in finite), default=None),
        "max_price": max((price for _, price in finite), default=None),
        "price_change_bps": change_bps,
        "invalid_price_count": invalid_price_count,
        "invalid_size_count": invalid_size_count,
    }


def _book_quote_block_reason(
    book: Mapping[str, object],
    bids: Sequence[tuple[float, float]],
    asks: Sequence[tuple[float, float]],
) -> str | None:
    reason = probability_book_payload_block_reason(book)
    if reason is not None:
        return reason
    if not bids or not asks:
        return "one_sided_or_empty_book"
    if asks[0][0] < bids[0][0]:
        return "crossed_book"
    return None


def _book_summary(book: Mapping[str, object]) -> dict[str, object]:
    bids = normalize_probability_book_levels(book.get("bids"), side="bid")
    asks = normalize_probability_book_levels(book.get("asks"), side="ask")
    block_reason = _book_quote_block_reason(book, bids, asks)
    best_bid = None if block_reason is not None else bids[0][0]
    best_ask = None if block_reason is not None else asks[0][0]
    midpoint = None
    spread = None
    spread_bps = None
    if best_bid is not None and best_ask is not None:
        midpoint = (best_bid + best_ask) / 2.0
        spread = best_ask - best_bid
        if midpoint > 0:
            spread_bps = (spread / midpoint) * 10_000.0
    return {
        "bid_count": len(bids),
        "ask_count": len(asks),
        "quote_block_reason": block_reason,
        "executable_quote": block_reason is None,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "midpoint": midpoint,
        "spread": spread,
        "spread_bps": spread_bps,
        "minimum_tick_size": _optional_float(
            book.get("minimum_tick_size", book.get("tick_size"))
        ),
        "minimum_order_size": _optional_float(
            book.get("minimum_order_size", book.get("min_order_size"))
        ),
    }


def _market_info_summary(info: Mapping[str, object]) -> dict[str, object]:
    return {
        "minimum_tick_size": _optional_float(
            info.get("minimum_tick_size", info.get("minimumTickSize"))
        ),
        "minimum_order_size": _optional_float(
            info.get("minimum_order_size", info.get("minimumOrderSize"))
        ),
        "maker_base_fee": _optional_float(info.get("maker_base_fee", info.get("makerBaseFee"))),
        "taker_base_fee": _optional_float(info.get("taker_base_fee", info.get("takerBaseFee"))),
        "seconds_delay": _optional_float(info.get("seconds_delay", info.get("secondsDelay"))),
    }


def _trade_flow_summary(trades: Sequence[Mapping[str, object]]) -> dict[str, object]:
    buy_count = 0
    sell_count = 0
    prices: list[float] = []
    sizes: list[float] = []
    invalid_price_count = 0
    invalid_size_count = 0
    latest_time: object | None = None
    for trade in trades:
        side = _text(trade.get("side", trade.get("taker_side"))).lower()
        if side == "buy":
            buy_count += 1
        elif side == "sell":
            sell_count += 1
        price, invalid_price = _item_probability_price(trade, required=True)
        size, invalid_size = _item_positive_size(trade, required=True)
        if invalid_price:
            invalid_price_count += 1
        elif invalid_size:
            invalid_size_count += 1
        elif price is not None and size is not None:
            prices.append(price)
            sizes.append(size)
        latest_time = _item_time(trade) or latest_time
    return {
        "trade_count": len(trades),
        "buy_count": buy_count,
        "sell_count": sell_count,
        "finite_price_count": len(prices),
        "min_price": min(prices, default=None),
        "max_price": max(prices, default=None),
        "total_size": sum(sizes) if sizes else None,
        "invalid_price_count": invalid_price_count,
        "invalid_size_count": invalid_size_count,
        "latest_time": latest_time,
    }


def _call_endpoint(fn: object, *args: object, **kwargs: object) -> tuple[str, object, str | None]:
    try:
        return "ok", fn(*args, **kwargs), None  # type: ignore[misc]
    except Exception as exc:  # noqa: BLE001 - endpoint errors should not abort the whole advisory snapshot
        return "error", None, f"{type(exc).__name__}: {exc}"[:240]


def _safe_mappings(value: object) -> list[Mapping[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, Mapping)]
    return []


def _collect_one_snapshot(
    row: Mapping[str, object],
    *,
    client: ProbabilityFeatureClient,
    price_history_interval: str | None,
    price_history_fidelity: int | None,
    trades_limit: int,
) -> dict[str, object]:
    token_id = _text(row.get("token_id_asset_id") or row.get("price_history_token_id"))
    condition_id = _text(row.get("condition_id") or row.get("trade_condition_id"))
    price_kwargs: dict[str, object] = {}
    if price_history_interval:
        price_kwargs["interval"] = price_history_interval
    if price_history_fidelity is not None:
        price_kwargs["fidelity"] = price_history_fidelity

    price_status, price_payload, price_error = _call_endpoint(
        client.get_price_history, token_id, **price_kwargs
    )
    book_status, book_payload, book_error = _call_endpoint(client.get_book, token_id)
    info_status, info_payload, info_error = _call_endpoint(client.get_clob_market_info, condition_id)
    trades_status, trades_payload, trades_error = _call_endpoint(
        client.get_trades, condition_id, limit=trades_limit
    )

    errors = {
        key: error
        for key, error in {
            "prices_history_token": price_error,
            "book_token": book_error,
            "clob_market_info_condition": info_error,
            "trades_condition": trades_error,
        }.items()
        if error
    }
    price_rows = _safe_mappings(price_payload)
    trades = _safe_mappings(trades_payload)
    book = book_payload if isinstance(book_payload, Mapping) else {}
    info = info_payload if isinstance(info_payload, Mapping) else {}

    return {
        "parent_priority_tier": _text(row.get("parent_priority_tier")),
        "segment_id": _text(row.get("segment_id")),
        "subsegment_id": _text(row.get("subsegment_id")),
        "token_id_asset_id": token_id,
        "condition_id": condition_id,
        "best_shadow_outcome_horizon": row.get("best_shadow_outcome_horizon"),
        "best_shadow_outcome_net_markout_bps": row.get("best_shadow_outcome_net_markout_bps"),
        "collection_inputs": {
            "prices_history_market": token_id,
            "book_token_id": token_id,
            "clob_markets_condition_id": condition_id,
            "trades_market": condition_id,
        },
        "endpoint_statuses": {
            "prices_history_token": price_status,
            "book_token": book_status,
            "clob_market_info_condition": info_status,
            "trades_condition": trades_status,
        },
        "endpoint_errors": errors,
        "price_history_summary": _price_history_summary(price_rows),
        "book_summary": _book_summary(book),
        "market_info_summary": _market_info_summary(info),
        "trade_flow_summary": _trade_flow_summary(trades),
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def collect_probability_feature_snapshots(
    probability_feature_collection_queue: Iterable[Mapping[str, object]],
    *,
    client: ProbabilityFeatureClient | None = None,
    limit: int = 5,
    price_history_interval: str | None = "1d",
    price_history_fidelity: int | None = 60,
    trades_limit: int = 50,
) -> dict[str, object]:
    active_client = client or PolymarketClient()
    snapshots: list[dict[str, object]] = []
    skipped_rows: list[dict[str, object]] = []
    for index, row in enumerate(probability_feature_collection_queue):
        if len(snapshots) >= limit:
            skipped_rows.append({"queue_index": index, "skip_reason": "limit_reached"})
            continue
        token_id = _text(row.get("token_id_asset_id") or row.get("price_history_token_id"))
        condition_id = _text(row.get("condition_id") or row.get("trade_condition_id"))
        if not token_id or not condition_id:
            skipped_rows.append(
                {
                    "queue_index": index,
                    "skip_reason": "missing_token_or_condition_id",
                    "token_id_present": bool(token_id),
                    "condition_id_present": bool(condition_id),
                }
            )
            continue
        snapshots.append(
            _collect_one_snapshot(
                row,
                client=active_client,
                price_history_interval=price_history_interval,
                price_history_fidelity=price_history_fidelity,
                trades_limit=trades_limit,
            )
        )

    return {
        "probability_feature_snapshot_version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "read_only_public_polymarket_data": True,
        "not_a_forecast_probability": True,
        "not_expected_value_proof": True,
        "live_submit_attempts": 0,
        "snapshot_row_count": len(snapshots),
        "skipped_row_count": len(skipped_rows),
        "snapshots": snapshots,
        "skipped_rows": skipped_rows,
        "collection_parameters": {
            "limit": limit,
            "price_history_interval": price_history_interval,
            "price_history_fidelity": price_history_fidelity,
            "trades_limit": trades_limit,
        },
    }


def render_probability_feature_snapshots_markdown(payload: Mapping[str, object]) -> str:
    lines = [
        "## Probability feature snapshots",
        "advisory_only: true",
        "not_for_runtime_policy: true",
        "read_only_public_polymarket_data: true",
        f"snapshot_row_count: {payload.get('snapshot_row_count', 0)}",
        f"skipped_row_count: {payload.get('skipped_row_count', 0)}",
        "",
        "Snapshots:",
    ]
    snapshots = payload.get("snapshots")
    if not isinstance(snapshots, list) or not snapshots:
        lines.append("- none")
        return "\n".join(lines)
    for row in snapshots:
        if not isinstance(row, Mapping):
            continue
        book = row.get("book_summary") if isinstance(row.get("book_summary"), Mapping) else {}
        price = row.get("price_history_summary") if isinstance(row.get("price_history_summary"), Mapping) else {}
        trades = row.get("trade_flow_summary") if isinstance(row.get("trade_flow_summary"), Mapping) else {}
        statuses = row.get("endpoint_statuses") if isinstance(row.get("endpoint_statuses"), Mapping) else {}
        lines.append(
            "- "
            f"{row.get('parent_priority_tier')} {row.get('subsegment_id')}: "
            f"token={row.get('token_id_asset_id')}; "
            f"condition={row.get('condition_id')}; "
            f"statuses={statuses}; "
            f"history_points={price.get('point_count')}; "
            f"last_price={price.get('last_price')}; "
            f"quote_block_reason={book.get('quote_block_reason')}; "
            f"spread_bps={book.get('spread_bps')}; "
            f"trades={trades.get('trade_count')}"
        )
    return "\n".join(lines)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect read-only Polymarket probability features for monetization queue rows."
    )
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--latest-n", type=int, default=6, dest="latest_n")
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--price-history-interval", default="1d")
    parser.add_argument("--price-history-fidelity", type=int, default=60)
    parser.add_argument("--trades-limit", type=int, default=50)
    parser.add_argument("--format", choices=("json", "markdown"), default="json")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    artifacts = load_cycle_artifacts(args.artifacts_dir, latest_n=args.latest_n)
    report = build_monetization_operator_report(artifacts)
    payload = collect_probability_feature_snapshots(
        report.probability_feature_collection_queue,
        limit=max(0, args.limit),
        price_history_interval=args.price_history_interval,
        price_history_fidelity=args.price_history_fidelity,
        trades_limit=max(0, args.trades_limit),
    )
    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(render_probability_feature_snapshots_markdown(payload))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
