from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from src.venues.models import NormalizedOutcomeMarket


@dataclass(frozen=True, slots=True)
class _ParityLeg:
    row: NormalizedOutcomeMarket
    side_index: int


def build_hyperliquid_parity_artifact(
    rows: list[NormalizedOutcomeMarket],
    *,
    min_notional: float,
    max_spread_bps: float,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
    taker_fee_bps: float = 0.0,
) -> dict[str, Any]:
    """Build advisory-only same-venue Hyperliquid parity diagnostics.

    This is a paper/reporting artifact only. It never emits runtime candidates and only
    evaluates pairs with executable two-sided bid/ask/depth evidence.
    """

    pairs = _hyperliquid_side_pairs(rows)
    artifact_rows: list[dict[str, Any]] = []
    blocked_reasons: Counter[str] = Counter()

    for side0, side1 in pairs:
        blocked_reason = _pair_block_reason(
            side0.row,
            side1.row,
            min_notional=min_notional,
            max_spread_bps=max_spread_bps,
            max_quote_age_ms=max_quote_age_ms,
            as_of_ts_ms=as_of_ts_ms,
        )
        if blocked_reason is not None:
            blocked_reasons[blocked_reason] += 1
            artifact_rows.append(
                _blocked_row(
                    side0.row,
                    side1.row,
                    blocked_reason=blocked_reason,
                    min_notional=min_notional,
                    max_spread_bps=max_spread_bps,
                    max_quote_age_ms=max_quote_age_ms,
                    as_of_ts_ms=as_of_ts_ms,
                )
            )
            continue

        assert side0.row.book is not None
        assert side1.row.book is not None
        ask_sum = float(side0.row.book.best_ask or 0.0) + float(side1.row.book.best_ask or 0.0)
        bid_sum = float(side0.row.book.best_bid or 0.0) + float(side1.row.book.best_bid or 0.0)
        buy_capacity = min(_best_ask_notional(side0.row), _best_ask_notional(side1.row))
        sell_capacity = min(_best_bid_notional(side0.row), _best_bid_notional(side1.row))

        buy_fee = ask_sum * (taker_fee_bps / 10_000.0)
        buy_edge = 1.0 - ask_sum - buy_fee
        if buy_edge > 0:
            artifact_rows.append(
                _opportunity_row(
                    side0.row,
                    side1.row,
                    parity_type="buy_all_underround",
                    ask_sum=ask_sum,
                    bid_sum=bid_sum,
                    fee_cost=buy_fee,
                    after_cost_edge=buy_edge,
                    capacity_notional=buy_capacity,
                )
            )

        sell_fee = bid_sum * (taker_fee_bps / 10_000.0)
        sell_edge = bid_sum - 1.0 - sell_fee
        if sell_edge > 0:
            artifact_rows.append(
                _opportunity_row(
                    side0.row,
                    side1.row,
                    parity_type="sell_all_overround",
                    ask_sum=ask_sum,
                    bid_sum=bid_sum,
                    fee_cost=sell_fee,
                    after_cost_edge=sell_edge,
                    capacity_notional=sell_capacity,
                )
            )

    opportunity_count = sum(1 for row in artifact_rows if row["paper_trade_allowed"])
    opportunity_rows = [row for row in artifact_rows if row["paper_trade_allowed"]]
    blocked_rows = [row for row in artifact_rows if not row["paper_trade_allowed"]]
    opportunity_type_counts = Counter(str(row.get("parity_type")) for row in opportunity_rows)
    opportunity_edges = [float(row["after_cost_edge"]) for row in opportunity_rows if isinstance(row.get("after_cost_edge"), int | float)]
    opportunity_capacities = [
        float(row["capacity_notional"]) for row in opportunity_rows if isinstance(row.get("capacity_notional"), int | float)
    ]
    blocked_capacities = [
        float(row["capacity_notional"]) for row in blocked_rows if isinstance(row.get("capacity_notional"), int | float)
    ]
    return {
        "schema": "hyperliquid_parity_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "price_source": "best_bid_ask_depth",
        "pair_count": len(pairs),
        "row_count": len(artifact_rows),
        "opportunity_count": opportunity_count,
        "opportunity_type_counts": dict(sorted(opportunity_type_counts.items())),
        "max_after_cost_edge_bps": round(max(opportunity_edges, default=0.0) * 10_000.0, 6),
        "total_opportunity_capacity_notional": round(sum(opportunity_capacities), 12),
        "max_opportunity_capacity_notional": round(max(opportunity_capacities, default=0.0), 12),
        "blocked_count": sum(blocked_reasons.values()),
        "blocked_reason_counts": dict(sorted(blocked_reasons.items())),
        "blocked_capacity_notional_min": round(min(blocked_capacities), 12) if blocked_capacities else 0.0,
        "blocked_capacity_notional_max": round(max(blocked_capacities), 12) if blocked_capacities else 0.0,
        "min_notional": float(min_notional),
        "max_spread_bps": float(max_spread_bps),
        "max_quote_age_ms": int(max_quote_age_ms),
        "as_of_ts_ms": int(as_of_ts_ms),
        "taker_fee_bps": float(taker_fee_bps),
        "rows": artifact_rows,
    }


def _hyperliquid_side_pairs(rows: list[NormalizedOutcomeMarket]) -> list[tuple[_ParityLeg, _ParityLeg]]:
    grouped: dict[str, dict[int, NormalizedOutcomeMarket]] = defaultdict(dict)
    for row in rows:
        key = row.contract_key
        if key.venue != "hyperliquid":
            continue
        side_index = _side_index(key.side)
        if side_index not in (0, 1):
            continue
        grouped[key.normalized_event_id][side_index] = row

    pairs: list[tuple[_ParityLeg, _ParityLeg]] = []
    for event_id in sorted(grouped):
        sides = grouped[event_id]
        if 0 in sides and 1 in sides:
            pairs.append((_ParityLeg(sides[0], 0), _ParityLeg(sides[1], 1)))
    return pairs


def _side_index(side: str) -> int | None:
    if side == "side_0":
        return 0
    if side == "side_1":
        return 1
    return None


def _pair_block_reason(
    side0: NormalizedOutcomeMarket,
    side1: NormalizedOutcomeMarket,
    *,
    min_notional: float,
    max_spread_bps: float,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
) -> str | None:
    books = [side0.book, side1.book]
    if any(book is None or not book.is_two_sided for book in books):
        return "missing_two_sided_book"
    if any(book.snapshot_ts_ms <= 0 or as_of_ts_ms - book.snapshot_ts_ms > max_quote_age_ms for book in books):
        return "stale_quote"
    if any(book.spread_bps is None or book.spread_bps > max_spread_bps for book in books):
        return "spread_too_wide"
    if min(
        _best_bid_notional(side0),
        _best_ask_notional(side0),
        _best_bid_notional(side1),
        _best_ask_notional(side1),
    ) < min_notional:
        return "insufficient_capacity"
    return None


def _best_bid_notional(row: NormalizedOutcomeMarket) -> float:
    if row.book is None or not row.book.bids:
        return 0.0
    price, size = row.book.bids[0]
    return float(price * size)


def _best_ask_notional(row: NormalizedOutcomeMarket) -> float:
    if row.book is None or not row.book.asks:
        return 0.0
    price, size = row.book.asks[0]
    return float(price * size)


def _base_row(side0: NormalizedOutcomeMarket, side1: NormalizedOutcomeMarket) -> dict[str, Any]:
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "venue": "hyperliquid",
        "normalized_event_id": side0.contract_key.normalized_event_id,
        "underlying": side0.contract_key.underlying,
        "expiry_ts_utc": side0.contract_key.expiry_ts_utc,
        "target_price": side0.contract_key.target_price,
        "settlement_source": side0.contract_key.settlement_source,
        "contract_class": side0.contract_key.contract_class,
        "side0_asset_id": side0.contract_key.asset_id,
        "side1_asset_id": side1.contract_key.asset_id,
        "price_source": "best_bid_ask_depth",
    }


def _opportunity_row(
    side0: NormalizedOutcomeMarket,
    side1: NormalizedOutcomeMarket,
    *,
    parity_type: str,
    ask_sum: float,
    bid_sum: float,
    fee_cost: float,
    after_cost_edge: float,
    capacity_notional: float,
) -> dict[str, Any]:
    row = _base_row(side0, side1)
    row.update(
        {
            "parity_type": parity_type,
            "paper_trade_allowed": True,
            "blocked_reason": None,
            "ask_sum": round(ask_sum, 12),
            "bid_sum": round(bid_sum, 12),
            "fee_cost": round(fee_cost, 12),
            "after_cost_edge": round(after_cost_edge, 12),
            "capacity_notional": round(capacity_notional, 12),
        }
    )
    return row


def _blocked_row(
    side0: NormalizedOutcomeMarket,
    side1: NormalizedOutcomeMarket,
    *,
    blocked_reason: str,
    min_notional: float,
    max_spread_bps: float,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
) -> dict[str, Any]:
    row = _base_row(side0, side1)
    row.update(
        {
            "parity_type": "blocked",
            "paper_trade_allowed": False,
            "blocked_reason": blocked_reason,
            "min_notional": float(min_notional),
            "max_spread_bps": float(max_spread_bps),
            "max_quote_age_ms": int(max_quote_age_ms),
            "as_of_ts_ms": int(as_of_ts_ms),
            "side0_spread_bps": side0.book.spread_bps if side0.book else None,
            "side1_spread_bps": side1.book.spread_bps if side1.book else None,
            "side0_snapshot_ts_ms": side0.book.snapshot_ts_ms if side0.book else 0,
            "side1_snapshot_ts_ms": side1.book.snapshot_ts_ms if side1.book else 0,
            "capacity_notional": round(
                min(
                    _best_bid_notional(side0),
                    _best_ask_notional(side0),
                    _best_bid_notional(side1),
                    _best_ask_notional(side1),
                ),
                12,
            ),
        }
    )
    return row
