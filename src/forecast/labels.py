from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from src.storage import DecisionJournalEntry


@dataclass(slots=True, frozen=True)
class ForecastHorizonLabel:
    horizon: int
    source_cycle_id: int
    future_cycle_id: int
    realized_probability: float
    markout_bps: float
    label_source: str = "future_journal"


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _valid_probability(raw: object) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0.0:
        return None
    return value


def _normalized_horizons(horizons: Iterable[int]) -> tuple[int, ...]:
    return tuple(sorted({int(horizon) for horizon in horizons if int(horizon) > 0})) or (1,)


def _entry_sort_key(entry: DecisionJournalEntry) -> tuple[int, float, str]:
    return (
        int(entry.cycle_id),
        _safe_float(entry.decision_ts, float(entry.cycle_id)),
        entry.hypothesis_id,
    )


def _entry_lookup_key(entry: DecisionJournalEntry) -> tuple[str, str]:
    return (str(entry.market_id).strip(), str(entry.token_id).strip())


def _directional_markout_bps(entry: DecisionJournalEntry, future_probability: float) -> float:
    reference_price = _safe_float(entry.reference_price, 0.0)
    if reference_price <= 0.0:
        return 0.0
    side = str(entry.trade_side or "").strip().lower()
    if side == "buy":
        return (future_probability - reference_price) / reference_price * 10_000.0
    if side == "sell":
        return (reference_price - future_probability) / reference_price * 10_000.0
    return 0.0


def build_horizon_label_map(
    entries: Iterable[DecisionJournalEntry],
    *,
    horizons: Iterable[int] = (1,),
) -> dict[tuple[int, str, int], ForecastHorizonLabel]:
    normalized_horizons = _normalized_horizons(horizons)
    grouped_entries: dict[tuple[str, str], list[DecisionJournalEntry]] = {}
    for entry in entries:
        key = _entry_lookup_key(entry)
        if not key[0]:
            continue
        if _valid_probability(entry.reference_price) is None:
            continue
        grouped_entries.setdefault(key, []).append(entry)

    label_map: dict[tuple[int, str, int], ForecastHorizonLabel] = {}
    for grouped in grouped_entries.values():
        ordered = sorted(grouped, key=_entry_sort_key)
        for index, entry in enumerate(ordered):
            for horizon in normalized_horizons:
                future_index = index + horizon
                if future_index >= len(ordered):
                    continue
                future_entry = ordered[future_index]
                if int(future_entry.cycle_id) <= int(entry.cycle_id):
                    continue
                future_probability = _valid_probability(future_entry.reference_price)
                if future_probability is None:
                    continue
                label_map[(entry.cycle_id, entry.hypothesis_id, horizon)] = ForecastHorizonLabel(
                    horizon=horizon,
                    source_cycle_id=entry.cycle_id,
                    future_cycle_id=future_entry.cycle_id,
                    realized_probability=future_probability,
                    markout_bps=_directional_markout_bps(entry, future_probability),
                )
    return label_map
