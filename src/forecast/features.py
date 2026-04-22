from __future__ import annotations

from dataclasses import dataclass, field
import math
from types import MappingProxyType
from typing import Iterable, Mapping

from src.agents.discovery_agent import Hypothesis
from src.validation.feedback import FeedbackSummary, build_feedback_feature_snapshot


_FEATURE_KEYS = (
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
)


@dataclass(slots=True, frozen=True)
class ForecastFeatureVector:
    hypothesis_id: str
    market_id: str
    family: str
    market_prior: float
    feature_values: Mapping[str, float] = field(default_factory=dict)
    monitor_only: bool = False

    def __post_init__(self) -> None:
        normalized: dict[str, float] = {key: 0.0 for key in _FEATURE_KEYS}
        for key, raw_value in dict(self.feature_values).items():
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                value = 0.0
            if not math.isfinite(value):
                value = 0.0
            normalized[str(key)] = value
        object.__setattr__(self, "feature_values", MappingProxyType(normalized))
        object.__setattr__(self, "market_prior", _clamp_probability(self.market_prior))


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _clamp_probability(value: object) -> float:
    return min(1.0, max(0.0, _safe_float(value, 0.5)))


def _clamp(value: float, lower: float, upper: float) -> float:
    return min(upper, max(lower, value))


def _split_tokens(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        return tuple(token.strip() for token in raw.split(",") if token.strip())
    if isinstance(raw, Iterable):
        return tuple(str(token).strip() for token in raw if str(token).strip())
    token = str(raw or "").strip()
    return (token,) if token else ()


def _metadata_bool(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _normalized_volume_support(raw_volume: object) -> float:
    volume = _safe_float(raw_volume, 0.0)
    if volume <= 0.0:
        return 0.0
    return _clamp(math.log10(1.0 + volume) / 6.0 - 0.5, -0.5, 0.5)


def _normalized_structural_edge(raw_edge_bps: object, opportunity_score: float) -> float:
    executable_edge = _safe_float(raw_edge_bps, 0.0)
    normalized_edge = _clamp(executable_edge / 250.0, -1.0, 1.0)
    opportunity_component = (opportunity_score - 0.5) * 0.5
    return _clamp(normalized_edge + opportunity_component, -1.0, 1.0)


def build_forecast_feature_vector(
    hypothesis: Hypothesis,
    *,
    feedback_summary: FeedbackSummary | None = None,
) -> ForecastFeatureVector:
    metadata = dict(hypothesis.metadata)
    market_id = str(metadata.get("market_id", hypothesis.hypothesis_id)).strip() or hypothesis.hypothesis_id
    family = str(metadata.get("family", "unknown")).strip() or "unknown"
    market_prior = _clamp_probability(metadata.get("reference_price", hypothesis.confidence))
    model_confidence = _clamp_probability(hypothesis.confidence)
    signal_strength = _clamp_probability(metadata.get("signal_strength", model_confidence))
    semantic_risk = _clamp_probability(metadata.get("semantic_risk_score", 0.0))
    semantic_ambiguity = _clamp_probability(metadata.get("semantic_ambiguity_score", 0.0))
    semantic_claim_confidence = _clamp_probability(metadata.get("semantic_claim_confidence", 0.0))
    spread_bps = max(0.0, _safe_float(metadata.get("spread_bps", 0.0), 0.0))
    liquidity_score = _clamp(_safe_float(metadata.get("liquidity_score", 0.5), 0.5), 0.0, 1.0)
    fill_ratio = _clamp(_safe_float(metadata.get("structural_pair_fill_ratio", 0.5), 0.5), 0.0, 1.0)
    opportunity_score = _clamp(_safe_float(metadata.get("structural_opportunity_score", 0.5), 0.5), 0.0, 1.0)
    feedback_snapshot = build_feedback_feature_snapshot(family=family, market_id=market_id, summary=feedback_summary)
    monitor_only = _metadata_bool(metadata.get("monitor_only", False))
    semantic_flag_count = len(_split_tokens(metadata.get("semantic_risk_flags", ""))) + len(
        _split_tokens(metadata.get("semantic_ambiguity_flags", ""))
    )
    stress_penalty = _clamp(
        0.35 * len(_split_tokens(metadata.get("structural_pair_stress_driver_reasons", "")))
        + 0.25 * len(_split_tokens(metadata.get("structural_pair_comparison_reasons", "")))
        + 0.10 * semantic_flag_count,
        0.0,
        1.0,
    )
    feedback_edge = ((feedback_snapshot.family_score + feedback_snapshot.market_score) / 2.0) - 0.5
    feature_values = {
        "signal_edge": _clamp(signal_strength - market_prior, -1.0, 1.0),
        "confidence_edge": _clamp(model_confidence - market_prior, -1.0, 1.0),
        "semantic_support": _clamp(semantic_claim_confidence - max(semantic_risk, semantic_ambiguity), -1.0, 1.0),
        "feedback_edge": _clamp(feedback_edge, -1.0, 1.0),
        "structural_edge": _normalized_structural_edge(
            metadata.get("structural_pair_executable_edge_bps", metadata.get("structural_net_edge_bps", 0.0)),
            opportunity_score,
        ),
        "liquidity_edge": _clamp((liquidity_score - 0.5) + (fill_ratio - 0.5) * 0.5, -1.0, 1.0),
        "volume_support": _normalized_volume_support(metadata.get("volume", 0.0)),
        "spread_penalty": _clamp(spread_bps / 200.0, 0.0, 1.0),
        "monitor_penalty": 1.0 if monitor_only else 0.0,
        "stress_penalty": stress_penalty,
    }
    return ForecastFeatureVector(
        hypothesis_id=hypothesis.hypothesis_id,
        market_id=market_id,
        family=family,
        market_prior=market_prior,
        feature_values=feature_values,
        monitor_only=monitor_only,
    )


def build_forecast_feature_vectors(
    hypotheses: Iterable[Hypothesis],
    *,
    feedback_summary: FeedbackSummary | None = None,
) -> tuple[ForecastFeatureVector, ...]:
    return tuple(build_forecast_feature_vector(hypothesis, feedback_summary=feedback_summary) for hypothesis in hypotheses)
