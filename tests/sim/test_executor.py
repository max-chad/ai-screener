import datetime as dt

from src.sim.executor import ExecutionConfig, execute
from src.sim.portfolio import PortfolioState


def test_executor_buy_and_sell_and_caps() -> None:
    p = PortfolioState(cash=1000.0)
    cfg = ExecutionConfig(max_position_notional=100, max_total_notional=100)
    t1 = execute(portfolio=p, market_id="m1", side="buy", mid_price=1.0, confidence=1.0, cfg=cfg, trading_day=dt.date(2026,1,1))
    assert t1 is not None
    t2 = execute(portfolio=p, market_id="m1", side="sell", mid_price=1.0, confidence=1.0, cfg=cfg, trading_day=dt.date(2026,1,1))
    assert t2 is not None


def test_daily_stop_resets_next_day() -> None:
    p = PortfolioState(cash=1000.0, daily_pnl=-11, current_day=dt.date(2026,1,1), halted_daily=True)
    cfg = ExecutionConfig(daily_stop_loss=-10)
    assert execute(portfolio=p, market_id="m1", side="buy", mid_price=1.0, confidence=1.0, cfg=cfg, trading_day=dt.date(2026,1,1)) is None
    trade = execute(portfolio=p, market_id="m1", side="buy", mid_price=1.0, confidence=1.0, cfg=cfg, trading_day=dt.date(2026,1,2))
    assert trade is not None


def test_invalid_side_fails_closed_without_mutation() -> None:
    p = PortfolioState(cash=1000.0)
    cfg = ExecutionConfig()

    trade = execute(
        portfolio=p,
        market_id="m1",
        side="hold",
        mid_price=1.0,
        confidence=1.0,
        cfg=cfg,
        trading_day=dt.date(2026, 1, 1),
    )

    assert trade is None
    assert p.cash == 1000.0
    assert p.daily_pnl == 0.0
    assert p.market_exposures == {}
