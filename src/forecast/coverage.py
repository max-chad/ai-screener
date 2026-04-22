from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Iterable, Mapping

from src.forecast.hybrid_model import ForecastTrainingSample


@dataclass(slots=True, frozen=True)
class ForecastCoverageSlice:
    family: str
    horizon: int
    rows: int


@dataclass(slots=True, frozen=True)
class ForecastCoverageSummary:
    total_rows: int
    family_counts: Mapping[str, int] = field(default_factory=dict)
    horizon_counts: Mapping[str, int] = field(default_factory=dict)
    market_counts: Mapping[str, int] = field(default_factory=dict)
    family_horizon_counts: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    sparse_family_horizon_slices: tuple[ForecastCoverageSlice, ...] = ()
    warning_codes: tuple[str, ...] = ()
    dominant_family: str | None = None
    dominant_family_share: float = 0.0
    dominant_market: str | None = None
    dominant_market_share: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "family_counts", MappingProxyType(dict(self.family_counts)))
        object.__setattr__(self, "horizon_counts", MappingProxyType(dict(self.horizon_counts)))
        object.__setattr__(self, "market_counts", MappingProxyType(dict(self.market_counts)))
        nested = {
            family: MappingProxyType(dict(counts))
            for family, counts in dict(self.family_horizon_counts).items()
        }
        object.__setattr__(self, "family_horizon_counts", MappingProxyType(nested))


def summarize_forecast_coverage(
    samples: Iterable[ForecastTrainingSample],
    *,
    min_rows_per_family_horizon: int = 3,
    concentration_threshold: float = 0.7,
) -> ForecastCoverageSummary:
    ordered_samples = tuple(samples)
    total_rows = len(ordered_samples)
    if total_rows == 0:
        return ForecastCoverageSummary(total_rows=0, warning_codes=("dataset_empty",))

    family_counts: dict[str, int] = {}
    horizon_counts: dict[str, int] = {}
    market_counts: dict[str, int] = {}
    family_horizon_counts: dict[str, dict[str, int]] = {}
    for sample in ordered_samples:
        family = str(sample.feature_vector.family or "unknown")
        horizon = str(int(sample.horizon))
        market_id = str(sample.feature_vector.market_id or "unknown")
        family_counts[family] = family_counts.get(family, 0) + 1
        horizon_counts[horizon] = horizon_counts.get(horizon, 0) + 1
        market_counts[market_id] = market_counts.get(market_id, 0) + 1
        family_horizon_counts.setdefault(family, {})[horizon] = family_horizon_counts.setdefault(family, {}).get(horizon, 0) + 1

    sparse_slices = tuple(
        ForecastCoverageSlice(family=family, horizon=int(horizon), rows=rows)
        for family, horizon_counts_map in sorted(family_horizon_counts.items())
        for horizon, rows in sorted(horizon_counts_map.items(), key=lambda item: int(item[0]))
        if rows < max(1, int(min_rows_per_family_horizon))
    )

    dominant_family = None
    dominant_family_share = 0.0
    if family_counts:
        dominant_family, dominant_family_rows = max(family_counts.items(), key=lambda item: (item[1], item[0]))
        dominant_family_share = dominant_family_rows / total_rows

    dominant_market = None
    dominant_market_share = 0.0
    if market_counts:
        dominant_market, dominant_market_rows = max(market_counts.items(), key=lambda item: (item[1], item[0]))
        dominant_market_share = dominant_market_rows / total_rows

    warning_codes: list[str] = []
    if dominant_family_share >= concentration_threshold:
        warning_codes.append("dominant_family_concentration")
    if dominant_market_share >= concentration_threshold:
        warning_codes.append("dominant_market_concentration")
    if sparse_slices:
        warning_codes.append("sparse_family_horizon_slice")

    return ForecastCoverageSummary(
        total_rows=total_rows,
        family_counts={family: family_counts[family] for family in sorted(family_counts)},
        horizon_counts={horizon: horizon_counts[horizon] for horizon in sorted(horizon_counts, key=int)},
        market_counts={market_id: market_counts[market_id] for market_id in sorted(market_counts)},
        family_horizon_counts={
            family: {horizon: family_horizon_counts[family][horizon] for horizon in sorted(family_horizon_counts[family], key=int)}
            for family in sorted(family_horizon_counts)
        },
        sparse_family_horizon_slices=sparse_slices,
        warning_codes=tuple(warning_codes),
        dominant_family=dominant_family,
        dominant_family_share=dominant_family_share,
        dominant_market=dominant_market,
        dominant_market_share=dominant_market_share,
    )
