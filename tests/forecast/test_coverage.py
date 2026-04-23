from __future__ import annotations

from types import MappingProxyType

from src.forecast.coverage import summarize_forecast_coverage
from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample


def _sample(hypothesis_id: str, *, market_id: str, family: str, horizon: int) -> ForecastTrainingSample:
    return ForecastTrainingSample(
        timestamp=1,
        realized_probability=0.75,
        feature_vector=ForecastFeatureVector(
            hypothesis_id=hypothesis_id,
            market_id=market_id,
            family=family,
            market_prior=0.55,
            feature_values=MappingProxyType({}),
        ),
        horizon=horizon,
        label_source="future_journal",
    )


def test_summarize_forecast_coverage_reports_sparse_slices_and_concentration() -> None:
    samples = [
        _sample("a-1", market_id="m-a", family="family_a", horizon=1),
        _sample("a-2", market_id="m-a", family="family_a", horizon=1),
        _sample("a-3", market_id="m-a", family="family_a", horizon=2),
        _sample("b-1", market_id="m-b", family="family_b", horizon=1),
    ]

    summary = summarize_forecast_coverage(
        samples,
        min_rows_per_family_horizon=2,
        concentration_threshold=0.7,
    )

    assert summary.total_rows == 4
    assert dict(summary.family_counts) == {"family_a": 3, "family_b": 1}
    assert dict(summary.horizon_counts) == {"1": 3, "2": 1}
    assert dict(summary.market_counts) == {"m-a": 3, "m-b": 1}
    assert summary.family_horizon_counts == {
        "family_a": {"1": 2, "2": 1},
        "family_b": {"1": 1},
    }
    assert [
        {"family": slice_.family, "horizon": str(slice_.horizon), "rows": slice_.rows}
        for slice_ in summary.sparse_family_horizon_slices
    ] == [
        {"family": "family_a", "horizon": "2", "rows": 1},
        {"family": "family_b", "horizon": "1", "rows": 1},
    ]
    assert summary.warning_codes == (
        "dominant_family_concentration",
        "dominant_market_concentration",
        "sparse_family_horizon_slice",
    )
    assert summary.dominant_family == "family_a"
    assert summary.dominant_market == "m-a"


def test_summarize_forecast_coverage_handles_empty_samples() -> None:
    summary = summarize_forecast_coverage(())

    assert summary.total_rows == 0
    assert dict(summary.family_counts) == {}
    assert summary.warning_codes == ("dataset_empty",)
