from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from itertools import combinations
from typing import Any

from src.semantics.venue_equivalence import EquivalenceClass, classify_venue_equivalence
from src.venues.models import NormalizedOutcomeMarket


_ALLOWED_FEE_STATES = {
    "known_zero_fee",
    "market_fee",
    "category_fee",
    "token_specific_fee",
    "fallback_fee",
    "missing_fee",
}
_BLOCKING_FEE_STATES = {"fallback_fee", "missing_fee"}


def _normalize_fee_state(value: object) -> str:
    state = str(value or "").strip().lower()
    return state if state in _ALLOWED_FEE_STATES else "missing_fee"


def _fee_provenance_ready(fee_state: str) -> bool:
    return fee_state not in _BLOCKING_FEE_STATES


def build_cross_venue_outcome_arbitrage_artifact(
    rows: Iterable[NormalizedOutcomeMarket],
    *,
    min_notional: float,
    max_spread_bps: float,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
    taker_fee_bps: float = 0.0,
    fee_state: str = "missing_fee",
) -> dict[str, Any]:
    """Build advisory-only cross-venue executable opportunity diagnostics.

    This artifact reports paper-only buy-low/sell-high dislocations for exact
    settlement-equivalent cross-venue outcome rows. It is not a scanner signal,
    runtime-policy input, promotion source, or live execution candidate feed.
    """

    normalized_rows = list(rows)
    normalized_fee_state = _normalize_fee_state(fee_state)
    fee_provenance_ready = _fee_provenance_ready(normalized_fee_state)
    cross_venue_pairs = [
        (left, right)
        for left, right in combinations(normalized_rows, 2)
        if left.contract_key.venue != right.contract_key.venue
    ]
    artifact_rows: list[dict[str, Any]] = []
    blocked_reasons: Counter[str] = Counter()
    exact_pair_count = 0

    for left, right in cross_venue_pairs:
        equivalence = classify_venue_equivalence(left, right)
        missing_book_reason = _missing_book_block_reason(left, right)
        if missing_book_reason is not None:
            blocked_reason = missing_book_reason
        elif equivalence.match_class is not EquivalenceClass.EXACT:
            blocked_reason = _non_exact_block_reason(equivalence.reasons)
        else:
            exact_pair_count += 1
            blocked_reason = _pair_block_reason(
                left,
                right,
                min_notional=min_notional,
                max_spread_bps=max_spread_bps,
                max_quote_age_ms=max_quote_age_ms,
                as_of_ts_ms=as_of_ts_ms,
            )
            if blocked_reason is None and not _pair_has_raw_cross(left, right):
                continue
            if blocked_reason is None and not fee_provenance_ready:
                blocked_reason = normalized_fee_state

        if blocked_reason is not None:
            blocked_reasons[blocked_reason] += 1
            artifact_rows.append(
                _blocked_row(
                    left,
                    right,
                    blocked_reason=blocked_reason,
                    equivalence_class=equivalence.match_class.value,
                    equivalence_reasons=equivalence.reasons,
                    min_notional=min_notional,
                    max_spread_bps=max_spread_bps,
                    max_quote_age_ms=max_quote_age_ms,
                    as_of_ts_ms=as_of_ts_ms,
                    fee_state=normalized_fee_state,
                    fee_provenance_ready=fee_provenance_ready,
                )
            )
            continue

        artifact_rows.extend(
            _opportunity_rows_for_pair(
                left,
                right,
                equivalence_class=equivalence.match_class.value,
                equivalence_reasons=equivalence.reasons,
                taker_fee_bps=taker_fee_bps,
                fee_state=normalized_fee_state,
                fee_provenance_ready=fee_provenance_ready,
                max_quote_age_ms=max_quote_age_ms,
                as_of_ts_ms=as_of_ts_ms,
            )
        )

    opportunity_count = sum(1 for row in artifact_rows if row["paper_trade_allowed"])
    return {
        "schema": "cross_venue_outcome_arbitrage_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "requires_exact_equivalence": True,
        "price_source": "best_bid_ask_depth",
        "pair_count": len(cross_venue_pairs),
        "exact_pair_count": exact_pair_count,
        "row_count": len(artifact_rows),
        "opportunity_count": opportunity_count,
        "blocked_count": sum(blocked_reasons.values()),
        "blocked_reason_counts": dict(sorted(blocked_reasons.items())),
        "min_notional": float(min_notional),
        "max_spread_bps": float(max_spread_bps),
        "max_quote_age_ms": int(max_quote_age_ms),
        "as_of_ts_ms": int(as_of_ts_ms),
        "taker_fee_bps": float(taker_fee_bps),
        "fee_state": normalized_fee_state,
        "fee_provenance_ready": fee_provenance_ready,
        "fee_state_counts": {normalized_fee_state: len(artifact_rows)} if artifact_rows else {},
        "fee_provenance_blocked_count": sum(1 for row in artifact_rows if row.get("fee_provenance_ready") is False),
        "rows": artifact_rows,
    }


def _missing_book_block_reason(left: NormalizedOutcomeMarket, right: NormalizedOutcomeMarket) -> str | None:
    books = [left.book, right.book]
    if any(book is None or not book.is_two_sided for book in books):
        return "missing_two_sided_book"
    return None


def _non_exact_block_reason(reasons: tuple[str, ...]) -> str:
    for reason in ("side_polarity_unknown", "side_polarity_mismatch"):
        if reason in reasons:
            return reason
    return "non_exact_equivalence"


def _pair_has_raw_cross(left: NormalizedOutcomeMarket, right: NormalizedOutcomeMarket) -> bool:
    if left.book is None or right.book is None:
        return False
    left_ask = float(left.book.best_ask or 0.0)
    left_bid = float(left.book.best_bid or 0.0)
    right_ask = float(right.book.best_ask or 0.0)
    right_bid = float(right.book.best_bid or 0.0)
    return right_bid > left_ask or left_bid > right_ask


def _pair_block_reason(
    left: NormalizedOutcomeMarket,
    right: NormalizedOutcomeMarket,
    *,
    min_notional: float,
    max_spread_bps: float,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
) -> str | None:
    missing_book_reason = _missing_book_block_reason(left, right)
    if missing_book_reason is not None:
        return missing_book_reason
    books = [left.book, right.book]
    if any(book.snapshot_ts_ms <= 0 for book in books):
        return "stale_quote"
    if any(book.snapshot_ts_ms > as_of_ts_ms for book in books):
        return "future_quote"
    if any(as_of_ts_ms - book.snapshot_ts_ms > max_quote_age_ms for book in books):
        return "stale_quote"
    if any(book.spread_bps is None or book.spread_bps > max_spread_bps for book in books):
        return "spread_too_wide"
    if min(
        _best_bid_notional(left),
        _best_ask_notional(left),
        _best_bid_notional(right),
        _best_ask_notional(right),
    ) < min_notional:
        return "insufficient_capacity"
    return None


def _opportunity_rows_for_pair(
    left: NormalizedOutcomeMarket,
    right: NormalizedOutcomeMarket,
    *,
    equivalence_class: str,
    equivalence_reasons: tuple[str, ...],
    taker_fee_bps: float,
    fee_state: str,
    fee_provenance_ready: bool,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
) -> list[dict[str, Any]]:
    assert left.book is not None
    assert right.book is not None
    opportunities: list[dict[str, Any]] = []
    left_ask = float(left.book.best_ask or 0.0)
    left_bid = float(left.book.best_bid or 0.0)
    right_ask = float(right.book.best_ask or 0.0)
    right_bid = float(right.book.best_bid or 0.0)

    fee_left_to_right = (left_ask + right_bid) * (taker_fee_bps / 10_000.0)
    edge_left_to_right = right_bid - left_ask - fee_left_to_right
    if edge_left_to_right > 0:
        opportunities.append(
            _opportunity_row(
                buy=left,
                sell=right,
                arbitrage_type="buy_left_sell_right",
                buy_price=left_ask,
                sell_price=right_bid,
                fee_cost=fee_left_to_right,
                after_cost_edge=edge_left_to_right,
                capacity_notional=min(_best_ask_notional(left), _best_bid_notional(right)),
                equivalence_class=equivalence_class,
                equivalence_reasons=equivalence_reasons,
                fee_state=fee_state,
                fee_provenance_ready=fee_provenance_ready,
                max_quote_age_ms=max_quote_age_ms,
                as_of_ts_ms=as_of_ts_ms,
            )
        )

    fee_right_to_left = (right_ask + left_bid) * (taker_fee_bps / 10_000.0)
    edge_right_to_left = left_bid - right_ask - fee_right_to_left
    if edge_right_to_left > 0:
        opportunities.append(
            _opportunity_row(
                buy=right,
                sell=left,
                arbitrage_type="buy_right_sell_left",
                buy_price=right_ask,
                sell_price=left_bid,
                fee_cost=fee_right_to_left,
                after_cost_edge=edge_right_to_left,
                capacity_notional=min(_best_ask_notional(right), _best_bid_notional(left)),
                equivalence_class=equivalence_class,
                equivalence_reasons=equivalence_reasons,
                fee_state=fee_state,
                fee_provenance_ready=fee_provenance_ready,
                max_quote_age_ms=max_quote_age_ms,
                as_of_ts_ms=as_of_ts_ms,
            )
        )
    return opportunities


def _opportunity_row(
    *,
    buy: NormalizedOutcomeMarket,
    sell: NormalizedOutcomeMarket,
    arbitrage_type: str,
    buy_price: float,
    sell_price: float,
    fee_cost: float,
    after_cost_edge: float,
    capacity_notional: float,
    equivalence_class: str,
    equivalence_reasons: tuple[str, ...],
    fee_state: str,
    fee_provenance_ready: bool,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
) -> dict[str, Any]:
    row = _base_row(buy, sell)
    row.update(
        {
            "arbitrage_type": arbitrage_type,
            "paper_trade_allowed": True,
            "blocked_reason": None,
            "equivalence_class": equivalence_class,
            "equivalence_reasons": list(equivalence_reasons),
            "buy_venue": buy.contract_key.venue,
            "sell_venue": sell.contract_key.venue,
            "buy_asset_id": buy.contract_key.asset_id,
            "sell_asset_id": sell.contract_key.asset_id,
            "buy_price": round(buy_price, 12),
            "sell_price": round(sell_price, 12),
            "fee_cost": round(fee_cost, 12),
            "fee_state": fee_state,
            "fee_provenance_ready": fee_provenance_ready,
            "quote_freshness_ready": _quote_freshness_ready(
                buy,
                sell,
                max_quote_age_ms=max_quote_age_ms,
                as_of_ts_ms=as_of_ts_ms,
            ),
            "quote_age_seconds": _quote_age_seconds(buy, sell, as_of_ts_ms=as_of_ts_ms),
            "max_quote_age_seconds": round(max_quote_age_ms / 1000.0, 6),
            "after_cost_edge": round(after_cost_edge, 12),
            "capacity_notional": round(capacity_notional, 12),
        }
    )
    return row


def _blocked_row(
    left: NormalizedOutcomeMarket,
    right: NormalizedOutcomeMarket,
    *,
    blocked_reason: str,
    equivalence_class: str,
    equivalence_reasons: tuple[str, ...],
    min_notional: float,
    max_spread_bps: float,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
    fee_state: str,
    fee_provenance_ready: bool,
) -> dict[str, Any]:
    row = _base_row(left, right)
    row.update(
        {
            "arbitrage_type": "blocked",
            "paper_trade_allowed": False,
            "blocked_reason": blocked_reason,
            "equivalence_class": equivalence_class,
            "equivalence_reasons": list(equivalence_reasons),
            "min_notional": float(min_notional),
            "max_spread_bps": float(max_spread_bps),
            "max_quote_age_ms": int(max_quote_age_ms),
            "as_of_ts_ms": int(as_of_ts_ms),
            "left_spread_bps": left.book.spread_bps if left.book else None,
            "right_spread_bps": right.book.spread_bps if right.book else None,
            "left_snapshot_ts_ms": left.book.snapshot_ts_ms if left.book else 0,
            "right_snapshot_ts_ms": right.book.snapshot_ts_ms if right.book else 0,
            "capacity_notional": round(
                min(
                    _best_bid_notional(left),
                    _best_ask_notional(left),
                    _best_bid_notional(right),
                    _best_ask_notional(right),
                ),
                12,
            ),
            "fee_state": fee_state,
            "fee_provenance_ready": fee_provenance_ready,
            "quote_freshness_ready": _quote_freshness_ready(
                left,
                right,
                max_quote_age_ms=max_quote_age_ms,
                as_of_ts_ms=as_of_ts_ms,
            ),
            "quote_age_seconds": _quote_age_seconds(left, right, as_of_ts_ms=as_of_ts_ms),
            "max_quote_age_seconds": round(max_quote_age_ms / 1000.0, 6),
        }
    )
    return row


def _base_row(left: NormalizedOutcomeMarket, right: NormalizedOutcomeMarket) -> dict[str, Any]:
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "price_source": "best_bid_ask_depth",
        "left": _identity(left),
        "right": _identity(right),
    }


def _identity(row: NormalizedOutcomeMarket) -> dict[str, Any]:
    key = row.contract_key
    return {
        "venue": key.venue,
        "venue_market_id": key.venue_market_id,
        "venue_token_id": key.venue_token_id,
        "asset_id": key.asset_id,
        "normalized_event_id": key.normalized_event_id,
        "side": key.side,
        "underlying": key.underlying,
        "expiry_ts_utc": key.expiry_ts_utc,
        "target_price": key.target_price,
        "settlement_source": key.settlement_source,
        "contract_class": key.contract_class,
        "rules_source": row.rules_source,
        "executable_evidence": row.executable_evidence,
    }


def _quote_age_seconds(left: NormalizedOutcomeMarket, right: NormalizedOutcomeMarket, *, as_of_ts_ms: int) -> float | None:
    if left.book is None or right.book is None:
        return None
    age_ms = max(as_of_ts_ms - left.book.snapshot_ts_ms, as_of_ts_ms - right.book.snapshot_ts_ms)
    return round(age_ms / 1000.0, 6)


def _quote_freshness_ready(
    left: NormalizedOutcomeMarket,
    right: NormalizedOutcomeMarket,
    *,
    max_quote_age_ms: int,
    as_of_ts_ms: int,
) -> bool:
    age_seconds = _quote_age_seconds(left, right, as_of_ts_ms=as_of_ts_ms)
    return age_seconds is not None and 0.0 <= age_seconds <= max_quote_age_ms / 1000.0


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
