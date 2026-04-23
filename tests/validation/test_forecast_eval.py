from __future__ import annotations

from types import MappingProxyType

from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.validation.forecast_eval import evaluate_forecast_model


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


def _sample(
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


def test_evaluate_forecast_model_beats_market_baseline_when_features_are_predictive() -> None:
    samples = [
        _sample(1, family="positive_family", prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="negative_family", prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="positive_family", prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.19, structural_edge=0.20),
        _sample(4, family="negative_family", prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(5, family="positive_family", prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.18, structural_edge=0.19),
        _sample(6, family="negative_family", prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19),
        _sample(7, family="positive_family", prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.17, structural_edge=0.18),
        _sample(8, family="negative_family", prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18),
    ]

    result = evaluate_forecast_model(samples, min_train_size=4, n_splits=2, cost_bps=4.0)

    assert len(result.folds) == 2
    assert result.mean_hybrid_brier < result.mean_baseline_brier
    assert result.mean_hybrid_log_loss < result.mean_baseline_log_loss
    assert result.mean_hybrid_net_pnl_bps > result.mean_baseline_net_pnl_bps
    assert result.accepted is True


def test_evaluate_forecast_model_uses_market_specific_costs_from_current_scan_rows() -> None:
    samples = [
        _sample(1, family="positive_family", prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="negative_family", prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="positive_family", prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.19, structural_edge=0.20),
        _sample(4, family="negative_family", prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(5, family="positive_family", prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.18, structural_edge=0.19),
        _sample(6, family="negative_family", prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19),
        _sample(7, family="positive_family", prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.17, structural_edge=0.18),
        _sample(8, family="negative_family", prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18),
    ]

    flat = evaluate_forecast_model(samples, min_train_size=4, n_splits=2, cost_bps=4.0)
    dynamic = evaluate_forecast_model(
        samples,
        min_train_size=4,
        n_splits=2,
        cost_bps=4.0,
        current_scan_rows=[
            {"market_id": "market-positive_family", "taker_base_fee": 400},
            {"market_id": "market-negative_family", "taker_base_fee": 400},
        ],
    )

    assert dynamic.mean_hybrid_net_pnl_bps < flat.mean_hybrid_net_pnl_bps
    assert (flat.mean_hybrid_net_pnl_bps - dynamic.mean_hybrid_net_pnl_bps) > 100.0
