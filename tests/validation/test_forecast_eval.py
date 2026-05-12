from __future__ import annotations

from types import MappingProxyType, SimpleNamespace

import pytest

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


class _ResidualOnlyModel:
    def predict(self, feature_vector: ForecastFeatureVector) -> SimpleNamespace:
        return SimpleNamespace(
            predicted_probability=feature_vector.market_prior + feature_vector.feature_values["signal_edge"]
        )


def test_evaluate_forecast_model_exposes_alpha_metrics_and_bucket_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.validation.forecast_eval.fit_hybrid_model",
        lambda samples, config=None: _ResidualOnlyModel(),
    )
    samples = [
        _sample(1, family="eval_family", prior=0.50, realized=1.0, signal_edge=0.0, feedback_edge=0.0, structural_edge=0.0),
        _sample(2, family="eval_family", prior=0.50, realized=0.0, signal_edge=0.0, feedback_edge=0.0, structural_edge=0.0),
        _sample(3, family="eval_family", prior=0.60, realized=1.0, signal_edge=0.20, feedback_edge=0.0, structural_edge=0.0),
        _sample(4, family="eval_family", prior=0.40, realized=0.0, signal_edge=-0.20, feedback_edge=0.0, structural_edge=0.0),
        _sample(5, family="eval_family", prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.0, structural_edge=0.0),
        _sample(6, family="eval_family", prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=0.0, structural_edge=0.0),
    ]

    result = evaluate_forecast_model(
        samples,
        min_train_size=2,
        n_splits=1,
        cost_bps=0.0,
        probability_bucket_count=4,
    )

    assert len(result.folds) == 1
    fold = result.folds[0]
    assert fold.baseline_brier == pytest.approx(0.18125)
    assert fold.hybrid_brier == pytest.approx(0.065)
    assert fold.brier_improvement == pytest.approx(0.11625)
    assert fold.baseline_log_loss == pytest.approx(0.5543313122608056)
    assert fold.hybrid_log_loss == pytest.approx(0.2899092476264711)
    assert fold.log_loss_improvement == pytest.approx(0.2644220646343345)
    assert fold.calibration_bucket_count == 4

    assert result.mean_brier_improvement == pytest.approx(0.11625)
    assert result.mean_log_loss_improvement == pytest.approx(0.2644220646343345)
    assert result.calibration_bucket_count == 4
    assert result.accepted is True


def test_evaluate_forecast_model_reports_fail_closed_rejection_reasons(monkeypatch: pytest.MonkeyPatch) -> None:
    class _ContrarianModel:
        def predict(self, feature_vector: ForecastFeatureVector) -> SimpleNamespace:
            return SimpleNamespace(predicted_probability=1.0 - feature_vector.market_prior)

    monkeypatch.setattr(
        "src.validation.forecast_eval.fit_hybrid_model",
        lambda samples, config=None: _ContrarianModel(),
    )
    samples = [
        _sample(1, family="bad_family", prior=0.55, realized=1.0, signal_edge=0.10, feedback_edge=0.0, structural_edge=0.0),
        _sample(2, family="bad_family", prior=0.45, realized=0.0, signal_edge=-0.10, feedback_edge=0.0, structural_edge=0.0),
        _sample(3, family="bad_family", prior=0.56, realized=1.0, signal_edge=0.12, feedback_edge=0.0, structural_edge=0.0),
        _sample(4, family="bad_family", prior=0.44, realized=0.0, signal_edge=-0.12, feedback_edge=0.0, structural_edge=0.0),
    ]

    result = evaluate_forecast_model(samples, min_train_size=2, n_splits=1, cost_bps=4.0)

    assert result.accepted is False
    assert result.rejection_reasons == (
        "non_positive_brier_improvement",
        "non_positive_log_loss_improvement",
        "non_positive_net_pnl_delta",
    )


def test_evaluate_forecast_model_reports_no_oos_folds_as_rejection_reason() -> None:
    result = evaluate_forecast_model(
        [_sample(1, family="thin", prior=0.5, realized=1.0, signal_edge=0.0, feedback_edge=0.0, structural_edge=0.0)],
        min_train_size=4,
        n_splits=1,
    )

    assert result.accepted is False
    assert result.rejection_reasons == ("no_oos_folds",)
