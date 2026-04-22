from __future__ import annotations

from types import MappingProxyType

from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.forecast.scorecards import build_forecast_scorecards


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
    horizon: int,
    prior: float,
    realized: float,
    signal_edge: float,
    feedback_edge: float,
    structural_edge: float,
    market_id: str | None = None,
) -> ForecastTrainingSample:
    features = {key: 0.0 for key in _ALL_FEATURE_KEYS}
    features.update(
        {
            "signal_edge": signal_edge,
            "confidence_edge": signal_edge * 0.8,
            "semantic_support": signal_edge * 0.5,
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
            hypothesis_id=f"{family}-{horizon}-{timestamp}",
            market_id=market_id or f"market-{family}",
            family=family,
            market_prior=prior,
            feature_values=MappingProxyType(features),
        ),
        horizon=horizon,
        label_source="future_journal",
    )


def test_build_forecast_scorecards_reports_strong_weak_and_skipped_segments() -> None:
    strong_samples = [
        _sample(1, family="strong_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="strong_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="strong_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(4, family="strong_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]
    weak_samples = [
        _sample(10, family="weak_family", horizon=1, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(11, family="weak_family", horizon=1, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(12, family="weak_family", horizon=1, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(13, family="weak_family", horizon=1, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]
    thin_samples = [
        _sample(20, family="thin_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.18),
        _sample(21, family="thin_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.18),
    ]

    summary = build_forecast_scorecards(
        strong_samples + weak_samples + thin_samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
    )

    assert [(card.family, str(card.horizon), card.rows, card.evaluation.accepted) for card in summary.scorecards] == [
        ("strong_family", "1", 4, True),
        ("weak_family", "1", 4, False),
    ]
    assert summary.accepted_segment_keys == ("strong_family@1",)
    assert summary.rejected_segment_keys == ("weak_family@1",)
    assert [
        {
            "family": card.family,
            "horizon": str(card.horizon),
            "dominant_market": card.dominant_market,
            "dominant_market_share": round(card.dominant_market_share, 2),
            "warning": card.dominance_warning,
        }
        for card in summary.scorecards
    ] == [
        {
            "family": "strong_family",
            "horizon": "1",
            "dominant_market": "market-strong_family",
            "dominant_market_share": 1.0,
            "warning": "dominant_market_within_segment",
        },
        {
            "family": "weak_family",
            "horizon": "1",
            "dominant_market": "market-weak_family",
            "dominant_market_share": 1.0,
            "warning": "dominant_market_within_segment",
        },
    ]
    assert summary.dominance_warning_segments == ("strong_family@1", "weak_family@1")
    assert [
        {"family": skipped.family, "horizon": str(skipped.horizon), "rows": skipped.rows, "reason": skipped.reason}
        for skipped in summary.skipped_slices
    ] == [
        {"family": "thin_family", "horizon": "2", "rows": 2, "reason": "insufficient_rows"},
    ]
