from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable

from src.agents.discovery_agent import Hypothesis
from src.forecast.features import build_forecast_feature_vector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.forecast.labels import build_horizon_label_map
from src.storage import DecisionJournalEntry
from src.validation.feedback import FeedbackSummary


@dataclass(slots=True, frozen=True)
class ForecastTrainingInputCoverageSummary:
    journal_entry_count: int
    price_eligible_entry_count: int
    missing_market_id_count: int = 0
    missing_token_id_count: int = 0
    key_group_count: int = 0
    singleton_key_group_count: int = 0
    multi_entry_key_group_count: int = 0
    potential_future_label_count: int = 0
    max_group_size: int = 0
    horizon_counts: dict[str, int] = field(default_factory=dict)
    warning_codes: tuple[str, ...] = ()


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _normalized_horizons(horizons: Iterable[int]) -> tuple[int, ...]:
    return tuple(sorted({int(horizon) for horizon in horizons if int(horizon) > 0})) or (1,)


def _build_current_price_map(current_scan_rows: list[dict[str, object]]) -> dict[tuple[str, str], float]:
    prices: dict[tuple[str, str], float] = {}
    for row in current_scan_rows:
        market_id = str(row.get("market_id", "")).strip()
        token_id = str(row.get("token_id", "")).strip()
        reference_price = _safe_float(row.get("reference_price", 0.0), 0.0)
        if market_id and reference_price > 0.0:
            prices[(market_id, token_id)] = reference_price
    return prices


def _lookup_current_price(
    entry: DecisionJournalEntry,
    current_prices: dict[tuple[str, str], float],
) -> float | None:
    exact_key = (entry.market_id, entry.token_id)
    return current_prices.get(exact_key)


def summarize_forecast_training_input_coverage(
    entries: Iterable[DecisionJournalEntry],
    *,
    horizons: Iterable[int] = (1,),
) -> ForecastTrainingInputCoverageSummary:
    ordered_entries = list(entries)
    normalized_horizons = _normalized_horizons(horizons)
    missing_market_id_count = 0
    missing_token_id_count = 0
    grouped_entries: dict[tuple[str, str], list[DecisionJournalEntry]] = {}
    for entry in ordered_entries:
        market_id = str(entry.market_id or "").strip()
        token_id = str(entry.token_id or "").strip()
        if not market_id:
            missing_market_id_count += 1
        if not token_id:
            missing_token_id_count += 1
        if not market_id:
            continue
        if not math.isfinite(entry.reference_price) or entry.reference_price <= 0.0:
            continue
        grouped_entries.setdefault((market_id, token_id), []).append(entry)

    group_sizes = [len(grouped) for grouped in grouped_entries.values()]
    horizon_label_map = build_horizon_label_map(ordered_entries, horizons=normalized_horizons)
    horizon_counts = {
        str(horizon): sum(1 for (_cycle_id, _hypothesis_id, label_horizon) in horizon_label_map if label_horizon == horizon)
        for horizon in normalized_horizons
    }
    warning_codes: list[str] = []
    if not ordered_entries:
        warning_codes.append("journal_empty")
    elif not grouped_entries:
        warning_codes.append("no_price_eligible_entries")
    else:
        if not any(size > 1 for size in group_sizes):
            warning_codes.append("no_repeated_market_token_history")
        if not horizon_label_map:
            warning_codes.append("no_future_horizon_labels")

    return ForecastTrainingInputCoverageSummary(
        journal_entry_count=len(ordered_entries),
        price_eligible_entry_count=sum(group_sizes),
        missing_market_id_count=missing_market_id_count,
        missing_token_id_count=missing_token_id_count,
        key_group_count=len(grouped_entries),
        singleton_key_group_count=sum(1 for size in group_sizes if size == 1),
        multi_entry_key_group_count=sum(1 for size in group_sizes if size > 1),
        potential_future_label_count=len(horizon_label_map),
        max_group_size=max(group_sizes, default=0),
        horizon_counts={horizon: count for horizon, count in horizon_counts.items() if count > 0},
        warning_codes=tuple(warning_codes),
    )


def _entry_to_hypothesis(entry: DecisionJournalEntry) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=entry.hypothesis_id,
        title=f"{entry.family or 'unknown'} on {entry.market_id or entry.hypothesis_id}",
        rationale=f"journal decision={entry.decision}",
        confidence=max(0.0, min(1.0, entry.validation_score if math.isfinite(entry.validation_score) else 0.5)),
        metadata={
            "market_id": entry.market_id,
            "family": entry.family,
            "reference_price": str(entry.reference_price),
            "signal_strength": str(entry.adjusted_score if math.isfinite(entry.adjusted_score) else entry.validation_score),
            "liquidity_score": str(entry.liquidity_score),
            "volume": str(entry.volume),
            "monitor_only": str(bool(entry.monitor_only)).lower(),
            "semantic_claim_confidence": str(entry.semantic_claim_confidence),
            "semantic_risk_score": str(entry.semantic_risk_score),
            "semantic_ambiguity_score": str(entry.semantic_ambiguity_score),
            "semantic_risk_flags": entry.semantic_risk_flags,
            "semantic_ambiguity_flags": entry.semantic_ambiguity_flags,
            "structural_opportunity_score": str(entry.structural_opportunity_score),
            "structural_net_edge_bps": str(entry.structural_net_edge_bps),
            "structural_pair_executable_edge_bps": str(entry.structural_pair_executable_edge_bps),
            "structural_pair_fill_ratio": str(entry.structural_pair_fill_ratio),
            "structural_pair_stress_driver_reasons": entry.structural_pair_stress_driver_reasons,
            "structural_pair_comparison_reasons": entry.structural_pair_comparison_reasons,
        },
    )


def build_forecast_training_samples(
    entries: Iterable[DecisionJournalEntry],
    current_scan_rows: list[dict[str, object]] | None = None,
    *,
    feedback_summary: FeedbackSummary | None = None,
    horizons: Iterable[int] = (1,),
    include_current_scan_fallback: bool = True,
) -> tuple[ForecastTrainingSample, ...]:
    ordered_entries = sorted(
        list(entries),
        key=lambda entry: (entry.decision_ts or float(entry.cycle_id), entry.hypothesis_id),
    )
    normalized_horizons = _normalized_horizons(horizons)
    primary_horizon = min(normalized_horizons)
    current_prices = _build_current_price_map(current_scan_rows or [])
    horizon_labels = build_horizon_label_map(ordered_entries, horizons=normalized_horizons)
    samples: list[ForecastTrainingSample] = []
    for entry in ordered_entries:
        if not math.isfinite(entry.reference_price) or entry.reference_price <= 0.0:
            continue
        feature_vector = build_forecast_feature_vector(
            _entry_to_hypothesis(entry),
            feedback_summary=feedback_summary,
        )
        timestamp = int(entry.decision_ts) if entry.decision_ts > 0 else int(entry.cycle_id)
        for horizon in normalized_horizons:
            label = horizon_labels.get((entry.cycle_id, entry.hypothesis_id, horizon))
            if label is not None:
                samples.append(
                    ForecastTrainingSample(
                        timestamp=max(1, timestamp),
                        realized_probability=label.realized_probability,
                        feature_vector=feature_vector,
                        horizon=horizon,
                        label_source=label.label_source,
                    )
                )
                continue
            if include_current_scan_fallback and horizon == primary_horizon:
                current_price = _lookup_current_price(entry, current_prices)
                if current_price is None or current_price <= 0.0:
                    continue
                samples.append(
                    ForecastTrainingSample(
                        timestamp=max(1, timestamp),
                        realized_probability=current_price,
                        feature_vector=feature_vector,
                        horizon=horizon,
                        label_source="current_scan",
                    )
                )
    return tuple(samples)
