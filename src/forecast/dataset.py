from __future__ import annotations

import math
from typing import Iterable

from src.agents.discovery_agent import Hypothesis
from src.forecast.features import build_forecast_feature_vector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.storage import DecisionJournalEntry
from src.validation.feedback import FeedbackSummary


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _build_current_price_map(current_scan_rows: list[dict[str, object]]) -> dict[tuple[str, str], float]:
    prices: dict[tuple[str, str], float] = {}
    for row in current_scan_rows:
        market_id = str(row.get("market_id", "")).strip()
        token_id = str(row.get("token_id", "")).strip()
        reference_price = _safe_float(row.get("reference_price", 0.0), 0.0)
        if market_id and reference_price > 0.0:
            prices[(market_id, token_id)] = reference_price
    return prices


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
    current_scan_rows: list[dict[str, object]],
    *,
    feedback_summary: FeedbackSummary | None = None,
) -> tuple[ForecastTrainingSample, ...]:
    current_prices = _build_current_price_map(current_scan_rows)
    samples: list[ForecastTrainingSample] = []
    ordered_entries = sorted(entries, key=lambda entry: (entry.decision_ts or float(entry.cycle_id), entry.hypothesis_id))
    for entry in ordered_entries:
        if not math.isfinite(entry.reference_price) or entry.reference_price <= 0.0:
            continue
        current_price = current_prices.get((entry.market_id, entry.token_id))
        if current_price is None and entry.market_id:
            fallback_key = next((key for key in current_prices if key[0] == entry.market_id), None)
            current_price = current_prices.get(fallback_key) if fallback_key is not None else None
        if current_price is None or current_price <= 0.0:
            continue
        timestamp = int(entry.decision_ts) if entry.decision_ts > 0 else int(entry.cycle_id)
        samples.append(
            ForecastTrainingSample(
                timestamp=max(1, timestamp),
                realized_probability=current_price,
                feature_vector=build_forecast_feature_vector(
                    _entry_to_hypothesis(entry),
                    feedback_summary=feedback_summary,
                ),
            )
        )
    return tuple(samples)
