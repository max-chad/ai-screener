from __future__ import annotations

from types import MappingProxyType

from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.validation.backtester import TradeObservation, run_backtest


_ALL_FEATURE_KEYS = {
    "signal_edge",
    "confidence_edge",
    "semantic_support",
    "feedback_edge",
    "structural_edge",
    "liquidity_edge",
    "volume_support",
    "spread_penalty",
    "monitor_penalty",
    "stress_penalty",
}


def _forecast_sample(
    timestamp: int,
    *,
    family: str,
    prior: float,
    realized: float,
    signal_edge: float,
    feedback_edge: float,
    structural_edge: float,
) -> ForecastTrainingSample:
    features = {key: 0.0 for key in _ALL_FEATURE_KEYS}
    features.update(
        {
            "signal_edge": signal_edge,
            "confidence_edge": signal_edge * 0.8,
            "semantic_support": signal_edge * 0.6,
            "feedback_edge": feedback_edge,
            "structural_edge": structural_edge,
            "liquidity_edge": structural_edge * 0.3,
            "volume_support": 0.08,
            "spread_penalty": 0.02,
        }
    )
    return ForecastTrainingSample(
        timestamp=timestamp,
        realized_probability=realized,
        feature_vector=ForecastFeatureVector(
            hypothesis_id=f"{family}-{timestamp}",
            market_id=f"market-{family}",
            family=family,
            market_prior=prior,
            feature_values=MappingProxyType(features),
        ),
    )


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


def test_backtester_attaches_forecast_eval_when_samples_are_provided() -> None:
    trades = [
        TradeObservation(timestamp=1, pnl=1.0, regime="r1", notional=1),
        TradeObservation(timestamp=2, pnl=-0.2, regime="r1", notional=1),
        TradeObservation(timestamp=3, pnl=0.8, regime="r2", notional=1),
        TradeObservation(timestamp=4, pnl=0.3, regime="r2", notional=1),
        TradeObservation(timestamp=5, pnl=0.4, regime="r1", notional=1),
    ]
    forecast_samples = [
        _forecast_sample(1, family="positive_family", prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _forecast_sample(2, family="negative_family", prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _forecast_sample(3, family="positive_family", prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.19, structural_edge=0.20),
        _forecast_sample(4, family="negative_family", prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _forecast_sample(5, family="positive_family", prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.18, structural_edge=0.19),
        _forecast_sample(6, family="negative_family", prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19),
    ]

    result = run_backtest(
        trades,
        min_samples=3,
        forecast_samples=forecast_samples,
        forecast_min_train_size=4,
        forecast_n_splits=2,
    )

    assert result.forecast_eval is not None
    assert result.forecast_eval.mean_hybrid_brier < result.forecast_eval.mean_baseline_brier
