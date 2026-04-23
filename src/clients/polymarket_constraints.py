from __future__ import annotations

import math
from typing import Any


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
    tick_size = _first_positive_float(payloads, "minimum_tick_size", "min_tick_size", "tick_size")
    if tick_size is None or tick_size <= 0.0 or tick_size >= 1.0:
        return None
    return tick_size


def extract_minimum_order_size(*payloads: Any) -> float | None:
    return _first_positive_float(payloads, "minimum_order_size", "min_order_size")


def extract_seconds_delay(*payloads: Any) -> float | None:
    delay = _first_positive_float(payloads, "seconds_delay", "order_delay_seconds")
    if delay is None:
        return None
    return max(0.0, delay)


def extract_maker_base_fee_bps(*payloads: Any) -> float | None:
    value = _to_float_or_none(_read_first(payloads, "maker_base_fee", "maker_fee_bps"))
    if value is None or value < 0.0:
        return None
    return value


def extract_taker_base_fee_bps(*payloads: Any) -> float | None:
    value = _to_float_or_none(_read_first(payloads, "taker_base_fee", "base_fee", "taker_fee_bps"))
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


def normalize_market_constraints(*payloads: Any) -> dict[str, Any]:
    rewards_min_size, rewards_max_spread = _extract_rewards(payloads)
    return {
        "minimum_tick_size": extract_minimum_tick_size(*payloads),
        "minimum_order_size": extract_minimum_order_size(*payloads),
        "seconds_delay": extract_seconds_delay(*payloads),
        "maker_base_fee": extract_maker_base_fee_bps(*payloads),
        "taker_base_fee": extract_taker_base_fee_bps(*payloads),
        "rewards_min_size": rewards_min_size,
        "rewards_max_spread": rewards_max_spread,
        "clear_book_on_start": extract_clear_book_on_start(*payloads),
        "market_tags": extract_market_tags(*payloads),
    }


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

