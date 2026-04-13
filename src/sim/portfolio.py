from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field


@dataclass(slots=True)
class PortfolioState:
    cash: float
    daily_pnl: float = 0.0
    halted_hard: bool = False
    halted_daily: bool = False
    current_day: dt.date | None = None
    market_exposures: dict[str, float] = field(default_factory=dict)
    gross_exposure_notional: float = 0.0

    def roll_day(self, day: dt.date) -> None:
        if self.current_day != day:
            self.current_day = day
            self.daily_pnl = 0.0
            self.halted_daily = False

    def apply_trade_notional(self, market_id: str, signed_notional: float) -> None:
        prev = self.market_exposures.get(market_id, 0.0)
        new = prev + signed_notional
        self.market_exposures[market_id] = new
        self.gross_exposure_notional += abs(new) - abs(prev)
