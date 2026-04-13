from src.validation.backtester import TradeObservation, run_backtest


def test_backtester_metrics_and_folds_and_robustness() -> None:
    trades = [
        TradeObservation(timestamp=1, pnl=1.0, regime="r1", notional=1),
        TradeObservation(timestamp=2, pnl=-0.4, regime="r1", notional=1),
        TradeObservation(timestamp=3, pnl=0.8, regime="r2", notional=1),
        TradeObservation(timestamp=4, pnl=0.2, regime="r2", notional=1),
        TradeObservation(timestamp=5, pnl=0.3, regime="r1", notional=1),
    ]
    result = run_backtest(trades, min_samples=3, n_splits=10)
    assert result.metrics.win_rate > 0
    assert result.metrics.turnover == 5
    assert len(result.folds) > 0
    assert result.robustness.accepted is True


def test_backtester_rejects_insufficient_samples() -> None:
    result = run_backtest([TradeObservation(timestamp=1, pnl=1.0, regime="r1")], min_samples=2)
    assert result.robustness.accepted is False
