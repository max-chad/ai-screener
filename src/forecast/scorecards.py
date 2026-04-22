from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from src.forecast.hybrid_model import ForecastTrainingSample
from src.validation.forecast_eval import ForecastEvalResult, evaluate_forecast_model


@dataclass(slots=True, frozen=True)
class ForecastScorecard:
    family: str
    horizon: int
    rows: int
    evaluation: ForecastEvalResult


@dataclass(slots=True, frozen=True)
class ForecastScorecardSkippedSlice:
    family: str
    horizon: int
    rows: int
    reason: str


@dataclass(slots=True, frozen=True)
class ForecastScorecardSummary:
    scorecards: tuple[ForecastScorecard, ...]
    skipped_slices: tuple[ForecastScorecardSkippedSlice, ...]
    accepted_segment_keys: tuple[str, ...]
    rejected_segment_keys: tuple[str, ...]


def _segment_key(family: str, horizon: int) -> str:
    return f"{family}@{horizon}"


def build_forecast_scorecards(
    samples: Iterable[ForecastTrainingSample],
    *,
    min_rows_per_slice: int = 4,
    min_train_size: int = 2,
    n_splits: int = 2,
    cost_bps: float = 4.0,
) -> ForecastScorecardSummary:
    grouped: dict[tuple[str, int], list[ForecastTrainingSample]] = {}
    for sample in samples:
        family = str(sample.feature_vector.family or "unknown")
        horizon = int(sample.horizon)
        grouped.setdefault((family, horizon), []).append(sample)

    scorecards: list[ForecastScorecard] = []
    skipped_slices: list[ForecastScorecardSkippedSlice] = []
    accepted_segment_keys: list[str] = []
    rejected_segment_keys: list[str] = []
    required_rows = max(2, int(min_rows_per_slice), int(min_train_size) + 1)

    for (family, horizon), grouped_samples in sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1])):
        ordered_samples = sorted(grouped_samples, key=lambda sample: sample.timestamp)
        rows = len(ordered_samples)
        if rows < required_rows:
            skipped_slices.append(
                ForecastScorecardSkippedSlice(
                    family=family,
                    horizon=horizon,
                    rows=rows,
                    reason="insufficient_rows",
                )
            )
            continue
        evaluation = evaluate_forecast_model(
            ordered_samples,
            min_train_size=max(1, int(min_train_size)),
            n_splits=max(1, int(n_splits)),
            cost_bps=max(0.0, float(cost_bps)),
        )
        scorecards.append(
            ForecastScorecard(
                family=family,
                horizon=horizon,
                rows=rows,
                evaluation=evaluation,
            )
        )
        key = _segment_key(family, horizon)
        if evaluation.accepted:
            accepted_segment_keys.append(key)
        else:
            rejected_segment_keys.append(key)

    return ForecastScorecardSummary(
        scorecards=tuple(scorecards),
        skipped_slices=tuple(skipped_slices),
        accepted_segment_keys=tuple(accepted_segment_keys),
        rejected_segment_keys=tuple(rejected_segment_keys),
    )
