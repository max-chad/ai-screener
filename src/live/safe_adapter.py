from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

OrderSide = Literal["buy", "sell"]


@dataclass(slots=True, frozen=True)
class LiveOrderRequest:
    market_id: str
    side: OrderSide
    notional: float


@dataclass(slots=True, frozen=True)
class LiveSafetyConfig:
    enabled: bool = False
    kill_switch: bool = True
    allowed_markets: tuple[str, ...] = ()
    max_order_notional: float = 100.0


@dataclass(slots=True, frozen=True)
class LiveOrderDecision:
    allowed: bool
    reasons: tuple[str, ...]


def evaluate_live_order(request: LiveOrderRequest, config: LiveSafetyConfig) -> LiveOrderDecision:
    reasons: list[str] = []

    if not config.enabled:
        reasons.append("live_trading_disabled")
    if config.kill_switch:
        reasons.append("kill_switch_enabled")
    if config.allowed_markets and request.market_id not in set(config.allowed_markets):
        reasons.append("market_not_allowlisted")
    if not math.isfinite(config.max_order_notional) or config.max_order_notional <= 0:
        reasons.append("invalid_max_order_notional_config")
    elif request.notional > config.max_order_notional:
        reasons.append("order_notional_too_large")
    if request.notional <= 0:
        reasons.append("order_notional_non_positive")
    if not math.isfinite(request.notional):
        reasons.append("order_notional_not_finite")

    return LiveOrderDecision(allowed=not reasons, reasons=tuple(reasons))
