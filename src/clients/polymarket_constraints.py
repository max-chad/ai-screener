from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
from typing import Any

INVALID_BOOK_PRICE = "invalid_book_price"
INVALID_BOOK_SIZE = "invalid_book_size"
ONE_SIDED_OR_EMPTY_BOOK = "one_sided_or_empty_book"
CROSSED_BOOK = "crossed_book"


@dataclass(slots=True, frozen=True)
class TakerFeeQuote:
    fee_rate_bps: float
    fee_bps: float
    fee_notional: float
    source: str


@dataclass(slots=True, frozen=True)
class ProbabilityBookLevel:
    price: float
    size: float


@dataclass(slots=True, frozen=True)
class ProbabilityBookLevelValidation:
    level: ProbabilityBookLevel | None
    block_reason: str | None = None


@dataclass(slots=True, frozen=True)
class ProbabilityBookQuoteSummary:
    block_reason: str | None
    best_bid: float | None
    best_ask: float | None
    midpoint: float | None
    spread: float | None
    spread_bps: float | None
    bid_count: int
    ask_count: int

    @property
    def executable_quote(self) -> bool:
        return self.block_reason is None


_MISSING_BOOK_FIELD = object()


def _read_field(payload: Any, *keys: str) -> Any:
    if payload is None:
        return None
    if isinstance(payload, dict):
        for key in keys:
            if key in payload:
                return payload.get(key)
        return None
    for key in keys:
        if hasattr(payload, key):
            return getattr(payload, key)
    if hasattr(payload, "__dict__") and isinstance(payload.__dict__, dict):
        for key in keys:
            if key in payload.__dict__:
                return payload.__dict__.get(key)
    return None


def _to_non_bool_finite_float(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _raw_probability_book_level_fields(level: Any) -> tuple[Any, Any]:
    if isinstance(level, Mapping):
        return (
            level.get("price", level.get("px", _MISSING_BOOK_FIELD)),
            level.get("size", level.get("sz", level.get("quantity", _MISSING_BOOK_FIELD))),
        )
    if isinstance(level, (list, tuple)):
        price = level[0] if len(level) >= 1 else _MISSING_BOOK_FIELD
        size = level[1] if len(level) >= 2 else _MISSING_BOOK_FIELD
        return price, size
    return _MISSING_BOOK_FIELD, _MISSING_BOOK_FIELD


def validate_probability_book_level(level: Any) -> ProbabilityBookLevelValidation:
    raw_price, raw_size = _raw_probability_book_level_fields(level)
    price = _to_non_bool_finite_float(raw_price)
    if price is None or not (0.0 < price <= 1.0):
        return ProbabilityBookLevelValidation(level=None, block_reason=INVALID_BOOK_PRICE)

    size = _to_non_bool_finite_float(raw_size)
    if size is None or size <= 0.0:
        return ProbabilityBookLevelValidation(level=None, block_reason=INVALID_BOOK_SIZE)

    return ProbabilityBookLevelValidation(level=ProbabilityBookLevel(price=price, size=size))


def probability_book_level_block_reason(level: Any) -> str | None:
    return validate_probability_book_level(level).block_reason


def probability_book_side_block_reason(levels: Any) -> str | None:
    if not isinstance(levels, list):
        return INVALID_BOOK_PRICE

    has_invalid_size = False
    for level in levels:
        reason = probability_book_level_block_reason(level)
        if reason == INVALID_BOOK_PRICE:
            return INVALID_BOOK_PRICE
        if reason == INVALID_BOOK_SIZE:
            has_invalid_size = True
    return INVALID_BOOK_SIZE if has_invalid_size else None


def probability_book_payload_block_reason(book: Any) -> str | None:
    if not isinstance(book, Mapping):
        return None
    has_invalid_size = False
    for key in ("bids", "asks"):
        if key not in book:
            continue
        reason = probability_book_side_block_reason(book.get(key))
        if reason == INVALID_BOOK_PRICE:
            return INVALID_BOOK_PRICE
        if reason == INVALID_BOOK_SIZE:
            has_invalid_size = True
    return INVALID_BOOK_SIZE if has_invalid_size else None


def normalize_probability_book_levels(levels: Any, *, side: str, depth: int | None = None) -> tuple[tuple[float, float], ...]:
    if not isinstance(levels, list):
        return ()
    normalized: list[tuple[float, float]] = []
    for level in levels:
        result = validate_probability_book_level(level)
        if result.level is not None:
            normalized.append((result.level.price, result.level.size))
    normalized.sort(key=lambda item: item[0], reverse=side == "bid")
    return tuple(normalized if depth is None else normalized[:depth])


def summarize_probability_book_quote(book: Any) -> ProbabilityBookQuoteSummary:
    reason = probability_book_payload_block_reason(book)
    bids = normalize_probability_book_levels(book.get("bids") if isinstance(book, Mapping) else [], side="bid")
    asks = normalize_probability_book_levels(book.get("asks") if isinstance(book, Mapping) else [], side="ask")

    if reason is not None:
        return ProbabilityBookQuoteSummary(
            block_reason=reason,
            best_bid=None,
            best_ask=None,
            midpoint=None,
            spread=None,
            spread_bps=None,
            bid_count=len(bids),
            ask_count=len(asks),
        )
    if not bids or not asks:
        return ProbabilityBookQuoteSummary(
            block_reason=ONE_SIDED_OR_EMPTY_BOOK,
            best_bid=None,
            best_ask=None,
            midpoint=None,
            spread=None,
            spread_bps=None,
            bid_count=len(bids),
            ask_count=len(asks),
        )

    best_bid = bids[0][0]
    best_ask = asks[0][0]
    if best_ask < best_bid:
        return ProbabilityBookQuoteSummary(
            block_reason=CROSSED_BOOK,
            best_bid=None,
            best_ask=None,
            midpoint=None,
            spread=None,
            spread_bps=None,
            bid_count=len(bids),
            ask_count=len(asks),
        )

    midpoint = (best_bid + best_ask) / 2.0
    spread = best_ask - best_bid
    spread_bps = (spread / midpoint) * 10_000.0 if midpoint > 0.0 else None
    return ProbabilityBookQuoteSummary(
        block_reason=None,
        best_bid=best_bid,
        best_ask=best_ask,
        midpoint=midpoint,
        spread=spread,
        spread_bps=spread_bps,
        bid_count=len(bids),
        ask_count=len(asks),
    )


def _to_float_or_none(raw: Any) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _to_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _first_positive_float(payloads: tuple[Any, ...], *keys: str) -> float | None:
    for payload in payloads:
        value = _to_float_or_none(_read_field(payload, *keys))
        if value is not None and value > 0.0:
            return value
    return None


def extract_minimum_tick_size(*payloads: Any) -> float | None:
    tick_size = _first_positive_float(payloads, "minimum_tick_size", "min_tick_size", "tick_size", "mts")
    if tick_size is None or tick_size <= 0.0 or tick_size >= 1.0:
        return None
    return tick_size


def extract_minimum_order_size(*payloads: Any) -> float | None:
    return _first_positive_float(payloads, "minimum_order_size", "min_order_size", "mos")


def extract_order_amount_step(*payloads: Any) -> float | None:
    return _first_positive_float(payloads, "order_amount_step", "oas")


def extract_seconds_delay(*payloads: Any) -> float | None:
    delay = _first_positive_float(payloads, "seconds_delay", "order_delay_seconds")
    if delay is None:
        return None
    return max(0.0, delay)


def extract_maker_base_fee_bps(*payloads: Any) -> float | None:
    value = _to_float_or_none(_read_first(payloads, "maker_base_fee", "maker_fee_bps", "mbf"))
    if value is None or value < 0.0:
        return None
    return value


def _extract_fee_data_rate_bps(*payloads: Any) -> float | None:
    for payload in payloads:
        fee_data = _read_field(payload, "fd", "feeData", "fee_data")
        if not isinstance(fee_data, dict):
            continue
        value = _to_float_or_none(_read_field(fee_data, "r", "rate", "takerRate"))
        if value is None or value < 0.0:
            continue
        return value * 10_000.0 if value <= 1.0 else value
    return None


def extract_taker_base_fee_bps(*payloads: Any) -> float | None:
    fee_data_rate = _extract_fee_data_rate_bps(*payloads)
    if fee_data_rate is not None:
        return fee_data_rate
    value = _to_float_or_none(_read_first(payloads, "taker_base_fee", "base_fee", "taker_fee_bps", "tbf"))
    if value is None or value < 0.0:
        return None
    return value


def _read_first(payloads: tuple[Any, ...], *keys: str) -> Any:
    for payload in payloads:
        value = _read_field(payload, *keys)
        if value is not None:
            return value
    return None


def _extract_rewards(payloads: tuple[Any, ...]) -> tuple[float | None, float | None]:
    for payload in payloads:
        rewards = _read_field(payload, "rewards")
        if not isinstance(rewards, dict):
            continue
        min_size = _to_float_or_none(rewards.get("min_size"))
        max_spread = _to_float_or_none(rewards.get("max_spread"))
        return (
            min_size if min_size is not None and min_size >= 0.0 else None,
            max_spread if max_spread is not None and max_spread >= 0.0 else None,
        )
    return None, None


def extract_market_tags(*payloads: Any) -> tuple[str, ...]:
    for payload in payloads:
        raw_tags = _read_field(payload, "tags")
        if isinstance(raw_tags, list):
            return tuple(dict.fromkeys(str(tag).strip() for tag in raw_tags if str(tag).strip()))
        if isinstance(raw_tags, tuple):
            return tuple(dict.fromkeys(str(tag).strip() for tag in raw_tags if str(tag).strip()))
    return ()


def extract_clear_book_on_start(*payloads: Any) -> bool:
    value = _read_first(payloads, "clearBookOnStart", "clear_book_on_start")
    return _to_bool(value)


def extract_fees_enabled(*payloads: Any) -> bool:
    value = _read_first(payloads, "feesEnabled", "fees_enabled")
    return _to_bool(value)


def extract_fee_schedule(*payloads: Any) -> dict[str, Any]:
    for payload in payloads:
        value = _read_field(payload, "feeSchedule", "fee_schedule")
        if isinstance(value, dict):
            return dict(value)
    return {}


def normalize_market_constraints(*payloads: Any) -> dict[str, Any]:
    rewards_min_size, rewards_max_spread = _extract_rewards(payloads)
    return {
        "minimum_tick_size": extract_minimum_tick_size(*payloads),
        "minimum_order_size": extract_minimum_order_size(*payloads),
        "order_amount_step": extract_order_amount_step(*payloads),
        "seconds_delay": extract_seconds_delay(*payloads),
        "maker_base_fee": extract_maker_base_fee_bps(*payloads),
        "taker_base_fee": extract_taker_base_fee_bps(*payloads),
        "fee_schedule": extract_fee_schedule(*payloads),
        "fees_enabled": extract_fees_enabled(*payloads),
        "rewards_min_size": rewards_min_size,
        "rewards_max_spread": rewards_max_spread,
        "clear_book_on_start": extract_clear_book_on_start(*payloads),
        "market_tags": extract_market_tags(*payloads),
    }


def estimate_taker_fee_quote(
    *payloads: Any,
    price: float,
    notional: float,
    fallback_fee_bps: float = 0.0,
) -> TakerFeeQuote:
    normalized_price = _to_float_or_none(price)
    normalized_notional = _to_float_or_none(notional)
    normalized_fallback_fee_bps = _to_float_or_none(fallback_fee_bps)
    if normalized_notional is None or normalized_notional < 0.0:
        normalized_notional = 0.0
    if normalized_fallback_fee_bps is None or normalized_fallback_fee_bps < 0.0:
        normalized_fallback_fee_bps = 0.0

    fee_rate_bps = extract_taker_base_fee_bps(*payloads)
    if fee_rate_bps is not None and fee_rate_bps > 0.0 and normalized_price is not None and 0.0 < normalized_price < 1.0:
        fee_bps = fee_rate_bps * max(0.0, 1.0 - normalized_price)
        source = "market_info"
    elif fee_rate_bps is not None and fee_rate_bps <= 0.0:
        fee_bps = 0.0
        source = "market_info"
    else:
        fee_bps = normalized_fallback_fee_bps
        source = "fallback_floor" if fee_bps > 0.0 else "missing"

    fee_notional = normalized_notional * fee_bps / 10_000.0
    return TakerFeeQuote(
        fee_rate_bps=round(max(0.0, fee_rate_bps or 0.0), 6),
        fee_bps=round(max(0.0, fee_bps), 3),
        fee_notional=round(max(0.0, fee_notional), 6),
        source=source,
    )


def _extract_book_side_prices(payload: Any, side_key: str) -> tuple[float, ...]:
    raw_levels = _read_field(payload, side_key)
    if not isinstance(raw_levels, list):
        return ()
    prices: list[float] = []
    for level in raw_levels:
        if isinstance(level, (list, tuple)) and level:
            price = _to_float_or_none(level[0])
        else:
            price = _to_float_or_none(_read_field(level, "price", "px"))
        if price is None or not (0.0 < price < 1.0):
            continue
        prices.append(price)
    return tuple(prices)


def _extract_best_book_price(*payloads: Any, side_key: str) -> float | None:
    for payload in payloads:
        prices = _extract_book_side_prices(payload, side_key)
        if not prices:
            continue
        return min(prices) if side_key == "asks" else max(prices)
    return None


def is_marketable_limit_order(price: float, side: str, *payloads: Any) -> bool:
    normalized_price = _to_float_or_none(price)
    if normalized_price is None or not (0.0 < normalized_price < 1.0):
        return False
    normalized_side = str(side or "").strip().lower()
    if normalized_side == "buy":
        best_ask = _extract_best_book_price(*payloads, side_key="asks")
        return best_ask is not None and normalized_price + 1e-12 >= best_ask
    if normalized_side == "sell":
        best_bid = _extract_best_book_price(*payloads, side_key="bids")
        return best_bid is not None and normalized_price - 1e-12 <= best_bid
    return False


def coerce_price_to_tick(price: float, tick_size: float, side: str, *, strict_bound: bool = False) -> float:
    if not math.isfinite(price) or not (0.0 < price < 1.0):
        raise ValueError("invalid price")
    if not math.isfinite(tick_size) or tick_size <= 0.0 or tick_size >= 1.0:
        raise ValueError("invalid tick_size")
    normalized_side = str(side or "").strip().lower()
    if normalized_side not in {"buy", "sell"}:
        raise ValueError("invalid side")

    steps_raw = price / tick_size
    if normalized_side == "sell":
        steps = math.ceil(steps_raw - 1e-12)
    else:
        steps = math.floor(steps_raw + 1e-12)
    rounded = _clamp_tick_price(steps * tick_size, tick_size)
    if strict_bound:
        if normalized_side == "sell" and rounded + 1e-12 < price:
            raise ValueError("sell price rounded below bound")
        if normalized_side == "buy" and rounded - 1e-12 > price:
            raise ValueError("buy price rounded above bound")
    return rounded


def adverse_price_to_tick(price: float, tick_size: float, side: str) -> float:
    if not math.isfinite(price) or not (0.0 < price < 1.0):
        raise ValueError("invalid price")
    if not math.isfinite(tick_size) or tick_size <= 0.0 or tick_size >= 1.0:
        raise ValueError("invalid tick_size")
    normalized_side = str(side or "").strip().lower()
    if normalized_side not in {"buy", "sell"}:
        raise ValueError("invalid side")

    steps_raw = price / tick_size
    if normalized_side == "buy":
        steps = math.ceil(steps_raw - 1e-12)
    else:
        steps = math.floor(steps_raw + 1e-12)
    return _clamp_tick_price(steps * tick_size, tick_size)


def _clamp_tick_price(price: float, tick_size: float) -> float:
    return round(max(tick_size, min(1.0 - tick_size, price)), 12)
