from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Literal

OrderSide = Literal["buy", "sell"]


@dataclass(slots=True, frozen=True)
class LiveOrderRequest:
    market_id: str
    side: OrderSide
    notional: float
    token_id: str = ""
    family: str = ""
    freshness_timestamp: str = ""
    duplicate_order_key: str = ""
    current_market_exposure: float | None = None
    current_family_exposure: float | None = None


@dataclass(slots=True, frozen=True)
class LiveSafetyConfig:
    enabled: bool = False
    kill_switch: bool = True
    allowed_markets: tuple[str, ...] = ()
    blocked_families: tuple[str, ...] = ()
    require_resting_order_lifecycle_readiness: bool = False
    resting_order_lifecycle_ready: bool = False
    max_order_notional: float = 100.0
    require_freshness: bool = False
    max_data_age_seconds: float | None = None
    max_future_data_age_seconds: float = 5.0
    freshness_reference_time: dt.datetime | None = None
    require_unique_order: bool = False
    seen_order_keys: tuple[str, ...] = ()
    enforce_market_exposure_limit: bool = False
    max_cumulative_market_notional: float | None = None
    enforce_family_exposure_limit: bool = False
    max_cumulative_family_notional: float | None = None


@dataclass(slots=True, frozen=True)
class LiveOrderDecision:
    allowed: bool
    reasons: tuple[str, ...]


def evaluate_live_family_eligibility(request: LiveOrderRequest, config: LiveSafetyConfig) -> LiveOrderDecision:
    family = str(request.family or "").strip()
    if family and family in set(config.blocked_families):
        return LiveOrderDecision(allowed=False, reasons=("family_batch_live_ineligible",))
    return LiveOrderDecision(allowed=True, reasons=())


def _parse_timestamp(raw: str) -> dt.datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _normalize_reference_time(value: dt.datetime | None) -> dt.datetime:
    reference_time = value or dt.datetime.now(tz=dt.timezone.utc)
    if reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=dt.timezone.utc)
    return reference_time.astimezone(dt.timezone.utc)


def evaluate_live_order(request: LiveOrderRequest, config: LiveSafetyConfig) -> LiveOrderDecision:
    reasons: list[str] = []
    family_eligibility = evaluate_live_family_eligibility(request, config)
    reasons.extend(family_eligibility.reasons)

    if config.require_resting_order_lifecycle_readiness and not config.resting_order_lifecycle_ready:
        reasons.append("resting_order_mode_unsupported")
    if not config.enabled:
        reasons.append("live_trading_disabled")
    if config.kill_switch:
        reasons.append("kill_switch_enabled")
    if not config.allowed_markets:
        reasons.append("market_allowlist_empty")
    elif request.market_id not in set(config.allowed_markets):
        reasons.append("market_not_allowlisted")
    if not math.isfinite(config.max_order_notional) or config.max_order_notional <= 0:
        reasons.append("invalid_max_order_notional_config")
    elif request.notional > config.max_order_notional:
        reasons.append("order_notional_too_large")
    if request.notional <= 0:
        reasons.append("order_notional_non_positive")
    if not math.isfinite(request.notional):
        reasons.append("order_notional_not_finite")
    if config.require_freshness:
        max_data_age_seconds = config.max_data_age_seconds
        if max_data_age_seconds is None or not math.isfinite(max_data_age_seconds) or max_data_age_seconds <= 0:
            reasons.append("invalid_max_data_age_seconds_config")
        max_future_data_age_seconds = config.max_future_data_age_seconds
        if not math.isfinite(max_future_data_age_seconds) or max_future_data_age_seconds < 0.0:
            reasons.append("invalid_max_future_data_age_seconds_config")

        freshness_timestamp = str(request.freshness_timestamp or "").strip()
        if not freshness_timestamp:
            reasons.append("freshness_timestamp_missing")
        else:
            parsed_timestamp = _parse_timestamp(freshness_timestamp)
            if parsed_timestamp is None:
                reasons.append("freshness_timestamp_invalid")
            elif max_data_age_seconds is not None and math.isfinite(max_data_age_seconds) and max_data_age_seconds > 0:
                reference_time = _normalize_reference_time(config.freshness_reference_time)
                age_seconds = (reference_time - parsed_timestamp).total_seconds()
                if age_seconds < -max_future_data_age_seconds:
                    reasons.append("freshness_timestamp_from_future")
                elif age_seconds > max_data_age_seconds:
                    reasons.append("stale_data")

    if config.require_unique_order:
        duplicate_order_key = str(request.duplicate_order_key or "").strip()
        if not duplicate_order_key:
            reasons.append("duplicate_order_key_missing")
        elif duplicate_order_key in set(config.seen_order_keys):
            reasons.append("duplicate_order_detected")

    if config.enforce_market_exposure_limit:
        max_cumulative_market_notional = config.max_cumulative_market_notional
        if (
            max_cumulative_market_notional is None
            or not math.isfinite(max_cumulative_market_notional)
            or max_cumulative_market_notional <= 0
        ):
            reasons.append("invalid_max_cumulative_market_notional_config")

        market_exposure = request.current_market_exposure
        if market_exposure is None:
            reasons.append("market_exposure_missing")
        elif not math.isfinite(market_exposure) or market_exposure < 0:
            reasons.append("market_exposure_invalid")
        elif (
            max_cumulative_market_notional is not None
            and math.isfinite(max_cumulative_market_notional)
            and max_cumulative_market_notional > 0
            and market_exposure + request.notional > max_cumulative_market_notional
        ):
            reasons.append("market_exposure_limit_exceeded")

    if config.enforce_family_exposure_limit:
        max_cumulative_family_notional = config.max_cumulative_family_notional
        if (
            max_cumulative_family_notional is None
            or not math.isfinite(max_cumulative_family_notional)
            or max_cumulative_family_notional <= 0
        ):
            reasons.append("invalid_max_cumulative_family_notional_config")

        family = str(request.family or "").strip()
        if not family:
            reasons.append("family_exposure_family_missing")

        family_exposure = request.current_family_exposure
        if family_exposure is None:
            reasons.append("family_exposure_missing")
        elif not math.isfinite(family_exposure) or family_exposure < 0:
            reasons.append("family_exposure_invalid")
        elif (
            family
            and max_cumulative_family_notional is not None
            and math.isfinite(max_cumulative_family_notional)
            and max_cumulative_family_notional > 0
            and family_exposure + request.notional > max_cumulative_family_notional
        ):
            reasons.append("family_exposure_limit_exceeded")

    return LiveOrderDecision(allowed=not reasons, reasons=tuple(reasons))
