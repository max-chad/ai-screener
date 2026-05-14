from __future__ import annotations

from dataclasses import dataclass, field
import math
from types import MappingProxyType
from typing import Mapping

from src.forecast.features import ForecastFeatureVector


@dataclass(slots=True, frozen=True)
class ForecastTrainingSample:
    timestamp: int
    realized_probability: float
    feature_vector: ForecastFeatureVector
    sample_weight: float = 1.0
    horizon: int = 1
    label_source: str = "current_scan"


@dataclass(slots=True, frozen=True)
class HybridModelConfig:
    signal_edge_weight: float = 0.45
    confidence_edge_weight: float = 0.15
    semantic_support_weight: float = 0.12
    feedback_edge_weight: float = 0.18
    structural_edge_weight: float = 0.16
    liquidity_edge_weight: float = 0.08
    volume_support_weight: float = 0.05
    spread_penalty_weight: float = 0.12
    monitor_penalty_weight: float = 0.08
    stress_penalty_weight: float = 0.12
    max_feature_residual: float = 0.18
    family_shrinkage: float = 3.0
    min_family_samples: int = 2
    max_family_bias: float = 0.12
    max_global_bias: float = 0.05
    max_total_residual: float = 0.45


@dataclass(slots=True, frozen=True)
class HybridPrediction:
    market_prior: float
    predicted_probability: float
    residual: float
    feature_residual: float
    global_bias: float
    family_bias: float


@dataclass(slots=True, frozen=True)
class HybridModel:
    config: HybridModelConfig
    global_bias: float = 0.0
    family_biases: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))
    trained_samples: int = 0

    def __post_init__(self) -> None:
        normalized_biases: dict[str, float] = {}
        for family, raw_bias in dict(self.family_biases).items():
            normalized_biases[str(family)] = _clip(_safe_float(raw_bias, 0.0), self.config.max_family_bias)
        object.__setattr__(self, "family_biases", MappingProxyType(normalized_biases))
        object.__setattr__(self, "global_bias", _clip(self.global_bias, self.config.max_global_bias))

    def predict(self, feature_vector: ForecastFeatureVector) -> HybridPrediction:
        feature_residual = _feature_residual(feature_vector, self.config)
        family_bias = self.family_biases.get(feature_vector.family, 0.0)
        total_residual = _clip(feature_residual + self.global_bias + family_bias, self.config.max_total_residual)
        predicted_probability = _clamp_probability(feature_vector.market_prior + total_residual)
        return HybridPrediction(
            market_prior=feature_vector.market_prior,
            predicted_probability=predicted_probability,
            residual=predicted_probability - feature_vector.market_prior,
            feature_residual=feature_residual,
            global_bias=self.global_bias,
            family_bias=family_bias,
        )


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _clamp_probability(value: float) -> float:
    return min(1.0, max(0.0, _safe_float(value, 0.5)))


def _clip(value: float, cap: float) -> float:
    limit = abs(_safe_float(cap, 0.0))
    return min(limit, max(-limit, _safe_float(value, 0.0)))


def _feature_value(feature_vector: ForecastFeatureVector, key: str) -> float:
    return _safe_float(feature_vector.feature_values.get(key, 0.0), 0.0)


def _feature_residual(feature_vector: ForecastFeatureVector, config: HybridModelConfig) -> float:
    positive = (
        config.signal_edge_weight * _feature_value(feature_vector, "signal_edge")
        + config.confidence_edge_weight * _feature_value(feature_vector, "confidence_edge")
        + config.semantic_support_weight * _feature_value(feature_vector, "semantic_support")
        + config.feedback_edge_weight * _feature_value(feature_vector, "feedback_edge")
        + config.structural_edge_weight * _feature_value(feature_vector, "structural_edge")
        + config.liquidity_edge_weight * _feature_value(feature_vector, "liquidity_edge")
        + config.volume_support_weight * _feature_value(feature_vector, "volume_support")
    )
    penalties = (
        config.spread_penalty_weight * _feature_value(feature_vector, "spread_penalty")
        + config.monitor_penalty_weight * _feature_value(feature_vector, "monitor_penalty")
        + config.stress_penalty_weight * _feature_value(feature_vector, "stress_penalty")
    )
    return _clip(positive - penalties, config.max_feature_residual)


def _sample_weight(sample: ForecastTrainingSample) -> float:
    weight = _safe_float(sample.sample_weight, 1.0)
    return weight if weight > 0.0 else 1.0


def fit_hybrid_model(
    samples: list[ForecastTrainingSample],
    config: HybridModelConfig | None = None,
) -> HybridModel:
    effective_config = config or HybridModelConfig()
    if not samples:
        return HybridModel(config=effective_config)

    adjusted_residuals: list[tuple[str, float, float]] = []
    weighted_sum = 0.0
    total_weight = 0.0
    for sample in sorted(samples, key=lambda item: item.timestamp):
        realized = _clamp_probability(sample.realized_probability)
        baseline = sample.feature_vector.market_prior + _feature_residual(sample.feature_vector, effective_config)
        residual = realized - baseline
        weight = _sample_weight(sample)
        adjusted_residuals.append((sample.feature_vector.family, residual, weight))
        weighted_sum += residual * weight
        total_weight += weight

    global_bias = _clip(weighted_sum / total_weight if total_weight else 0.0, effective_config.max_global_bias)
    family_totals: dict[str, tuple[float, float]] = {}
    for family, residual, weight in adjusted_residuals:
        running_sum, running_weight = family_totals.get(family, (0.0, 0.0))
        family_totals[family] = (running_sum + residual * weight, running_weight + weight)

    family_biases: dict[str, float] = {}
    for family, (family_sum, family_weight) in family_totals.items():
        if family_weight < effective_config.min_family_samples:
            continue
        family_mean = family_sum / family_weight
        shrink = family_weight / (family_weight + effective_config.family_shrinkage)
        family_biases[family] = _clip((family_mean - global_bias) * shrink, effective_config.max_family_bias)

    return HybridModel(
        config=effective_config,
        global_bias=global_bias,
        family_biases=MappingProxyType(family_biases),
        trained_samples=len(samples),
    )
