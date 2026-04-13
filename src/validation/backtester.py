from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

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


def _compute_metrics(trades: list[TradeObservation]) -> BacktestMetrics:
    pnls = [t.pnl for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    win_rate = wins / len(trades) if trades else 0.0
    expectancy = (sum(pnls) / len(pnls)) if pnls else 0.0
    equity = 0.0
    peak = 0.0
    mdd = 0.0
    for p in pnls:
        equity += p
        peak = max(peak, equity)
        mdd = max(mdd, peak - equity)
    turnover = sum(abs(t.notional) for t in trades)
    by_regime: dict[str, list[float]] = {}
    for t in trades:
        by_regime.setdefault(t.regime, []).append(t.pnl)
    stability = {k: (sum(v) / len(v) if v else 0.0) for k, v in by_regime.items()}
    return BacktestMetrics(win_rate, expectancy, mdd, turnover, MappingProxyType(dict(stability)))


def _walk_forward_folds(trades: list[TradeObservation], n_splits: int) -> tuple[WalkForwardFold, ...]:
    total = len(trades)
    if total < 2 or n_splits <= 0:
        return ()
    splits = min(n_splits, total - 1)
    block = max(1, total // (splits + 1))
    folds: list[WalkForwardFold] = []
    for i in range(1, splits + 1):
        train = min(i * block, total - 1)
        test = total - train
        fold = WalkForwardFold(train, test)
        if not folds or folds[-1] != fold:
            folds.append(fold)
    return tuple(folds)


def run_backtest(trades: list[TradeObservation], min_samples: int = 5, n_splits: int = 3) -> BacktestResult:
    ordered = sorted(trades, key=lambda t: t.timestamp)
    metrics = _compute_metrics(ordered)
    folds = _walk_forward_folds(ordered, n_splits=n_splits)
    robustness = evaluate_robustness(ordered, metrics, min_samples=min_samples)
    return BacktestResult(metrics=metrics, folds=folds, robustness=robustness)
