from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from src.sim.portfolio import PortfolioState


@dataclass(slots=True, frozen=True)
class ExecutionConfig:
    fee_bps: float = 2.0
    slippage_bps: float = 5.0
    risk_per_trade: float = 0.02
    max_position_notional: float = 100.0
    max_total_notional: float = 300.0
    hard_stop_loss: float = -20.0
    daily_stop_loss: float = -10.0


@dataclass(slots=True, frozen=True)
class SimTrade:
    market_id: str
    side: str
    quantity: float
    fill_price: float
    fee_paid: float


def _enforce_stops(portfolio: PortfolioState, cfg: ExecutionConfig) -> bool:
    if portfolio.daily_pnl <= cfg.hard_stop_loss:
        portfolio.halted_hard = True
    if portfolio.daily_pnl <= cfg.daily_stop_loss:
        portfolio.halted_daily = True
    return not (portfolio.halted_hard or portfolio.halted_daily)


def execute(
    *,
    portfolio: PortfolioState,
    market_id: str,
    side: str,
    mid_price: float,
    confidence: float,
    cfg: ExecutionConfig,
    trading_day: dt.date | None = None,
) -> SimTrade | None:
    if trading_day is not None:
        portfolio.roll_day(trading_day)
    if not _enforce_stops(portfolio, cfg):
        return None
    if mid_price <= 0:
        return None
    if side not in {"buy", "sell"}:
        return None
    sign = 1.0 if side == "buy" else -1.0
    slipped = mid_price * (1 + sign * cfg.slippage_bps / 10_000)
    notional_target = max(0.0, portfolio.cash * cfg.risk_per_trade * max(0.0, confidence))
    qty_risk = notional_target / abs(slipped) if slipped else 0.0

    current_market = portfolio.market_exposures.get(market_id, 0.0)
    gross_excluding = portfolio.gross_exposure_notional - abs(current_market)

    max_qty = qty_risk
    for cap in (cfg.max_position_notional, cfg.max_total_notional - gross_excluding):
        if cap <= 0:
            return None
        max_qty = min(max_qty, cap / abs(slipped))

    qty = max(0.0, max_qty)
    if qty <= 0:
        return None

    signed_notional = sign * slipped * qty
    fee = abs(signed_notional) * cfg.fee_bps / 10_000
    portfolio.cash -= fee
    portfolio.daily_pnl -= fee
    portfolio.apply_trade_notional(market_id, signed_notional)
    _enforce_stops(portfolio, cfg)
    return SimTrade(market_id=market_id, side=side, quantity=qty, fill_price=slipped, fee_paid=fee)
