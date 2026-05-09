from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import statistics
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.validation.profitability_scorecards import (
    ProfitabilityScorecardConfig,
    build_family_profitability_scorecards,
    build_family_profitability_window_stability,
    build_forecast_policy_shadow_pnl_counterfactual,
    profitability_scorecard_artifact_fields,
)
from src.validation.shadow_pnl import ShadowTradeObservation, shadow_trade_observation_from_dict
from src.validation.shadow_execution_replay import build_shadow_execution_replay, summarize_shadow_execution_replay

_SHADOW_OBSERVATIONS_FILE = "shadow_trade_observations.jsonl"
_STRATEGY_TAXONOMY_SCHEMA_VERSION = "strategy_taxonomy_v1"
_STRATEGY_LOW_FILL_QUALIFIED_MAX = 2
_STRATEGY_HIGH_EDGE_BPS = 100.0
_STRATEGY_HIGH_MEAN_PNL = 1.0
_STRATEGY_SYSTEMATIC_MIN_FILL_QUALIFIED = 10
_STRATEGY_SYSTEMATIC_MIN_INDEPENDENT_CYCLES = 5
_STRATEGY_SYSTEMATIC_MIN_MARKET_FAMILIES = 3
_STRATEGY_SYSTEMATIC_MAX_ABS_EDGE_BPS = 50.0
_STRATEGY_CROSS_CATEGORY_MIN_COUNT = 3
_STRATEGY_CROSS_CATEGORY_MAX_DOMINANT_SHARE = 0.60
_ANTI_MIDDLE_MIN_CATEGORY_QUALIFIED_ROWS = 3
_ANTI_MIDDLE_SPREAD_CATEGORY_COUNT = 3
_MARKOUT_FIELD_BY_HORIZON = {
    "5m": "markout_5m_bps",
    "15m": "markout_15m_bps",
    "30m": "markout_30m_bps",
    "1h": "markout_1h_bps",
    "2h": "markout_2h_bps",
    "4h": "markout_4h_bps",
    "24h": "markout_24h_bps",
}


@dataclass(frozen=True, slots=True)
class ShadowPnlRollup:
    selected_cycle_ids: tuple[int, ...]
    shadow_observation_count: int
    trade_candidate_count: int
    blocked_count: int
    blocked_reason_counts: dict[str, int]
    family_rollups: list[dict[str, object]]
    market_rollups: list[dict[str, object]]
    category_rollups: list[dict[str, object]]
    strategy_taxonomy_rows: list[dict[str, object]]
    entry_edge_distribution: dict[str, float | int]
    capacity_summary: dict[str, float]
    thin_evidence_families: list[str]
    markout_summary: dict[str, dict[str, float | int]]
    outcome_summary: dict[str, float | int]
    execution_replay_summary: dict[str, object]
    profitability_fields: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "selected_cycle_ids": list(self.selected_cycle_ids),
            "shadow_observation_count": self.shadow_observation_count,
            "trade_candidate_count": self.trade_candidate_count,
            "blocked_count": self.blocked_count,
            "blocked_reason_counts": dict(self.blocked_reason_counts),
            "family_rollups": list(self.family_rollups),
            "market_rollups": list(self.market_rollups),
            "category_rollups": list(self.category_rollups),
            "strategy_taxonomy_schema_version": _STRATEGY_TAXONOMY_SCHEMA_VERSION,
            "strategy_taxonomy_advisory_only": True,
            "strategy_taxonomy_not_for_runtime_policy": True,
            "strategy_taxonomy_rows": list(self.strategy_taxonomy_rows),
            "entry_edge_distribution": dict(self.entry_edge_distribution),
            "capacity_summary": dict(self.capacity_summary),
            "thin_evidence_families": list(self.thin_evidence_families),
            "markout_summary": {key: dict(value) for key, value in self.markout_summary.items()},
            "outcome_summary": dict(self.outcome_summary),
            "execution_replay_summary": dict(self.execution_replay_summary),
            **dict(self.profitability_fields),
        }


def _jsonl_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_dir():
        return candidate / _SHADOW_OBSERVATIONS_FILE
    return candidate


def _observation_identity(row: ShadowTradeObservation) -> tuple[object, ...]:
    candidate_key = str(row.candidate_key).strip()
    if candidate_key:
        return (row.cycle_id, candidate_key)
    return (row.cycle_id, row.family, row.market_id, row.token_id, row.trade_side)


def _enrichment_score(row: ShadowTradeObservation, source_index: int) -> tuple[int, int, int, int, int]:
    markout_count = sum(1 for value in _status_by_horizon(row).values() if value == "observed")
    resolved = 1 if str(row.resolution_status).strip().lower() == "resolved" else 0
    pnl_fields = sum(
        1
        for value in (row.resolution_price, row.gross_resolution_pnl, row.net_resolution_pnl)
        if _finite_optional(value) is not None
    )
    has_entry_ts = 1 if _finite_optional(row.entry_ts) not in {None, 0.0} else 0
    observed = 1 if row.observation_status == "observed" else 0
    return (markout_count + resolved + pnl_fields, has_entry_ts, observed, resolved, source_index)


def _dedupe_observations(rows: Sequence[ShadowTradeObservation]) -> list[ShadowTradeObservation]:
    selected: dict[tuple[object, ...], tuple[tuple[int, int, int, int, int], ShadowTradeObservation]] = {}
    for index, row in enumerate(rows):
        identity = _observation_identity(row)
        scored = (_enrichment_score(row, index), row)
        if identity not in selected or scored[0] >= selected[identity][0]:
            selected[identity] = scored
    return [row for _score, row in selected.values()]


def _read_shadow_jsonl(path: Path) -> list[ShadowTradeObservation]:
    if not path.exists():
        return []
    rows: list[ShadowTradeObservation] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                rows.append(shadow_trade_observation_from_dict(parsed))
    rows = _dedupe_observations(rows)
    rows.sort(key=lambda row: (row.cycle_id, row.family, row.market_id, row.candidate_key))
    return rows


def load_shadow_trade_observations(path: str | Path, *, latest_n: int | None = None) -> list[ShadowTradeObservation]:
    observations = _read_shadow_jsonl(_jsonl_path(path))
    if latest_n is None:
        return observations
    if latest_n <= 0:
        return []
    selected_cycle_ids = set(sorted({row.cycle_id for row in observations})[-latest_n:])
    return [row for row in observations if row.cycle_id in selected_cycle_ids]


def _round6(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(value, 6)


def _finite_optional(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _mean(values: list[float]) -> float:
    finite = [value for value in values if math.isfinite(value)]
    if not finite:
        return 0.0
    return _round6(sum(finite) / len(finite))


def _median(values: list[float]) -> float:
    finite = [value for value in values if math.isfinite(value)]
    if not finite:
        return 0.0
    return _round6(float(statistics.median(finite)))


def _edge_distribution(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": 0.0, "p25": 0.0, "median": 0.0, "p75": 0.0, "max": 0.0, "mean": 0.0}
    ordered = sorted(value for value in values if math.isfinite(value))
    if not ordered:
        return {"count": 0, "min": 0.0, "p25": 0.0, "median": 0.0, "p75": 0.0, "max": 0.0, "mean": 0.0}
    last_index = len(ordered) - 1
    p25_index = math.floor(last_index * 0.25)
    p75_index = math.ceil(last_index * 0.75)
    return {
        "count": len(ordered),
        "min": _round6(ordered[0]),
        "p25": _round6(ordered[p25_index]),
        "median": _round6(float(statistics.median(ordered))),
        "p75": _round6(ordered[p75_index]),
        "max": _round6(ordered[-1]),
        "mean": _mean(ordered),
    }


def _blocked_reason_counts(rows: Sequence[ShadowTradeObservation]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        if row.observation_status == "observed":
            continue
        for reason in row.blocked_reasons:
            normalized = str(reason).strip()
            if normalized:
                counts[normalized] = counts.get(normalized, 0) + 1
    return {key: counts[key] for key in sorted(counts)}


def _status_by_horizon(row: ShadowTradeObservation) -> dict[str, str]:
    value = row.markout_status_by_horizon
    if isinstance(value, dict):
        return {str(key): str(status) for key, status in value.items() if str(key) and str(status)}
    out: dict[str, str] = {}
    for item in value:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            horizon = str(item[0]).strip()
            status = str(item[1]).strip()
            if horizon and status:
                out[horizon] = status
    return out


def _markout_values(rows: Sequence[ShadowTradeObservation], horizon: str) -> list[float]:
    field_name = _MARKOUT_FIELD_BY_HORIZON[horizon]
    values: list[float] = []
    for row in rows:
        if row.observation_status != "observed":
            continue
        if _status_by_horizon(row).get(horizon) != "observed":
            continue
        value = _finite_optional(getattr(row, field_name))
        if value is not None:
            values.append(value)
    return values


def _markout_summary(rows: Sequence[ShadowTradeObservation]) -> dict[str, dict[str, float | int]]:
    return {
        horizon: {"observed_count": len(values), "mean_bps": _mean(values)}
        for horizon in _MARKOUT_FIELD_BY_HORIZON
        for values in [_markout_values(rows, horizon)]
    }


def _resolved_rows(rows: Sequence[ShadowTradeObservation]) -> list[ShadowTradeObservation]:
    return [
        row
        for row in rows
        if row.observation_status == "observed"
        and str(row.resolution_status).strip().lower() == "resolved"
        and _finite_optional(row.net_resolution_pnl) is not None
    ]


def _observed_rows(rows: Sequence[ShadowTradeObservation]) -> list[ShadowTradeObservation]:
    return [row for row in rows if row.observation_status == "observed"]


def _max_drawdown_proxy(pnls: list[float]) -> float:
    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for pnl in pnls:
        cumulative += pnl
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    return _round6(max_drawdown)


def _outcome_metrics(rows: Sequence[ShadowTradeObservation]) -> dict[str, float | int]:
    observed = _observed_rows(rows)
    resolved = sorted(_resolved_rows(rows), key=lambda row: (row.cycle_id, row.candidate_key))
    pnls = [float(row.net_resolution_pnl) for row in resolved if row.net_resolution_pnl is not None]
    win_count = sum(1 for row in resolved if str(row.resolved_win_loss).strip().lower() == "win")
    resolved_count = len(resolved)
    return {
        "resolved_count": resolved_count,
        "pending_count": max(0, len(observed) - resolved_count),
        "win_rate": _round6(win_count / resolved_count) if resolved_count else 0.0,
        "mean_net_resolution_pnl": _mean(pnls),
        "median_net_resolution_pnl": _median(pnls),
        "max_drawdown_proxy": _max_drawdown_proxy(pnls),
    }


def _extended_metrics(rows: Sequence[ShadowTradeObservation]) -> dict[str, float | int]:
    observed = _observed_rows(rows)
    metrics: dict[str, float | int] = {
        "sample_count": len(observed),
        "mean_entry_edge_bps": _mean([row.net_entry_edge_bps for row in observed]),
    }
    for horizon in _MARKOUT_FIELD_BY_HORIZON:
        values = _markout_values(rows, horizon)
        metrics[f"mean_markout_{horizon}_bps"] = _mean(values)
        metrics[f"markout_{horizon}_observed_count"] = len(values)
    metrics.update(_outcome_metrics(rows))
    return metrics


def _rollups_by_key(rows: Sequence[ShadowTradeObservation], *, key_name: str) -> list[dict[str, object]]:
    grouped: dict[str, list[ShadowTradeObservation]] = {}
    for row in rows:
        key = str(getattr(row, key_name)).strip() or "unknown"
        grouped.setdefault(key, []).append(row)

    label = "family" if key_name == "family" else "market_id"
    rollups: list[dict[str, object]] = []
    for key in sorted(grouped):
        group = grouped[key]
        observed = [row for row in group if row.observation_status == "observed"]
        blocked = [row for row in group if row.observation_status != "observed"]
        row = {
            label: key,
            "observation_count": len(group),
            "trade_candidate_count": len(observed),
            "blocked_count": len(blocked),
            "requested_notional": _round6(sum(row.requested_notional for row in group)),
            "executable_notional": _round6(sum(row.executable_notional for row in group)),
            "mean_net_entry_edge_bps": _mean([row.net_entry_edge_bps for row in observed]),
        }
        row.update(_extended_metrics(group))
        rollups.append(row)
    return rollups


def _normal_lcb(values: Sequence[float], *, confidence_level: float = 0.95) -> float | None:
    finite = [value for value in values if math.isfinite(value)]
    if len(finite) < 2:
        return None
    z_score = 1.96 if confidence_level == 0.95 else 1.96
    mean = sum(finite) / len(finite)
    sample_stdev = statistics.stdev(finite)
    return _round6(mean - z_score * sample_stdev / math.sqrt(len(finite)))


def _category_entropy(counts: Mapping[str, int], total: int) -> float:
    if total <= 0:
        return 0.0
    entropy = 0.0
    for count in counts.values():
        if count <= 0:
            continue
        share = count / total
        entropy -= share * math.log2(share)
    return _round6(entropy)


def _edge_lcb_by_category(rows_by_category: Mapping[str, Sequence[ShadowTradeObservation]]) -> dict[str, float | None]:
    return {
        category: _normal_lcb([row.net_entry_edge_bps for row in rows])
        for category, rows in sorted(rows_by_category.items())
    }


def _segment_stability_blockers(
    *,
    category_count: int,
    qualified_rows_by_category: Mapping[str, int],
    edge_lcbs: Mapping[str, float | None],
    global_mean_edge: float,
) -> tuple[str, ...]:
    blockers: list[str] = []
    if category_count < _ANTI_MIDDLE_SPREAD_CATEGORY_COUNT:
        return ()
    blockers.append("global_sample_spread_across_categories")
    stable_lcbs = [
        lcb
        for category, lcb in edge_lcbs.items()
        if lcb is not None and qualified_rows_by_category.get(category, 0) >= _ANTI_MIDDLE_MIN_CATEGORY_QUALIFIED_ROWS
    ]
    if not stable_lcbs:
        blockers.append("no_category_min_qualified_rows")
    if not any(lcb > 0.0 for lcb in stable_lcbs):
        blockers.append("no_category_positive_edge_lcb")
    if global_mean_edge > 0.0 and (not stable_lcbs or global_mean_edge > max(stable_lcbs)):
        blockers.append("global_mean_exceeds_stable_subsegment_lcb")
    return tuple(blockers)


def _artifact_fill_qualified(row: ShadowTradeObservation) -> bool:
    if row.observation_status != "observed":
        return False
    requested = _finite_optional(row.requested_notional) or 0.0
    executable = _finite_optional(row.executable_notional) or 0.0
    return executable > 0.0 and (requested <= 0.0 or executable + 1e-12 >= requested)


def _artifact_markout_eligible(row: ShadowTradeObservation) -> bool:
    if not _artifact_fill_qualified(row):
        return False
    statuses = _status_by_horizon(row)
    return any(
        statuses.get(horizon) == "observed" and _finite_optional(getattr(row, field_name)) is not None
        for horizon, field_name in _MARKOUT_FIELD_BY_HORIZON.items()
    )


def _independent_day_count(rows: Sequence[ShadowTradeObservation]) -> int:
    days: set[str] = set()
    fallback_cycles: set[int] = set()
    for row in rows:
        entry_ts = _finite_optional(row.entry_ts)
        if entry_ts is None or entry_ts <= 0.0:
            fallback_cycles.add(row.cycle_id)
            continue
        days.add(dt.datetime.fromtimestamp(entry_ts, tz=dt.UTC).date().isoformat())
    return len(days) + len(fallback_cycles)


def _category_rollups(rows: Sequence[ShadowTradeObservation]) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str], list[ShadowTradeObservation]] = {}
    for row in rows:
        category = str(getattr(row, "market_category", "")).strip() or "unknown"
        source = str(getattr(row, "market_category_source", "")).strip() or "missing"
        grouped.setdefault((category, source), []).append(row)

    rollups: list[dict[str, object]] = []
    for category, source in sorted(grouped):
        group = grouped[(category, source)]
        observed = [row for row in group if row.observation_status == "observed"]
        fill_qualified = [row for row in group if _artifact_fill_qualified(row)]
        resolved_pnls = [float(row.net_resolution_pnl) for row in _resolved_rows(group) if row.net_resolution_pnl is not None]
        rollups.append(
            {
                "market_category": category,
                "market_category_source": source,
                "observation_count": len(group),
                "trade_candidate_count": len(observed),
                "market_count": len({row.market_id for row in group if str(row.market_id).strip()}),
                "replay_row_count": len(group),
                "replay_fill_qualified_count": len(fill_qualified),
                "replay_markout_eligible_count": sum(1 for row in group if _artifact_markout_eligible(row)),
                "fill_qualified_count": len(fill_qualified),
                "independent_cycle_count": len({row.cycle_id for row in fill_qualified}),
                "independent_day_count": _independent_day_count(fill_qualified),
                "market_family_count": len({row.market_id for row in fill_qualified if str(row.market_id).strip()}),
                "mean_net_entry_edge_bps": _mean([row.net_entry_edge_bps for row in fill_qualified]),
                "mean_net_resolution_pnl": _round6(sum(resolved_pnls) / len(resolved_pnls)) if resolved_pnls else None,
                "lower_confidence_bound_net_pnl": _normal_lcb(resolved_pnls),
                "blocked_reason_counts": _blocked_reason_counts(group),
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return rollups


def _strategy_taxonomy_rows(rows: Sequence[ShadowTradeObservation]) -> list[dict[str, object]]:
    grouped: dict[str, list[ShadowTradeObservation]] = {}
    for row in rows:
        family = str(row.family).strip() or "unknown"
        grouped.setdefault(family, []).append(row)

    taxonomy_rows: list[dict[str, object]] = []
    for family in sorted(grouped):
        group = grouped[family]
        fill_qualified = [row for row in group if _artifact_fill_qualified(row)]
        resolved_pnls = [float(row.net_resolution_pnl) for row in _resolved_rows(group) if row.net_resolution_pnl is not None]
        category_counts: dict[str, int] = {}
        rows_by_category: dict[str, list[ShadowTradeObservation]] = {}
        for row in fill_qualified:
            category = str(getattr(row, "market_category", "")).strip() or "unknown"
            category_counts[category] = category_counts.get(category, 0) + 1
            rows_by_category.setdefault(category, []).append(row)
        fill_count = len(fill_qualified)
        if category_counts:
            dominant_category, dominant_count = sorted(category_counts.items(), key=lambda item: (-item[1], item[0]))[0]
            dominant_share = _round6(dominant_count / fill_count) if fill_count else 0.0
        else:
            dominant_category = "unknown"
            dominant_share = 0.0
        mean_edge = _mean([row.net_entry_edge_bps for row in fill_qualified])
        mean_pnl = _round6(sum(resolved_pnls) / len(resolved_pnls)) if resolved_pnls else None
        independent_cycle_count = len({row.cycle_id for row in fill_qualified})
        independent_day_count = _independent_day_count(fill_qualified)
        market_family_count = len({row.market_id for row in fill_qualified if str(row.market_id).strip()})
        high_category_concentration = dominant_share >= 0.80
        low_fill_qualified_count = 0 < fill_count <= _STRATEGY_LOW_FILL_QUALIFIED_MAX
        high_per_observation_edge_or_pnl = abs(mean_edge) >= _STRATEGY_HIGH_EDGE_BPS or (
            mean_pnl is not None and abs(mean_pnl) >= _STRATEGY_HIGH_MEAN_PNL
        )
        high_volume_repeatability = (
            fill_count >= _STRATEGY_SYSTEMATIC_MIN_FILL_QUALIFIED
            and independent_cycle_count >= _STRATEGY_SYSTEMATIC_MIN_INDEPENDENT_CYCLES
            and market_family_count >= _STRATEGY_SYSTEMATIC_MIN_MARKET_FAMILIES
            and abs(mean_edge) <= _STRATEGY_SYSTEMATIC_MAX_ABS_EDGE_BPS
        )
        broad_cross_category = (
            len(category_counts) >= _STRATEGY_CROSS_CATEGORY_MIN_COUNT
            and dominant_share <= _STRATEGY_CROSS_CATEGORY_MAX_DOMINANT_SHARE
        )
        category_entropy = _category_entropy(category_counts, fill_count)
        qualified_rows_by_category = {category: category_counts[category] for category in sorted(category_counts)}
        edge_lcbs = _edge_lcb_by_category(rows_by_category)
        segment_stability_blockers = _segment_stability_blockers(
            category_count=len(category_counts),
            qualified_rows_by_category=qualified_rows_by_category,
            edge_lcbs=edge_lcbs,
            global_mean_edge=mean_edge,
        )
        anti_middle_unstable = bool(broad_cross_category and segment_stability_blockers)
        if not fill_qualified:
            label = "uncategorized_insufficient_evidence"
        elif broad_cross_category:
            label = "cross_category_broad"
        elif high_volume_repeatability:
            label = "systematic_volume"
        elif high_category_concentration and low_fill_qualified_count and high_per_observation_edge_or_pnl:
            label = "high_conviction_sparse"
        else:
            label = "uncategorized_insufficient_evidence"
        taxonomy_rows.append(
            {
                "family": family,
                "strategy_taxonomy_label": label,
                "dominant_category": dominant_category,
                "dominant_category_share": dominant_share,
                "category_count": len(category_counts),
                "category_entropy": category_entropy,
                "qualified_rows_by_category": qualified_rows_by_category,
                "edge_lcb_by_category": edge_lcbs,
                "segment_stability_blockers": list(segment_stability_blockers),
                "fill_qualified_count": fill_count,
                "independent_cycle_count": independent_cycle_count,
                "independent_day_count": independent_day_count,
                "market_family_count": market_family_count,
                "mean_net_entry_edge_bps": mean_edge,
                "mean_net_resolution_pnl": mean_pnl,
                "taxonomy_inputs": {
                    "high_category_concentration": high_category_concentration,
                    "low_fill_qualified_count": low_fill_qualified_count,
                    "high_per_observation_edge_or_pnl": high_per_observation_edge_or_pnl,
                    "high_volume_repeatability": high_volume_repeatability,
                    "broad_cross_category": broad_cross_category,
                    "anti_middle_unstable": anti_middle_unstable,
                },
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return taxonomy_rows


def build_shadow_pnl_rollup(
    observations: Sequence[ShadowTradeObservation],
    *,
    min_family_observations: int = 3,
    profitability_config: ProfitabilityScorecardConfig | None = None,
    forecast_policy_memberships: Mapping[str, object] | None = None,
    stability_window_cycle_count: int = 5,
    stability_min_windows: int = 3,
    stability_min_resolved_or_markout_samples_per_window: int = 1,
    stability_min_resolved_pnl_samples_per_window: int = 1,
) -> ShadowPnlRollup:
    rows = sorted(_dedupe_observations(observations), key=lambda row: (row.cycle_id, row.family, row.market_id, row.candidate_key))
    observed = [row for row in rows if row.observation_status == "observed"]
    blocked = [row for row in rows if row.observation_status != "observed"]
    selected_cycle_ids = tuple(sorted({row.cycle_id for row in rows}))
    requested_notional = _round6(sum(row.requested_notional for row in rows))
    executable_notional = _round6(sum(row.executable_notional for row in rows))
    executable_share = _round6(executable_notional / requested_notional) if requested_notional > 0.0 else 0.0
    family_rollups = _rollups_by_key(rows, key_name="family")
    market_rollups = _rollups_by_key(rows, key_name="market_id")
    effective_profitability_config = profitability_config or ProfitabilityScorecardConfig()
    scorecards = build_family_profitability_scorecards(rows, config=effective_profitability_config)
    profitability_fields = profitability_scorecard_artifact_fields(scorecards)
    profitability_fields.update(
        build_forecast_policy_shadow_pnl_counterfactual(
            rows,
            policy_memberships=forecast_policy_memberships,
            min_resolved_or_markout_samples=effective_profitability_config.min_resolved_or_markout_samples,
        )
    )
    profitability_fields.update(
        build_family_profitability_window_stability(
            rows,
            config=effective_profitability_config,
            window_cycle_count=stability_window_cycle_count,
            min_windows=stability_min_windows,
            min_resolved_or_markout_samples_per_window=stability_min_resolved_or_markout_samples_per_window,
            min_resolved_pnl_samples_per_window=stability_min_resolved_pnl_samples_per_window,
        )
    )
    thin_floor = max(1, int(min_family_observations))
    thin_evidence_families = [
        str(row["family"])
        for row in family_rollups
        if int(row["observation_count"]) < thin_floor
    ]
    return ShadowPnlRollup(
        selected_cycle_ids=selected_cycle_ids,
        shadow_observation_count=len(rows),
        trade_candidate_count=len(observed),
        blocked_count=len(blocked),
        blocked_reason_counts=_blocked_reason_counts(rows),
        family_rollups=family_rollups,
        market_rollups=market_rollups,
        category_rollups=_category_rollups(rows),
        strategy_taxonomy_rows=_strategy_taxonomy_rows(rows),
        entry_edge_distribution=_edge_distribution([row.net_entry_edge_bps for row in observed]),
        capacity_summary={
            "requested_notional": requested_notional,
            "executable_notional": executable_notional,
            "executable_notional_share": executable_share,
        },
        thin_evidence_families=thin_evidence_families,
        markout_summary=_markout_summary(rows),
        outcome_summary=_outcome_metrics(rows),
        execution_replay_summary=summarize_shadow_execution_replay(build_shadow_execution_replay(rows)),
        profitability_fields=profitability_fields,
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Roll up shadow trade entry-edge observations from JSONL storage.")
    parser.add_argument("path", type=Path, help="Storage directory or shadow_trade_observations.jsonl path.")
    parser.add_argument("--latest-n", type=int, default=None, dest="latest_n")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    parser.add_argument("--min-family-observations", type=int, default=3)
    parser.add_argument("--profitability-min-shadow-trade-candidates", type=int, default=100)
    parser.add_argument("--profitability-min-evidence-samples", type=int, default=50)
    parser.add_argument("--profitability-intended-live-order-size", type=float, default=1.0)
    parser.add_argument("--profitability-max-drawdown-risk-cap", type=float, default=0.0)
    parser.add_argument("--stability-window-cycle-count", type=int, default=5)
    parser.add_argument("--stability-min-windows", type=int, default=3)
    parser.add_argument("--stability-min-window-evidence-samples", type=int, default=1)
    parser.add_argument("--stability-min-window-resolved-pnl-samples", type=int, default=1)
    parser.add_argument(
        "--profitability-live-readiness-ok",
        action="store_true",
        help="Clear the default live-readiness-not-evaluated advisory blocker for offline scorecards.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    observations = load_shadow_trade_observations(args.path, latest_n=args.latest_n)
    live_readiness_blockers = () if args.profitability_live_readiness_ok else ("live_readiness_not_evaluated",)
    profitability_config = ProfitabilityScorecardConfig(
        min_shadow_trade_candidates=args.profitability_min_shadow_trade_candidates,
        min_resolved_or_markout_samples=args.profitability_min_evidence_samples,
        intended_live_order_size=args.profitability_intended_live_order_size,
        max_drawdown_risk_cap=args.profitability_max_drawdown_risk_cap,
        live_readiness_blockers=live_readiness_blockers,
    )
    rollup = build_shadow_pnl_rollup(
        observations,
        min_family_observations=args.min_family_observations,
        profitability_config=profitability_config,
        stability_window_cycle_count=args.stability_window_cycle_count,
        stability_min_windows=args.stability_min_windows,
        stability_min_resolved_or_markout_samples_per_window=args.stability_min_window_evidence_samples,
        stability_min_resolved_pnl_samples_per_window=args.stability_min_window_resolved_pnl_samples,
    )
    print(json.dumps(rollup.to_dict(), indent=args.indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
