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


def _sample(timestamp: int, *, market_id: str) -> ForecastTrainingSample:
    return ForecastTrainingSample(
        timestamp=timestamp,
        realized_probability=1.0 if timestamp % 2 else 0.0,
        feature_vector=ForecastFeatureVector(
            hypothesis_id=f"h-{timestamp}",
            market_id=market_id,
            family="family_x",
            market_prior=0.5,
            feature_values=MappingProxyType({key: 0.0 for key in _ALL_FEATURE_KEYS}),
        ),
        horizon=1,
        label_source="future_journal",
    )


def test_build_forecast_scorecards_flags_market_dominance_within_segment() -> None:
    samples = [
        _sample(1, market_id="market-a"),
        _sample(2, market_id="market-a"),
        _sample(3, market_id="market-a"),
        _sample(4, market_id="market-b"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        dominance_threshold=0.7,
    )

    assert len(summary.scorecards) == 1
    card = summary.scorecards[0]
    assert dict(card.market_counts) == {"market-a": 3, "market-b": 1}
    assert card.dominant_market == "market-a"
    assert round(card.dominant_market_share, 2) == 0.75
    assert card.dominance_warning == "dominant_market_within_segment"
    assert summary.dominance_warning_segments == ("family_x@1",)
