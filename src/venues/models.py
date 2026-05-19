from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True, frozen=True)
class OutcomeContractKey:
    venue: str
    venue_market_id: str
    venue_token_id: str
    normalized_event_id: str
    side: str
    underlying: str | None
    expiry_ts_utc: int | None
    target_price: float | None
    settlement_source: str | None
    contract_class: str | None
    asset_id: str | None = None

    @classmethod
    def for_hyperliquid_outcome(
        cls,
        *,
        outcome_id: int,
        side: int,
        normalized_event_id: str,
        underlying: str | None,
        expiry_ts_utc: int | None,
        target_price: float | None,
        settlement_source: str | None,
        contract_class: str | None,
    ) -> OutcomeContractKey:
        if side not in (0, 1):
            raise ValueError("Hyperliquid outcome side must be 0 or 1")
        if outcome_id < 0:
            raise ValueError("Hyperliquid outcome_id must be non-negative")

        encoding = 10 * outcome_id + side
        return cls(
            venue="hyperliquid",
            venue_market_id=str(outcome_id),
            venue_token_id=f"+{encoding}",
            normalized_event_id=normalized_event_id,
            side=f"side_{side}",
            underlying=underlying,
            expiry_ts_utc=expiry_ts_utc,
            target_price=target_price,
            settlement_source=settlement_source,
            contract_class=contract_class,
            asset_id=str(100_000_000 + encoding),
        )

    def to_normalized_market(
        self,
        *,
        book: NormalizedOrderBook | None,
        rules_text: str = "",
        rules_source: str = "",
        quote_block_reason: str | None = None,
        source_context: Mapping[str, str] | None = None,
    ) -> NormalizedOutcomeMarket:
        return NormalizedOutcomeMarket.from_contract_key(
            contract_key=self,
            book=book,
            rules_text=rules_text,
            rules_source=rules_source,
            quote_block_reason=quote_block_reason,
            source_context=source_context,
        )


@dataclass(slots=True, frozen=True)
class NormalizedOrderBook:
    venue: str
    asset_id: str
    bids: tuple[tuple[float, float], ...]
    asks: tuple[tuple[float, float], ...]
    best_bid: float | None
    best_ask: float | None
    mid_executable: float | None
    spread_bps: float | None
    depth_notional_1pct: float
    snapshot_ts_ms: int
    is_two_sided: bool
    signal_block_reason: str | None = None

    @classmethod
    def from_levels(
        cls,
        *,
        venue: str,
        asset_id: str,
        bids: Iterable[LevelLike],
        asks: Iterable[LevelLike],
        snapshot_ts_ms: int,
    ) -> NormalizedOrderBook:
        bid_levels = _normalize_levels(bids, reverse=True)
        ask_levels = _normalize_levels(asks, reverse=False)
        best_bid = bid_levels[0][0] if bid_levels else None
        best_ask = ask_levels[0][0] if ask_levels else None

        if best_bid is None or best_ask is None:
            return cls(
                venue=venue,
                asset_id=asset_id,
                bids=bid_levels,
                asks=ask_levels,
                best_bid=best_bid,
                best_ask=best_ask,
                mid_executable=None,
                spread_bps=None,
                depth_notional_1pct=0.0,
                snapshot_ts_ms=snapshot_ts_ms,
                is_two_sided=False,
                signal_block_reason="one_sided_or_empty_book",
            )

        if best_ask < best_bid:
            return cls(
                venue=venue,
                asset_id=asset_id,
                bids=bid_levels,
                asks=ask_levels,
                best_bid=best_bid,
                best_ask=best_ask,
                mid_executable=None,
                spread_bps=None,
                depth_notional_1pct=0.0,
                snapshot_ts_ms=snapshot_ts_ms,
                is_two_sided=False,
                signal_block_reason="crossed_book",
            )

        mid = (best_bid + best_ask) / 2.0
        spread_bps = ((best_ask - best_bid) / mid) * 10_000 if mid > 0 else None
        depth_notional_1pct = _depth_notional_within_one_pct(bid_levels, ask_levels, mid)

        return cls(
            venue=venue,
            asset_id=asset_id,
            bids=bid_levels,
            asks=ask_levels,
            best_bid=best_bid,
            best_ask=best_ask,
            mid_executable=mid,
            spread_bps=spread_bps,
            depth_notional_1pct=depth_notional_1pct,
            snapshot_ts_ms=snapshot_ts_ms,
            is_two_sided=True,
            signal_block_reason=None,
        )


@dataclass(slots=True, frozen=True)
class NormalizedOutcomeMarket:
    """Venue-agnostic outcome row for observe/reporting layers only."""

    contract_key: OutcomeContractKey
    book: NormalizedOrderBook | None
    rules_text: str = ""
    rules_source: str = ""
    quote_evidence_status: str = "blocked"
    quote_block_reason: str | None = None
    executable_evidence: bool = False
    advisory_only: bool = True
    not_for_runtime_policy: bool = True
    all_mids_executable_evidence: bool = False
    source_context: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_contract_key(
        cls,
        *,
        contract_key: OutcomeContractKey,
        book: NormalizedOrderBook | None,
        rules_text: str = "",
        rules_source: str = "",
        quote_block_reason: str | None = None,
        source_context: Mapping[str, str] | None = None,
    ) -> NormalizedOutcomeMarket:
        block_reason = quote_block_reason
        executable = bool(book and book.is_two_sided)
        if executable:
            status = "executable_two_sided_book"
            block_reason = None
        else:
            status = "blocked"
            if block_reason is None and book is not None:
                block_reason = book.signal_block_reason
            if block_reason is None:
                block_reason = "missing_book"

        return cls(
            contract_key=contract_key,
            book=book,
            rules_text=str(rules_text or ""),
            rules_source=str(rules_source or ""),
            quote_evidence_status=status,
            quote_block_reason=block_reason,
            executable_evidence=executable,
            source_context={
                str(key): str(value)
                for key, value in dict(source_context or {}).items()
                if str(key).strip() and str(value or "").strip()
            },
        )

    def to_artifact_dict(self) -> dict[str, Any]:
        book = self.book
        return {
            "advisory_only": self.advisory_only,
            "not_for_runtime_policy": self.not_for_runtime_policy,
            "all_mids_executable_evidence": self.all_mids_executable_evidence,
            "venue": self.contract_key.venue,
            "venue_market_id": self.contract_key.venue_market_id,
            "venue_token_id": self.contract_key.venue_token_id,
            "asset_id": self.contract_key.asset_id,
            "normalized_event_id": self.contract_key.normalized_event_id,
            "side": self.contract_key.side,
            "underlying": self.contract_key.underlying,
            "expiry_ts_utc": self.contract_key.expiry_ts_utc,
            "target_price": self.contract_key.target_price,
            "settlement_source": self.contract_key.settlement_source,
            "contract_class": self.contract_key.contract_class,
            "rules_text": self.rules_text,
            "rules_source": self.rules_source,
            "question": self.source_context.get("question", ""),
            "title": self.source_context.get("title", ""),
            "event_title": self.source_context.get("event_title", ""),
            "slug": self.source_context.get("slug", ""),
            "event_slug": self.source_context.get("event_slug", ""),
            "quote_evidence_status": self.quote_evidence_status,
            "quote_block_reason": self.quote_block_reason,
            "executable_evidence": self.executable_evidence,
            "book_two_sided": bool(book and book.is_two_sided),
            "best_bid": book.best_bid if book else None,
            "best_ask": book.best_ask if book else None,
            "mid_executable": book.mid_executable if book else None,
            "spread_bps": book.spread_bps if book else None,
            "depth_notional_1pct": book.depth_notional_1pct if book else 0.0,
            "snapshot_ts_ms": book.snapshot_ts_ms if book else 0,
        }


LevelLike = Mapping[str, object] | Sequence[object]


def _normalize_levels(levels: Iterable[LevelLike], *, reverse: bool) -> tuple[tuple[float, float], ...]:
    normalized: list[tuple[float, float]] = []
    for level in levels:
        parsed = _parse_level(level)
        if parsed is None:
            return ()
        normalized.append(parsed)
    return tuple(sorted(normalized, key=lambda item: item[0], reverse=reverse))


def _parse_level(level: LevelLike) -> tuple[float, float] | None:
    if isinstance(level, Mapping):
        price_raw = level.get("px", level.get("price"))
        size_raw = level.get("sz", level.get("size"))
    else:
        if len(level) < 2:
            return None
        price_raw = level[0]
        size_raw = level[1]

    if isinstance(price_raw, bool) or isinstance(size_raw, bool):
        return None
    try:
        price = float(price_raw)  # type: ignore[arg-type]
        size = float(size_raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or not math.isfinite(size):
        return None
    if price <= 0 or price > 1 or size <= 0:
        return None
    return price, size


def _depth_notional_within_one_pct(
    bids: tuple[tuple[float, float], ...],
    asks: tuple[tuple[float, float], ...],
    mid: float,
) -> float:
    if mid <= 0:
        return 0.0
    lower = mid * 0.99
    upper = mid * 1.01
    bid_depth = sum(price * size for price, size in bids if price >= lower)
    ask_depth = sum(price * size for price, size in asks if price <= upper)
    return min(bid_depth, ask_depth)
