from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Mapping, Sequence

MarketDataEventType = Literal["snapshot", "book", "trade", "unknown"]
_MISSING = object()


@dataclass(slots=True, frozen=True)
class MarketDataBookLevel:
    price: float
    size: float


@dataclass(slots=True, frozen=True)
class MarketDataUpdate:
    sequence: int
    event_type: MarketDataEventType
    market_id: str
    best_bid: MarketDataBookLevel | None = None
    best_ask: MarketDataBookLevel | None = None
    mid_price: float | None = None
    spread: float | None = None
    trade_price: float | None = None
    trade_size: float | None = None
    trade_side: str = ""
    received_at: float | None = None
    raw_payload: Mapping[str, object] | None = None


@dataclass(slots=True, frozen=True)
class MarketDataSnapshot:
    message_count: int = 0
    last_sequence: int | None = None
    sequence_gap_count: int = 0
    last_activity_at: float | None = None
    market_id: str = ""
    best_bid: MarketDataBookLevel | None = None
    best_ask: MarketDataBookLevel | None = None
    mid_price: float | None = None
    spread: float | None = None
    last_trade_price: float | None = None
    last_trade_size: float | None = None
    last_trade_side: str = ""


def _as_mapping(candidate: object) -> Mapping[str, object]:
    if isinstance(candidate, Mapping):
        return candidate
    return {}


def _coalesce_text(*candidates: object) -> str:
    for candidate in candidates:
        text = str(candidate or "").strip()
        if text:
            return text
    return ""


def _coalesce_float(*candidates: object) -> float | None:
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        try:
            return float(candidate)
        except (TypeError, ValueError):
            continue
    return None


def _normalize_text(value: object) -> str:
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def _normalize_event_type(raw_event_type: object) -> MarketDataEventType:
    event_type = _normalize_text(raw_event_type)
    if event_type in {"snapshot", "book_snapshot", "l2_snapshot"}:
        return "snapshot"
    if event_type in {"book", "quote", "l2update", "l2_update", "book_update"}:
        return "book"
    if event_type in {"trade", "last_trade", "fill"}:
        return "trade"
    return "unknown"


def _normalize_side(raw_side: object) -> str:
    side = _normalize_text(raw_side)
    if side in {"bid", "buy"}:
        return "buy"
    if side in {"ask", "sell"}:
        return "sell"
    return side


def _parse_sequence(payload: Mapping[str, object]) -> int:
    for key in ("sequence", "seq", "offset"):
        raw_value = payload.get(key)
        if raw_value in (None, ""):
            continue
        try:
            sequence = int(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("sequence must be an integer") from exc
        if sequence < 0:
            raise ValueError("sequence must be non-negative")
        return sequence
    raise ValueError("sequence is required")


def _parse_level(candidate: object) -> MarketDataBookLevel | None:
    if isinstance(candidate, Mapping):
        raw_price = candidate.get("price")
        raw_size = candidate.get("size", candidate.get("quantity", candidate.get("amount")))
    elif isinstance(candidate, Sequence) and not isinstance(candidate, (str, bytes, bytearray)):
        if len(candidate) < 2:
            raise ValueError("book level sequence must include price and size")
        raw_price, raw_size = candidate[0], candidate[1]
    else:
        raise ValueError("book level must be a mapping or sequence")

    price = _coalesce_float(raw_price)
    size = _coalesce_float(raw_size)
    if price is None or size is None:
        raise ValueError("book level must include numeric price and size")
    if size <= 0:
        return None
    return MarketDataBookLevel(price=price, size=size)


def _best_level(levels: object, *, side: Literal["bid", "ask"]) -> MarketDataBookLevel | None:
    if levels is None:
        return None
    if not isinstance(levels, Sequence) or isinstance(levels, (str, bytes, bytearray)):
        raise ValueError(f"{side} levels must be a sequence")

    parsed_levels = [level for candidate in levels if (level := _parse_level(candidate)) is not None]
    if not parsed_levels:
        return None
    if side == "bid":
        return max(parsed_levels, key=lambda level: level.price)
    return min(parsed_levels, key=lambda level: level.price)


def _extract_side_candidate(
    envelope: Mapping[str, object],
    book_payload: Mapping[str, object],
    *,
    key: str,
    side: Literal["bid", "ask"],
) -> object:
    if key in book_payload:
        return _best_level(book_payload.get(key), side=side)
    if key in envelope:
        return _best_level(envelope.get(key), side=side)
    return _MISSING


def _book_metrics(
    best_bid: MarketDataBookLevel | None,
    best_ask: MarketDataBookLevel | None,
) -> tuple[float | None, float | None]:
    if best_bid is None or best_ask is None:
        return None, None
    return (best_bid.price + best_ask.price) / 2.0, best_ask.price - best_bid.price


class PolymarketMarketDataChannel:
    def __init__(self) -> None:
        self._message_count = 0
        self._last_sequence: int | None = None
        self._sequence_gap_count = 0
        self._last_activity_at: float | None = None
        self._market_id = ""
        self._best_bid: MarketDataBookLevel | None = None
        self._best_ask: MarketDataBookLevel | None = None
        self._last_trade_price: float | None = None
        self._last_trade_size: float | None = None
        self._last_trade_side = ""

    def consume(
        self,
        payload: Mapping[str, object],
        *,
        received_at: float | None = None,
    ) -> MarketDataUpdate:
        envelope = _as_mapping(payload)
        book_payload = _as_mapping(envelope.get("book"))
        trade_payload = _as_mapping(envelope.get("trade"))
        sequence = _parse_sequence(envelope)

        if self._last_sequence is not None:
            if sequence <= self._last_sequence:
                raise ValueError("sequence must increase monotonically")
            self._sequence_gap_count += max(0, sequence - self._last_sequence - 1)

        event_type = _normalize_event_type(
            envelope.get("event_type") or envelope.get("event") or envelope.get("type")
        )
        observed_at = _coalesce_float(
            received_at,
            envelope.get("timestamp"),
            envelope.get("ts"),
            envelope.get("time"),
            trade_payload.get("timestamp"),
        )
        self._market_id = _coalesce_text(
            envelope.get("market_id"),
            book_payload.get("market_id"),
            trade_payload.get("market_id"),
            self._market_id,
        )

        best_bid_candidate = _extract_side_candidate(envelope, book_payload, key="bids", side="bid")
        best_ask_candidate = _extract_side_candidate(envelope, book_payload, key="asks", side="ask")
        if best_bid_candidate is not _MISSING:
            self._best_bid = best_bid_candidate
        if best_ask_candidate is not _MISSING:
            self._best_ask = best_ask_candidate

        trade_price = _coalesce_float(trade_payload.get("price"), envelope.get("price"))
        trade_size = _coalesce_float(
            trade_payload.get("size"),
            trade_payload.get("quantity"),
            envelope.get("size"),
            envelope.get("quantity"),
        )
        trade_side = _normalize_side(trade_payload.get("side") or envelope.get("side"))
        if trade_price is not None:
            self._last_trade_price = trade_price
        if trade_size is not None:
            self._last_trade_size = trade_size
        if trade_side:
            self._last_trade_side = trade_side

        self._message_count += 1
        self._last_sequence = sequence
        if observed_at is not None:
            self._last_activity_at = observed_at

        mid_price, spread = _book_metrics(self._best_bid, self._best_ask)
        return MarketDataUpdate(
            sequence=sequence,
            event_type=event_type,
            market_id=self._market_id,
            best_bid=self._best_bid,
            best_ask=self._best_ask,
            mid_price=mid_price,
            spread=spread,
            trade_price=trade_price,
            trade_size=trade_size,
            trade_side=trade_side,
            received_at=observed_at,
            raw_payload=envelope,
        )

    def snapshot(self) -> MarketDataSnapshot:
        mid_price, spread = _book_metrics(self._best_bid, self._best_ask)
        return MarketDataSnapshot(
            message_count=self._message_count,
            last_sequence=self._last_sequence,
            sequence_gap_count=self._sequence_gap_count,
            last_activity_at=self._last_activity_at,
            market_id=self._market_id,
            best_bid=self._best_bid,
            best_ask=self._best_ask,
            mid_price=mid_price,
            spread=spread,
            last_trade_price=self._last_trade_price,
            last_trade_size=self._last_trade_size,
            last_trade_side=self._last_trade_side,
        )


__all__ = [
    "MarketDataBookLevel",
    "MarketDataEventType",
    "MarketDataSnapshot",
    "MarketDataUpdate",
    "PolymarketMarketDataChannel",
]
