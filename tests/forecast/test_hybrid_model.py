from __future__ import annotations

from types import MappingProxyType

from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample, fit_hybrid_model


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
    spread_penalty: float = 0.0,
    stress_penalty: float = 0.0,
) -> ForecastTrainingSample:
    features = {key: 0.0 for key in _ALL_FEATURE_KEYS}
    features.update(
        {
            "signal_edge": signal_edge,
            "confidence_edge": signal_edge * 0.8,
            "semantic_support": signal_edge * 0.5,
            "feedback_edge": feedback_edge,
            "structural_edge": structural_edge,
            "liquidity_edge": max(-0.4, min(0.4, structural_edge * 0.4)),
            "volume_support": 0.12,
            "spread_penalty": spread_penalty,
            "stress_penalty": stress_penalty,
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


def test_fit_hybrid_model_learns_family_biases_and_directional_predictions() -> None:
    samples = [
        _sample(1, family="positive_family", prior=0.58, realized=0.83, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="positive_family", prior=0.57, realized=0.79, signal_edge=0.16, feedback_edge=0.18, structural_edge=0.21),
        _sample(3, family="negative_family", prior=0.42, realized=0.16, signal_edge=-0.18, feedback_edge=-0.21, structural_edge=-0.19),
        _sample(4, family="negative_family", prior=0.44, realized=0.19, signal_edge=-0.15, feedback_edge=-0.18, structural_edge=-0.17),
    ]

    model = fit_hybrid_model(samples)

    positive_prediction = model.predict(samples[0].feature_vector)
    negative_prediction = model.predict(samples[-1].feature_vector)

    assert model.family_biases["positive_family"] > model.family_biases["negative_family"]
    assert positive_prediction.predicted_probability > samples[0].feature_vector.market_prior
    assert negative_prediction.predicted_probability < samples[-1].feature_vector.market_prior
    assert 0.0 <= positive_prediction.predicted_probability <= 1.0
    assert 0.0 <= negative_prediction.predicted_probability <= 1.0


def test_empty_hybrid_model_defaults_to_market_prior_when_features_are_neutral() -> None:
    model = fit_hybrid_model([])
    vector = ForecastFeatureVector(
        hypothesis_id="neutral",
        market_id="market-neutral",
        family="neutral_family",
        market_prior=0.51,
        feature_values=MappingProxyType({key: 0.0 for key in _ALL_FEATURE_KEYS}),
    )

    prediction = model.predict(vector)

    assert prediction.predicted_probability == 0.51
    assert prediction.residual == 0.0
