from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


_REPROBE_ARTIFACT_VERSION = 1


def _strict_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _levels(payload: Any) -> list[Mapping[str, Any]]:
    return [row for row in payload if isinstance(row, Mapping)] if isinstance(payload, list) else []


def _best_bid(book: Mapping[str, Any]) -> tuple[float | None, float | None]:
    best_price: float | None = None
    best_size: float | None = None
    for level in _levels(book.get("bids")):
        price = _finite_float(level.get("price"))
        size = _finite_float(level.get("size"))
        if price is None or size is None or size <= 0:
            continue
        if best_price is None or price > best_price:
            best_price = price
            best_size = size
    return best_price, best_size


def _best_ask(book: Mapping[str, Any]) -> tuple[float | None, float | None]:
    best_price: float | None = None
    best_size: float | None = None
    for level in _levels(book.get("asks")):
        price = _finite_float(level.get("price"))
        size = _finite_float(level.get("size"))
        if price is None or size is None or size <= 0:
            continue
        if best_price is None or price < best_price:
            best_price = price
            best_size = size
    return best_price, best_size


def _timestamp_ms(book: Mapping[str, Any]) -> int | None:
    for key in ("timestamp_ms", "snapshot_ts_ms", "observed_ts_ms"):
        raw = book.get(key)
        if isinstance(raw, bool) or raw is None:
            continue
        try:
            parsed = int(raw)
        except (TypeError, ValueError):
            continue
        return parsed if parsed > 0 else None
    return None


def _rounded(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def _reprobe_row(
    candidate: Mapping[str, Any],
    *,
    quote_books: Mapping[str, Mapping[str, Any]],
    observed_ts_ms: int,
    max_quote_age_ms: int,
) -> dict[str, Any]:
    candidate_key = _strict_text(candidate.get("candidate_key"))
    market_id = _strict_text(candidate.get("market_id"))
    token_id = _strict_text(candidate.get("token_id"))
    blockers: list[str] = []
    if not candidate_key or not market_id or not token_id:
        blockers.append("invalid_identity")
    book = quote_books.get(token_id) if token_id and "invalid_identity" not in blockers else None
    if "invalid_identity" in blockers:
        best_bid = best_bid_size = best_ask = best_ask_size = None
        quote_age_ms = None
    elif book is None:
        blockers.append("missing_fresh_book")
        best_bid = best_bid_size = best_ask = best_ask_size = None
        quote_age_ms = None
    else:
        best_bid, best_bid_size = _best_bid(book)
        best_ask, best_ask_size = _best_ask(book)
        ts_ms = _timestamp_ms(book)
        quote_age_ms = observed_ts_ms - ts_ms if ts_ms is not None else None
        if quote_age_ms is None or quote_age_ms < 0 or quote_age_ms > max_quote_age_ms:
            blockers.append("stale_quote_book")
        if best_bid is None or best_ask is None or best_bid <= 0 or best_ask <= 0 or best_ask < best_bid:
            blockers.append("missing_executable_bid_ask")
    mid_price = (best_bid + best_ask) / 2 if best_bid is not None and best_ask is not None else None
    spread_bps = ((best_ask - best_bid) / mid_price) * 10_000 if mid_price and best_ask is not None and best_bid is not None else None
    return {
        "candidate_key": candidate_key,
        "family": _strict_text(candidate.get("family")),
        "market_id": market_id,
        "token_id": token_id,
        "trade_side": _strict_text(candidate.get("trade_side")),
        "source_type": _strict_text(candidate.get("source_type")),
        "adjusted_validation_score": _rounded(_finite_float(candidate.get("adjusted_validation_score"))),
        "best_bid": _rounded(best_bid),
        "best_bid_size": _rounded(best_bid_size),
        "best_ask": _rounded(best_ask),
        "best_ask_size": _rounded(best_ask_size),
        "mid_price": _rounded(mid_price),
        "spread_bps": _rounded(spread_bps),
        "quote_age_ms": quote_age_ms,
        "fresh_quote_ready": not blockers,
        "blockers": blockers,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def build_broad_same_venue_reprobe_artifact(
    *,
    cycle_id: int,
    candidates: Sequence[Mapping[str, Any]],
    quote_books: Mapping[str, Mapping[str, Any]],
    observed_ts_ms: int,
    max_quote_age_ms: int = 30_000,
) -> dict[str, Any]:
    rows = [
        _reprobe_row(
            candidate,
            quote_books=quote_books,
            observed_ts_ms=observed_ts_ms,
            max_quote_age_ms=max_quote_age_ms,
        )
        for candidate in candidates
        if isinstance(candidate, Mapping)
    ]
    blocker_counts: dict[str, int] = {}
    for row in rows:
        for blocker in row["blockers"]:
            blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1
    fresh_rows = [row for row in rows if row["fresh_quote_ready"]]
    return {
        "version": _REPROBE_ARTIFACT_VERSION,
        "cycle_id": cycle_id,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "candidate_count": len(rows),
        "fresh_quote_candidate_count": len(fresh_rows),
        "blocked_candidate_count": len(rows) - len(fresh_rows),
        "blocker_counts": {key: blocker_counts[key] for key in sorted(blocker_counts)},
        "rows": rows,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
