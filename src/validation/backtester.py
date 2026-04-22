from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from src.forecast.hybrid_model import ForecastTrainingSample
from src.validation.forecast_eval import ForecastEvalResult, evaluate_forecast_model
from src.validation.robustness import RobustnessDecision, evaluate_robustness


@dataclass(slots=True, frozen=True)
class TradeObservation:
    timestamp: int
    pnl: float
    regime: str
    notional: float = 1.0


@dataclass(slots=True, frozen=True)
class BacktestMetrics:
    win_rate: float
    expectancy: float
    max_drawdown: float
    turnover: float
    stability_by_regime: Mapping[str, float]


@dataclass(slots=True, frozen=True)
class WalkForwardFold:
    train_size: int
    test_size: int


@dataclass(slots=True, frozen=True)
class BacktestResult:
    metrics: BacktestMetrics
    folds: tuple[WalkForwardFold, ...]
    robustness: RobustnessDecision
    forecast_eval: ForecastEvalResult | None = None


def _compute_metrics(trades: list[TradeObservation]) -> BacktestMetrics:
    pnls = [t.pnl for t in trades]
    wins = sum(1 for pnl in pnls if pnl > 0)
    win_rate = wins / len(trades) if trades else 0.0
    expectancy = (sum(pnls) / len(pnls)) if pnls else 0.0
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    turnover = sum(abs(trade.notional) for trade in trades)
    by_regime: dict[str, list[float]] = {}
    for trade in trades:
        by_regime.setdefault(trade.regime, []).append(trade.pnl)
    stability = {regime: (sum(values) / len(values) if values else 0.0) for regime, values in by_regime.items()}
    return BacktestMetrics(win_rate, expectancy, max_drawdown, turnover, MappingProxyType(dict(stability)))


def _walk_forward_folds(trades: list[TradeObservation], n_splits: int) -> tuple[WalkForwardFold, ...]:
    total = len(trades)
    if total < 2 or n_splits <= 0:
        return ()
    splits = min(n_splits, total - 1)
    block = max(1, total // (splits + 1))
    folds: list[WalkForwardFold] = []
    for index in range(1, splits + 1):
        train_size = min(index * block, total - 1)
        test_size = total - train_size
        fold = WalkForwardFold(train_size, test_size)
        if not folds or folds[-1] != fold:
            folds.append(fold)
    return tuple(folds)


def run_backtest(
    trades: list[TradeObservation],
    min_samples: int = 5,
    n_splits: int = 3,
    *,
    forecast_samples: list[ForecastTrainingSample] | None = None,
    forecast_min_train_size: int = 6,
    forecast_n_splits: int = 3,
    forecast_cost_bps: float = 4.0,
) -> BacktestResult:
    ordered = sorted(trades, key=lambda trade: trade.timestamp)
    metrics = _compute_metrics(ordered)
    folds = _walk_forward_folds(ordered, n_splits=n_splits)
    robustness = evaluate_robustness(ordered, metrics, min_samples=min_samples)
    forecast_eval = None
    if forecast_samples is not None:
        forecast_eval = evaluate_forecast_model(
            forecast_samples,
            min_train_size=forecast_min_train_size,
            n_splits=forecast_n_splits,
            cost_bps=forecast_cost_bps,
        )
    return BacktestResult(metrics=metrics, folds=folds, robustness=robustness, forecast_eval=forecast_eval)
