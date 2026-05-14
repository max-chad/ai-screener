from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.validation.shadow_execution_replay import (
    ShadowExecutionReplayArtifact,
    load_shadow_execution_replay_artifacts as _load_shadow_execution_replay_artifacts,
    summarize_shadow_execution_replay_artifacts,
)

SCHEMA = "shadow_execution_replay_rollup_v1"
VERSION = 1
_EXECUTION_QUALITY_LABEL_PRIORITY = {
    "stable_positive": 0,
    "unstable_positive": 1,
    "negative_or_decaying": 2,
    "insufficient_window_evidence": 3,
}
_PAPER_EVIDENCE_THRESHOLDS = {
    "min_cycle_count": 4,
    "min_holdout_row_count": 2,
    "min_mean_fill_ratio": 0.90,
    "min_markout_eligible_rate": 0.80,
    "min_capacity_p10": 1e-9,
    "max_spread_slippage_bps": 50.0,
}
_PAPER_EVIDENCE_LABEL_PRIORITY = {
    "paper_candidate_watch": 0,
    "blocked_or_insufficient": 1,
}
_KNOWN_BROAD_SINK_FAMILIES = {
    "orderbook_imbalance_reversion",
    "spread_dislocation_mean_reversion",
    "liquidity_vacuum_dislocation",
}
_SEGMENT_SCORECARD_THRESHOLDS = {
    "min_cycle_count": 4,
    "min_holdout_row_count": 2,
    "min_resolved_outcome_samples": 2,
    "min_lower_confidence_bound_net_resolution_pnl": 0.0,
    "max_resolution_drawdown_pnl": 2.0,
    "min_capacity_p10": 1e-9,
}


def _round6(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(value, 6)


def _safe_float(value: object, *, default: float = 0.0) -> float:
    if isinstance(value, bool) or value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _safe_int(value: object, *, default: int | None = None) -> int | None:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return default
    if isinstance(value, str):
        text = value.strip()
        if text and text.lstrip("-").isdigit():
            return int(text)
    return default


def _mean(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return _round6(sum(values) / len(values))


def _median_optional(values: Sequence[float]) -> float | None:
    finite = sorted(float(value) for value in values if math.isfinite(value))
    if not finite:
        return None
    midpoint = len(finite) // 2
    if len(finite) % 2:
        return _round6(finite[midpoint])
    return _round6((finite[midpoint - 1] + finite[midpoint]) / 2.0)


def _max_drawdown_optional(values: Sequence[float]) -> float | None:
    finite = [float(value) for value in values if math.isfinite(value)]
    if not finite:
        return None
    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for value in finite:
        cumulative += value
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    return _round6(max_drawdown)


def _rate(count: int, total: int) -> float | None:
    if total <= 0:
        return None
    return _round6(count / total)


def _resolution_profitability_label(sample_count: int, total_pnl: float | None) -> str:
    if sample_count <= 0 or total_pnl is None:
        return "insufficient_resolved_evidence"
    if total_pnl > 0.0:
        return "positive_resolution_watch"
    if total_pnl < 0.0:
        return "negative_resolution_edge"
    return "flat_resolution_watch"


def _text_or_unknown(value: object) -> str:
    text = str(value or "").strip()
    return text or "unknown"


def _row_category(row: Mapping[str, object]) -> str:
    return _text_or_unknown(row.get("category") or row.get("market_category"))


def _row_source(row: Mapping[str, object]) -> str:
    return _text_or_unknown(row.get("source") or row.get("source_event_type"))


def _row_survival_label(row: Mapping[str, object]) -> str:
    if str(row.get("source_observation_status", "")).strip().lower() != "observed":
        return "blocked_missing_evidence"
    net_resolution_pnl = _strict_optional_float(row.get("net_resolution_pnl"))
    if str(row.get("resolution_status", "")).strip().lower() == "resolved" and net_resolution_pnl is not None:
        return "closeout_positive" if net_resolution_pnl > 0.0 else "blocked_negative_after_cost"
    eligible_markouts = _eligible_net_markout_mapping(row)
    if eligible_markouts:
        return "markout_positive" if max(eligible_markouts.values()) > 0.0 else "blocked_negative_after_cost"
    if bool(row.get("fill_qualified")) or _safe_float(row.get("fill_ratio")) > 0.0:
        return "book_walk_fill_qualified"
    if _safe_float(row.get("executable_notional")) > 0.0:
        return "quote_checked"
    return "raw_only"


def _survival_blocker_for_label(label: str) -> str:
    if label == "blocked_missing_evidence":
        return "missing_observed_quote_or_replay_evidence"
    if label == "blocked_negative_after_cost":
        return "negative_after_cost_evidence"
    if label == "raw_only":
        return "no_quote_or_book_walk_evidence"
    if label == "quote_checked":
        return "missing_book_walk_fill_evidence"
    return ""


def _survival_blocker_counts(rows: Sequence[Mapping[str, object]]) -> Counter[str]:
    counter: Counter[str] = Counter()
    for row in rows:
        blocker = _survival_blocker_for_label(_row_survival_label(row))
        if blocker:
            counter[blocker] += 1
    return counter


def _survival_funnel_dashboard(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    counts: Counter[str] = Counter({"raw_candidate_rows": len(rows)})
    stage_skip_blockers: Counter[str] = Counter()

    for row in rows:
        observed = str(row.get("source_observation_status", "")).strip().lower() == "observed"
        if not observed:
            continue
        counts["observed_quote_or_replay_evidence"] += 1

        quote_checked = _safe_float(row.get("executable_notional")) > 0.0
        if not quote_checked:
            continue
        counts["quote_checked"] += 1

        fill_qualified = bool(row.get("fill_qualified")) or _safe_float(row.get("fill_ratio")) > 0.0
        if not fill_qualified:
            continue
        counts["book_walk_fill_qualified"] += 1

        eligible_markouts = _eligible_net_markout_mapping(row)
        markout_observed = bool(eligible_markouts)
        if markout_observed:
            counts["markout_observed"] += 1
            if max(eligible_markouts.values()) > 0.0:
                counts["positive_markout_after_cost"] += 1

        resolved_pnl = _strict_optional_float(row.get("net_resolution_pnl"))
        closeout_resolved = (
            str(row.get("resolution_status", "")).strip().lower() == "resolved"
            and resolved_pnl is not None
        )
        if not closeout_resolved:
            continue
        if not markout_observed:
            stage_skip_blockers["closeout_without_markout_evidence"] += 1
            if resolved_pnl > 0.0:
                stage_skip_blockers["positive_closeout_without_markout_evidence"] += 1
            continue

        counts["closeout_resolved_after_markout"] += 1
        if resolved_pnl > 0.0:
            counts["positive_closeout_after_markout"] += 1

    ordered_counts = {
        "raw_candidate_rows": counts["raw_candidate_rows"],
        "observed_quote_or_replay_evidence": counts["observed_quote_or_replay_evidence"],
        "quote_checked": counts["quote_checked"],
        "book_walk_fill_qualified": counts["book_walk_fill_qualified"],
        "markout_observed": counts["markout_observed"],
        "positive_markout_after_cost": counts["positive_markout_after_cost"],
        "closeout_resolved_after_markout": counts["closeout_resolved_after_markout"],
        "positive_closeout_after_markout": counts["positive_closeout_after_markout"],
    }
    rates = {
        "observed_quote_or_replay_evidence_rate": _rate(
            ordered_counts["observed_quote_or_replay_evidence"],
            ordered_counts["raw_candidate_rows"],
        ),
        "quote_checked_rate": _rate(
            ordered_counts["quote_checked"],
            ordered_counts["observed_quote_or_replay_evidence"],
        ),
        "book_walk_fill_qualified_rate": _rate(
            ordered_counts["book_walk_fill_qualified"],
            ordered_counts["quote_checked"],
        ),
        "markout_observed_rate": _rate(
            ordered_counts["markout_observed"],
            ordered_counts["book_walk_fill_qualified"],
        ),
        "positive_markout_after_cost_rate": _rate(
            ordered_counts["positive_markout_after_cost"],
            ordered_counts["markout_observed"],
        ),
        "closeout_resolved_after_markout_rate": _rate(
            ordered_counts["closeout_resolved_after_markout"],
            ordered_counts["markout_observed"],
        ),
        "positive_closeout_after_markout_rate": _rate(
            ordered_counts["positive_closeout_after_markout"],
            ordered_counts["closeout_resolved_after_markout"],
        ),
    }
    return {
        "counts": ordered_counts,
        "rates": {key: value for key, value in rates.items() if value is not None},
        "stage_skip_blocker_counts": dict(sorted(stage_skip_blockers.items())),
    }


def _survival_label_rollups(
    rows: Sequence[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    grouped: dict[tuple[str, str, str], Counter[str]] = {}
    blocker_grouped: dict[tuple[str, str, str], Counter[str]] = {}
    for row in rows:
        key = (_text_or_unknown(row.get("family")), _row_category(row), _row_source(row))
        label = _row_survival_label(row)
        grouped.setdefault(key, Counter())[label] += 1
        blocker = _survival_blocker_for_label(label)
        if blocker:
            blocker_grouped.setdefault(key, Counter())[blocker] += 1
    rollups: list[dict[str, object]] = []
    for (family, category, source), counter in sorted(grouped.items()):
        key = (family, category, source)
        rollups.append(
            {
                "family": family,
                "category": category,
                "source": source,
                "row_count": sum(counter.values()),
                "label_counts": dict(sorted(counter.items())),
                "blocker_counts": dict(sorted(blocker_grouped.get(key, Counter()).items())),
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(rollups)


_REQUIRED_OPPORTUNITY_LIFECYCLE_STATUSES = (
    "entry_not_executable",
    "entry_executable_but_ev_evaporated",
    "survived_to_markout",
    "closeout_available",
    "closeout_unavailable",
    "resolved_positive_after_cost",
    "resolved_nonpositive_after_cost",
)


def _row_closeout_net_pnl(row: Mapping[str, object]) -> float | None:
    for key in ("net_closeout_pnl", "estimated_closeout_pnl_after_fees", "closeout_net_pnl_after_fees"):
        value = _strict_optional_float(row.get(key))
        if value is not None:
            return value
    return None


def _row_closeout_available(row: Mapping[str, object]) -> bool:
    if _row_closeout_net_pnl(row) is not None:
        return True
    status = str(row.get("closeout_status", "")).strip().lower()
    if status in {"available", "closeout_available"}:
        return True
    if row.get("closeout_quote_available") is True:
        return True
    return False


def _row_closeout_unavailable(row: Mapping[str, object]) -> bool:
    status = str(row.get("closeout_status", "")).strip().lower()
    if status in {"unavailable", "closeout_unavailable"}:
        return True
    if row.get("closeout_quote_available") is False:
        return True
    return False


def _row_opportunity_lifecycle_status(row: Mapping[str, object]) -> str:
    observed = str(row.get("source_observation_status", "")).strip().lower() == "observed"
    if not observed or _safe_float(row.get("executable_notional")) <= 0.0 or not (bool(row.get("fill_qualified")) or _safe_float(row.get("fill_ratio")) > 0.0):
        return "entry_not_executable"

    net_resolution_pnl = _strict_optional_float(row.get("net_resolution_pnl"))
    if str(row.get("resolution_status", "")).strip().lower() == "resolved" and net_resolution_pnl is not None:
        return "resolved_positive_after_cost" if net_resolution_pnl > 0.0 else "resolved_nonpositive_after_cost"

    closeout_pnl = _row_closeout_net_pnl(row)
    if _row_closeout_available(row):
        if closeout_pnl is not None and closeout_pnl > 0.0:
            return "closeout_available"
        return "entry_executable_but_ev_evaporated" if closeout_pnl is not None else "closeout_unavailable"

    eligible_markouts = _eligible_net_markout_mapping(row)
    if eligible_markouts and max(eligible_markouts.values()) > 0.0:
        return "closeout_unavailable" if _row_closeout_unavailable(row) else "survived_to_markout"
    return "entry_executable_but_ev_evaporated"


def _opportunity_lifecycle_status_counts(rows: Sequence[Mapping[str, object]]) -> dict[str, int]:
    counts = Counter(_row_opportunity_lifecycle_status(row) for row in rows)
    return {status: counts.get(status, 0) for status in _REQUIRED_OPPORTUNITY_LIFECYCLE_STATUSES if counts.get(status, 0) > 0}


def _opportunity_lifecycle_blocker_counts(rows: Sequence[Mapping[str, object]]) -> dict[str, int]:
    blocker_by_status = {
        "entry_not_executable": "entry_not_executable",
        "entry_executable_but_ev_evaporated": "entry_executable_but_ev_evaporated",
        "closeout_unavailable": "closeout_unavailable",
        "resolved_nonpositive_after_cost": "resolved_nonpositive_after_cost",
    }
    counts: Counter[str] = Counter()
    for row in rows:
        blocker = blocker_by_status.get(_row_opportunity_lifecycle_status(row))
        if blocker:
            counts[blocker] += 1
    return dict(sorted(counts.items()))


def _opportunity_lifecycle_rollups(rows: Sequence[Mapping[str, object]]) -> tuple[dict[str, object], ...]:
    grouped: dict[tuple[str, str, str], Counter[str]] = {}
    for row in rows:
        key = (_text_or_unknown(row.get("family")), _row_category(row), _row_source(row))
        grouped.setdefault(key, Counter())[_row_opportunity_lifecycle_status(row)] += 1
    out: list[dict[str, object]] = []
    for (family, category, source), counter in sorted(grouped.items()):
        monetizable_count = counter.get("resolved_positive_after_cost", 0) + counter.get("closeout_available", 0)
        out.append({
            "family": family,
            "category": category,
            "source": source,
            "row_count": sum(counter.values()),
            "status_counts": dict(sorted(counter.items())),
            "monetizable_after_closeout_or_resolution_count": monetizable_count,
            "monetizable_requires_positive_closeout_or_resolution_pnl": True,
            "advisory_only": True,
            "not_for_runtime_policy": True,
        })
    return tuple(out)


def _normal_lower_confidence_bound_optional(values: Sequence[float]) -> float | None:
    finite = [float(value) for value in values if math.isfinite(value)]
    if len(finite) < 2:
        return None
    mean = sum(finite) / len(finite)
    variance = sum((value - mean) ** 2 for value in finite) / (len(finite) - 1)
    standard_error = math.sqrt(variance) / math.sqrt(len(finite))
    return _round6(mean - 1.645 * standard_error)


def _segment_scorecard_label(
    *,
    cycle_count: int,
    holdout_row_count: int,
    paper_evidence_label: str,
    resolved_outcome_sample_count: int,
    lower_confidence_bound_net_resolution_pnl: float | None,
    max_resolution_drawdown_pnl: float | None,
    capacity_p10: float,
) -> tuple[str, tuple[str, ...]]:
    blockers: list[str] = []
    if cycle_count < int(_SEGMENT_SCORECARD_THRESHOLDS["min_cycle_count"]):
        blockers.append("min_cycle_count")
    if holdout_row_count < int(_SEGMENT_SCORECARD_THRESHOLDS["min_holdout_row_count"]):
        blockers.append("min_holdout_row_count")
    if paper_evidence_label != "paper_candidate_watch":
        blockers.append("paper_evidence_not_candidate_watch")
    if resolved_outcome_sample_count < int(_SEGMENT_SCORECARD_THRESHOLDS["min_resolved_outcome_samples"]):
        blockers.append("min_resolved_outcome_samples")
    lcb_floor = float(_SEGMENT_SCORECARD_THRESHOLDS["min_lower_confidence_bound_net_resolution_pnl"])
    if lower_confidence_bound_net_resolution_pnl is None:
        blockers.append("missing_lower_confidence_bound")
    elif lower_confidence_bound_net_resolution_pnl + 1e-12 < lcb_floor:
        blockers.append("lower_confidence_bound_below_zero")
    drawdown_cap = float(_SEGMENT_SCORECARD_THRESHOLDS["max_resolution_drawdown_pnl"])
    if max_resolution_drawdown_pnl is None:
        blockers.append("missing_resolution_drawdown")
    elif max_resolution_drawdown_pnl > drawdown_cap + 1e-12:
        blockers.append("resolution_drawdown_above_cap")
    if capacity_p10 + 1e-12 < float(_SEGMENT_SCORECARD_THRESHOLDS["min_capacity_p10"]):
        blockers.append("capacity_p10_below_floor")
    label = "candidate_phase3_governance" if not blockers else "blocked_or_insufficient_segment_evidence"
    return label, tuple(blockers)


def _family_suppression_label(
    *,
    family: str,
    resolution_profitability_label: str,
    segment_scorecard_label: str,
) -> tuple[str, tuple[str, ...]]:
    if family in _KNOWN_BROAD_SINK_FAMILIES:
        return (
            "suppressed_by_default_pending_clean_replay",
            ("known_broad_sink_family_requires_explicit_rehabilitation",),
        )
    if resolution_profitability_label == "negative_resolution_edge":
        return "suppress_negative_edge", ("negative_resolution_profitability",)
    if segment_scorecard_label == "candidate_phase3_governance":
        return "not_suppressed_candidate_watch", ()
    return "monitor_only_pending_clean_replay", ("insufficient_clean_replay_evidence",)


def _phase2_closeout_label(
    *,
    candidate_family_count: int,
    suppressed_family_count: int,
    skipped_row_count: int,
    row_counter_mismatch: bool,
) -> tuple[str, tuple[str, ...]]:
    blockers: list[str] = []
    if candidate_family_count <= 0:
        blockers.append("no_candidate_phase3_governance_family")
    if suppressed_family_count > 0:
        blockers.append("suppressed_families_present")
    if skipped_row_count > 0:
        blockers.append("artifact_skipped_rows_present")
    if row_counter_mismatch:
        blockers.append("artifact_row_counter_mismatch")
    label = "phase2_candidate_ready_for_phase3_governance" if not blockers else "phase2_closeout_blocked"
    return label, tuple(blockers)


def _numeric_mapping(value: object) -> dict[str, float]:
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, float] = {}
    for key, raw in value.items():
        horizon = str(key).strip()
        number = _safe_float(raw, default=math.nan)
        if horizon and math.isfinite(number):
            out[horizon] = number
    return out


def _markout_status_mapping(value: object) -> dict[str, str]:
    if not isinstance(value, Mapping):
        return {}
    return {
        str(key).strip(): str(status).strip().lower()
        for key, status in value.items()
        if str(key).strip() and str(status).strip()
    }


def _eligible_net_markout_mapping(row: Mapping[str, object]) -> dict[str, float]:
    if str(row.get("source_observation_status", "")).strip().lower() != "observed":
        return {}
    statuses = _markout_status_mapping(row.get("markout_status_by_horizon"))
    raw_values = _numeric_mapping(row.get("net_markout_after_entry_cost_bps_by_horizon"))
    return {horizon: value for horizon, value in raw_values.items() if statuses.get(horizon) == "observed"}


def _mean_net_markout_mapping(rows: Sequence[Mapping[str, object]]) -> tuple[dict[str, int], dict[str, float]]:
    values_by_horizon: dict[str, list[float]] = {}
    for row in rows:
        for horizon, value in _eligible_net_markout_mapping(row).items():
            values_by_horizon.setdefault(horizon, []).append(value)
    counts = {horizon: len(values) for horizon, values in sorted(values_by_horizon.items())}
    means = {horizon: _mean(values) for horizon, values in sorted(values_by_horizon.items())}
    return counts, means


def _best_horizon_value(values: Mapping[str, float]) -> tuple[str, float | None]:
    if not values:
        return "", None
    horizon, value = sorted(values.items(), key=lambda item: (-item[1], item[0]))[0]
    return horizon, value


def _strict_optional_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _resolved_outcome_rows(rows: Sequence[Mapping[str, object]]) -> tuple[Mapping[str, object], ...]:
    resolved: list[Mapping[str, object]] = []
    for row in rows:
        if str(row.get("source_observation_status", "")).strip().lower() != "observed":
            continue
        if str(row.get("resolution_status", "")).strip().lower() != "resolved":
            continue
        if _strict_optional_float(row.get("net_resolution_pnl")) is None:
            continue
        resolved.append(row)
    return tuple(resolved)


def _resolved_outcome_summary(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    resolved = _resolved_outcome_rows(rows)
    pnls = [value for row in resolved for value in [_strict_optional_float(row.get("net_resolution_pnl"))] if value is not None]
    win_loss = [str(row.get("resolved_win_loss", "")).strip().lower() for row in resolved]
    outcome_sources = sorted({str(row.get("outcome_source", "")).strip() for row in resolved if str(row.get("outcome_source", "")).strip()})
    sample_count = len(resolved)
    win_count = sum(1 for value in win_loss if value == "win")
    loss_count = sum(1 for value in win_loss if value == "loss")
    total_pnl = _round6(sum(pnls)) if pnls else None
    return {
        "resolved_outcome_sample_count": sample_count,
        "resolved_outcome_win_count": win_count,
        "resolved_outcome_loss_count": loss_count,
        "total_net_resolution_pnl": total_pnl,
        "mean_net_resolution_pnl": _mean(pnls) if pnls else None,
        "median_net_resolution_pnl": _median_optional(pnls),
        "resolved_outcome_win_rate": _rate(win_count, sample_count),
        "resolved_outcome_loss_rate": _rate(loss_count, sample_count),
        "max_resolution_drawdown_pnl": _max_drawdown_optional(pnls),
        "lower_confidence_bound_net_resolution_pnl": _normal_lower_confidence_bound_optional(pnls),
        "resolution_profitability_label": _resolution_profitability_label(sample_count, total_pnl),
        "outcome_sources": outcome_sources,
    }


def _percentile_ceil(values: Sequence[float], percent: float) -> float:
    if not values:
        return 0.0
    if not 0 <= percent <= 100:
        return 0.0
    sorted_values = sorted(float(value) for value in values if math.isfinite(value))
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return _round6(sorted_values[0])
    index = math.ceil((len(sorted_values) - 1) * (percent / 100))
    return _round6(sorted_values[min(index, len(sorted_values) - 1)])


def _row_cycle_id(row: Mapping[str, object]) -> int:
    return _safe_int(row.get("cycle_id"), default=-1) or 0


def _family_cycle_rows(rows: Sequence[Mapping[str, object]], cycle_ids: Iterable[int]) -> tuple[Mapping[str, object], ...]:
    cycles = set(cycle_ids)
    return tuple(row for row in rows if _row_cycle_id(row) in cycles)


def _execution_quality_label(train_mean: float, holdout_mean: float, train_rows: int, holdout_rows: int) -> str:
    if train_rows <= 0 or holdout_rows <= 0:
        return "insufficient_window_evidence"
    if holdout_mean <= 0.0:
        return "negative_or_decaying"
    if train_mean <= 0.0:
        return "negative_or_decaying"
    if holdout_mean >= train_mean:
        return "stable_positive"
    return "unstable_positive"


def _split_cycle_ids(cycle_ids: Sequence[int]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    if not cycle_ids:
        return (), ()
    if len(cycle_ids) <= 1:
        return (), ()
    sorted_cycle_ids = tuple(sorted(cycle_ids))
    holdout_count = max(1, len(sorted_cycle_ids) // 2)
    split = len(sorted_cycle_ids) - holdout_count
    return sorted_cycle_ids[:split], sorted_cycle_ids[split:]


def _paper_evidence_gate(
    *,
    cycle_count: int,
    holdout_row_count: int,
    execution_quality_label: str,
    mean_fill_ratio: float,
    markout_eligible_rate: float,
    capacity_p10: float,
    mean_spread_slippage_bps: float,
    skipped_row_count: int,
) -> tuple[str, tuple[str, ...]]:
    blockers: list[str] = []
    if cycle_count < int(_PAPER_EVIDENCE_THRESHOLDS["min_cycle_count"]):
        blockers.append("min_cycle_count")
    if holdout_row_count < int(_PAPER_EVIDENCE_THRESHOLDS["min_holdout_row_count"]):
        blockers.append("min_holdout_row_count")
    if execution_quality_label != "stable_positive":
        blockers.append("execution_quality_not_stable_positive")
    if mean_fill_ratio + 1e-12 < float(_PAPER_EVIDENCE_THRESHOLDS["min_mean_fill_ratio"]):
        blockers.append("mean_fill_ratio_below_floor")
    if markout_eligible_rate + 1e-12 < float(_PAPER_EVIDENCE_THRESHOLDS["min_markout_eligible_rate"]):
        blockers.append("markout_eligible_rate_below_floor")
    if capacity_p10 + 1e-12 < float(_PAPER_EVIDENCE_THRESHOLDS["min_capacity_p10"]):
        blockers.append("capacity_p10_below_floor")
    if mean_spread_slippage_bps > float(_PAPER_EVIDENCE_THRESHOLDS["max_spread_slippage_bps"]) + 1e-12:
        blockers.append("spread_slippage_above_ceiling")
    if skipped_row_count > 0:
        blockers.append("artifact_skipped_rows_present")
    label = "paper_candidate_watch" if not blockers else "blocked_or_insufficient"
    return label, tuple(blockers)


@dataclass(frozen=True, slots=True)
class ShadowExecutionReplayFamilyRollup:
    family: str
    cycle_ids: tuple[int, ...]
    row_count: int
    requested_notional: float
    executable_notional: float
    unfilled_notional: float
    fee_notional: float
    mean_fill_ratio: float
    mean_fee_bps: float
    mean_spread_slippage_bps: float
    markout_eligible_rate: float
    capacity_p10: float
    train_cycle_ids: tuple[int, ...]
    holdout_cycle_ids: tuple[int, ...]
    train_row_count: int
    holdout_row_count: int
    train_mean_fill_ratio: float
    holdout_mean_fill_ratio: float
    execution_quality_label: str
    execution_quality_delta: float
    paper_evidence_label: str
    paper_evidence_blockers: tuple[str, ...]
    observed_markout_count_by_horizon: Mapping[str, int]
    mean_net_markout_after_entry_cost_bps_by_horizon: Mapping[str, float]
    best_net_markout_horizon: str
    best_net_markout_after_entry_cost_bps: float | None
    resolved_outcome_sample_count: int
    resolved_outcome_win_count: int
    resolved_outcome_loss_count: int
    total_net_resolution_pnl: float | None
    mean_net_resolution_pnl: float | None
    median_net_resolution_pnl: float | None
    resolved_outcome_win_rate: float | None
    resolved_outcome_loss_rate: float | None
    max_resolution_drawdown_pnl: float | None
    lower_confidence_bound_net_resolution_pnl: float | None
    resolution_profitability_label: str
    segment_scorecard_label: str
    segment_scorecard_blockers: tuple[str, ...]
    family_suppression_label: str
    family_suppression_reasons: tuple[str, ...]
    outcome_sources: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "family": self.family,
            "cycle_count": len(self.cycle_ids),
            "cycle_ids": list(self.cycle_ids),
            "row_count": self.row_count,
            "requested_notional": self.requested_notional,
            "executable_notional": self.executable_notional,
            "unfilled_notional": self.unfilled_notional,
            "fee_notional": self.fee_notional,
            "mean_fill_ratio": self.mean_fill_ratio,
            "markout_eligible_rate": self.markout_eligible_rate,
            "mean_fee_bps": self.mean_fee_bps,
            "mean_spread_slippage_bps": self.mean_spread_slippage_bps,
            "capacity_p10": self.capacity_p10,
            "train_cycle_ids": list(self.train_cycle_ids),
            "holdout_cycle_ids": list(self.holdout_cycle_ids),
            "train_row_count": self.train_row_count,
            "holdout_row_count": self.holdout_row_count,
            "train_mean_fill_ratio": self.train_mean_fill_ratio,
            "holdout_mean_fill_ratio": self.holdout_mean_fill_ratio,
            "execution_quality_delta": self.execution_quality_delta,
            "execution_quality_label": self.execution_quality_label,
            "paper_evidence_label": self.paper_evidence_label,
            "paper_evidence_blockers": list(self.paper_evidence_blockers),
            "observed_markout_count_by_horizon": dict(self.observed_markout_count_by_horizon),
            "mean_net_markout_after_entry_cost_bps_by_horizon": dict(
                self.mean_net_markout_after_entry_cost_bps_by_horizon
            ),
            "best_net_markout_horizon": self.best_net_markout_horizon,
            "best_net_markout_after_entry_cost_bps": self.best_net_markout_after_entry_cost_bps,
            "resolved_outcome_sample_count": self.resolved_outcome_sample_count,
            "resolved_outcome_win_count": self.resolved_outcome_win_count,
            "resolved_outcome_loss_count": self.resolved_outcome_loss_count,
            "total_net_resolution_pnl": self.total_net_resolution_pnl,
            "mean_net_resolution_pnl": self.mean_net_resolution_pnl,
            "median_net_resolution_pnl": self.median_net_resolution_pnl,
            "resolved_outcome_win_rate": self.resolved_outcome_win_rate,
            "resolved_outcome_loss_rate": self.resolved_outcome_loss_rate,
            "max_resolution_drawdown_pnl": self.max_resolution_drawdown_pnl,
            "lower_confidence_bound_net_resolution_pnl": self.lower_confidence_bound_net_resolution_pnl,
            "resolution_profitability_label": self.resolution_profitability_label,
            "segment_scorecard_label": self.segment_scorecard_label,
            "segment_scorecard_blockers": list(self.segment_scorecard_blockers),
            "segment_scorecard_thresholds": dict(_SEGMENT_SCORECARD_THRESHOLDS),
            "segment_scorecard_advisory_only": True,
            "segment_scorecard_not_for_runtime_policy": True,
            "family_suppression_label": self.family_suppression_label,
            "family_suppression_reasons": list(self.family_suppression_reasons),
            "family_suppression_advisory_only": True,
            "family_suppression_not_for_runtime_policy": True,
            "phase2_closeout_advisory_only": True,
            "phase2_closeout_not_for_runtime_policy": True,
            "resolution_profitability_advisory_only": True,
            "resolution_profitability_not_for_runtime_policy": True,
            "outcome_sources": list(self.outcome_sources),
            "resolved_outcome_advisory_only": True,
            "resolved_outcome_not_for_runtime_policy": True,
            "cost_adjusted_markout_advisory_only": True,
            "cost_adjusted_markout_not_for_runtime_policy": True,
            "paper_evidence_thresholds": dict(_PAPER_EVIDENCE_THRESHOLDS),
            "paper_evidence_advisory_only": True,
            "paper_evidence_not_for_runtime_policy": True,
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }


@dataclass(frozen=True, slots=True)
class ShadowExecutionReplayRollup:
    cycle_ids: tuple[int, ...]
    summary_artifact_count: int
    summary_artifact_declared_row_count: int
    summary_artifact_loaded_row_count: int
    summary_artifact_skipped_row_count: int
    row_counter_mismatch: bool
    family_rollups: tuple[dict[str, object], ...]
    label_counts: Mapping[str, int]
    insufficient_family_count: int
    evidence_complete: bool
    paper_evidence_gate_counts: Mapping[str, int]
    paper_candidate_watch_family_count: int
    cost_adjusted_markout_family_count: int
    resolved_outcome_family_count: int
    resolution_profitability_label_counts: Mapping[str, int]
    segment_scorecard_label_counts: Mapping[str, int]
    family_suppression_label_counts: Mapping[str, int]
    survival_label_counts: Mapping[str, int]
    survival_blocker_counts: Mapping[str, int]
    survival_funnel_counts: Mapping[str, int]
    survival_funnel_rates: Mapping[str, float]
    survival_stage_skip_blocker_counts: Mapping[str, int]
    survival_label_rollups: tuple[dict[str, object], ...]
    opportunity_lifecycle_status_counts: Mapping[str, int]
    opportunity_lifecycle_blocker_counts: Mapping[str, int]
    opportunity_lifecycle_rollups: tuple[dict[str, object], ...]
    opportunity_lifecycle_monetizable_after_closeout_or_resolution_count: int
    phase2_closeout_label: str
    phase2_closeout_blockers: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "version": VERSION,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "cycle_ids": list(self.cycle_ids),
            "family_count": len(self.family_rollups),
            "family_rollup_cycle_count": len(self.cycle_ids),
            "shadow_execution_replay_artifact_count": self.summary_artifact_count,
            "shadow_execution_replay_artifact_declared_row_count": self.summary_artifact_declared_row_count,
            "shadow_execution_replay_artifact_loaded_row_count": self.summary_artifact_loaded_row_count,
            "shadow_execution_replay_artifact_skipped_row_count": self.summary_artifact_skipped_row_count,
            "shadow_execution_replay_artifact_row_counter_mismatch": self.row_counter_mismatch,
            "family_label_counts": dict(self.label_counts),
            "insufficient_family_count": self.insufficient_family_count,
            "family_rollups": [dict(row) for row in self.family_rollups],
            "evidence_complete": self.evidence_complete,
            "paper_evidence_gate_counts": dict(self.paper_evidence_gate_counts),
            "paper_candidate_watch_family_count": self.paper_candidate_watch_family_count,
            "cost_adjusted_markout_family_count": self.cost_adjusted_markout_family_count,
            "cost_adjusted_markout_advisory_only": True,
            "cost_adjusted_markout_not_for_runtime_policy": True,
            "resolved_outcome_family_count": self.resolved_outcome_family_count,
            "resolved_outcome_advisory_only": True,
            "resolved_outcome_not_for_runtime_policy": True,
            "resolution_profitability_label_counts": dict(self.resolution_profitability_label_counts),
            "resolution_profitability_advisory_only": True,
            "resolution_profitability_not_for_runtime_policy": True,
            "segment_scorecard_label_counts": dict(self.segment_scorecard_label_counts),
            "segment_scorecard_thresholds": dict(_SEGMENT_SCORECARD_THRESHOLDS),
            "segment_scorecard_advisory_only": True,
            "segment_scorecard_not_for_runtime_policy": True,
            "family_suppression_label_counts": dict(self.family_suppression_label_counts),
            "family_suppression_advisory_only": True,
            "family_suppression_not_for_runtime_policy": True,
            "survival_label_counts": dict(self.survival_label_counts),
            "survival_blocker_counts": dict(self.survival_blocker_counts),
            "survival_funnel_counts": dict(self.survival_funnel_counts),
            "survival_funnel_rates": dict(self.survival_funnel_rates),
            "survival_stage_skip_blocker_counts": dict(self.survival_stage_skip_blocker_counts),
            "survival_label_rollups": [dict(row) for row in self.survival_label_rollups],
            "opportunity_lifecycle_status_counts": dict(self.opportunity_lifecycle_status_counts),
            "opportunity_lifecycle_blocker_counts": dict(self.opportunity_lifecycle_blocker_counts),
            "opportunity_lifecycle_rollups": [dict(row) for row in self.opportunity_lifecycle_rollups],
            "opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": self.opportunity_lifecycle_monetizable_after_closeout_or_resolution_count,
            "opportunity_lifecycle_required_statuses": list(_REQUIRED_OPPORTUNITY_LIFECYCLE_STATUSES),
            "opportunity_lifecycle_monetizable_requires_positive_closeout_or_resolution_pnl": True,
            "opportunity_lifecycle_advisory_only": True,
            "opportunity_lifecycle_not_for_runtime_policy": True,
            "survival_label_advisory_only": True,
            "survival_label_not_for_runtime_policy": True,
            "survival_blocker_advisory_only": True,
            "survival_blocker_not_for_runtime_policy": True,
            "survival_funnel_advisory_only": True,
            "survival_funnel_not_for_runtime_policy": True,
            "phase2_closeout_label": self.phase2_closeout_label,
            "phase2_closeout_blockers": list(self.phase2_closeout_blockers),
            "phase2_closeout_advisory_only": True,
            "phase2_closeout_not_for_runtime_policy": True,
            "paper_evidence_gate_thresholds": dict(_PAPER_EVIDENCE_THRESHOLDS),
            "paper_evidence_gate_advisory_only": True,
            "paper_evidence_gate_not_for_runtime_policy": True,
        }


def load_shadow_execution_replay_artifacts(
    artifacts_dir: str | Path,
    *,
    latest_n: int | None = None,
    strict_schema: bool = False,
) -> tuple[tuple[ShadowExecutionReplayArtifact, ...], dict[str, object]]:
    artifacts = _load_shadow_execution_replay_artifacts(
        artifacts_dir,
        latest_n=latest_n,
        strict_schema=strict_schema,
    )
    summary = summarize_shadow_execution_replay_artifacts(artifacts)
    return artifacts, summary


def build_shadow_execution_replay_rollup(
    artifacts: Sequence[ShadowExecutionReplayArtifact],
) -> ShadowExecutionReplayRollup:
    cycle_ids = tuple(sorted({artifact.cycle_id for artifact in artifacts}))
    train_cycle_ids, holdout_cycle_ids = _split_cycle_ids(cycle_ids)

    summary = summarize_shadow_execution_replay_artifacts(artifacts)
    summary_artifact_count = int(summary.get("shadow_execution_replay_artifact_count", 0))
    summary_artifact_declared_row_count = int(summary.get("shadow_execution_replay_artifact_declared_row_count", 0))
    summary_artifact_loaded_row_count = int(summary.get("shadow_execution_replay_artifact_loaded_row_count", 0))
    summary_artifact_skipped_row_count = int(summary.get("shadow_execution_replay_artifact_skipped_row_count", 0))

    family_row_map: dict[str, list[tuple[int, Mapping[str, object]]]] = {}
    all_rows: list[Mapping[str, object]] = []
    for artifact in artifacts:
        for row in artifact.rows:
            family = str(row.get("family") or "").strip() or "unknown"
            family_row_map.setdefault(family, []).append((artifact.cycle_id, row))
            all_rows.append(row)

    survival_label_counter = Counter(_row_survival_label(row) for row in all_rows)
    survival_blocker_counter = _survival_blocker_counts(all_rows)
    survival_funnel = _survival_funnel_dashboard(all_rows)
    survival_rollups = _survival_label_rollups(all_rows)
    opportunity_lifecycle_status_counts = _opportunity_lifecycle_status_counts(all_rows)
    opportunity_lifecycle_blocker_counts = _opportunity_lifecycle_blocker_counts(all_rows)
    opportunity_lifecycle_rollups = _opportunity_lifecycle_rollups(all_rows)
    opportunity_lifecycle_monetizable_count = sum(
        int(row.get("monetizable_after_closeout_or_resolution_count", 0))
        for row in opportunity_lifecycle_rollups
    )
    label_counter: Counter[str] = Counter()
    paper_gate_counter: Counter[str] = Counter()
    resolution_profitability_counter: Counter[str] = Counter()
    segment_scorecard_counter: Counter[str] = Counter()
    family_suppression_counter: Counter[str] = Counter()
    candidate_phase3_governance_family_count = 0
    suppressed_family_count = 0
    family_rollups: list[dict[str, object]] = []
    insufficient_family_count = 0
    paper_candidate_watch_family_count = 0
    cost_adjusted_markout_family_count = 0
    resolved_outcome_family_count = 0

    for family, family_rows in sorted(family_row_map.items(), key=lambda item: item[0]):
        sorted_rows = tuple(
            row for _, row in sorted(
                ((cycle_id, row) for cycle_id, row in family_rows),
                key=lambda item: (item[0], str(item[1].get("candidate_key", ""))),
            )
        )
        all_cycle_ids = tuple(sorted({_row_cycle_id(row) for row in sorted_rows}))
        family_train_cycle_ids = tuple(cycle_id for cycle_id in train_cycle_ids if cycle_id in all_cycle_ids)
        family_holdout_cycle_ids = tuple(cycle_id for cycle_id in holdout_cycle_ids if cycle_id in all_cycle_ids)
        train_rows = _family_cycle_rows(sorted_rows, train_cycle_ids)
        holdout_rows = _family_cycle_rows(sorted_rows, holdout_cycle_ids)
        requested_notional = _round6(sum(_safe_float(row.get("requested_notional")) for row in sorted_rows))
        executable_notional = _round6(sum(_safe_float(row.get("executable_notional")) for row in sorted_rows))
        unfilled_notional = _round6(sum(_safe_float(row.get("unfilled_notional")) for row in sorted_rows))
        fee_notional = _round6(sum(_safe_float(row.get("fee_notional")) for row in sorted_rows))
        mean_fill_ratio = _mean([_safe_float(row.get("fill_ratio")) for row in sorted_rows])
        train_mean_fill_ratio = _mean([_safe_float(row.get("fill_ratio")) for row in train_rows])
        holdout_mean_fill_ratio = _mean([_safe_float(row.get("fill_ratio")) for row in holdout_rows])
        markout_eligible_count = sum(1 for row in sorted_rows if bool(row.get("markout_eligible")))
        markout_eligible_rate = _round6(markout_eligible_count / len(sorted_rows)) if sorted_rows else 0.0
        mean_fee_bps = _mean([_safe_float(row.get("fee_bps")) for row in sorted_rows])
        mean_spread_slippage_bps = _mean([_safe_float(row.get("spread_slippage_bps")) for row in sorted_rows])
        capacity_p10 = _percentile_ceil(
            [_safe_float(row.get("capacity_notional")) for row in sorted_rows], 10
        )
        execution_quality_label = _execution_quality_label(
            train_mean_fill_ratio,
            holdout_mean_fill_ratio,
            len(train_rows),
            len(holdout_rows),
        )
        execution_quality_delta = _round6(holdout_mean_fill_ratio - train_mean_fill_ratio)
        observed_markout_count_by_horizon, mean_net_markout_by_horizon = _mean_net_markout_mapping(sorted_rows)
        best_net_markout_horizon, best_net_markout = _best_horizon_value(mean_net_markout_by_horizon)
        resolved_outcome_summary = _resolved_outcome_summary(sorted_rows)
        if mean_net_markout_by_horizon:
            cost_adjusted_markout_family_count += 1
        resolution_profitability_label = str(resolved_outcome_summary["resolution_profitability_label"])
        resolution_profitability_counter[resolution_profitability_label] += 1
        if int(resolved_outcome_summary["resolved_outcome_sample_count"]) > 0:
            resolved_outcome_family_count += 1
        paper_evidence_label, paper_evidence_blockers = _paper_evidence_gate(
            cycle_count=len(all_cycle_ids),
            holdout_row_count=len(holdout_rows),
            execution_quality_label=execution_quality_label,
            mean_fill_ratio=mean_fill_ratio,
            markout_eligible_rate=markout_eligible_rate,
            capacity_p10=capacity_p10,
            mean_spread_slippage_bps=mean_spread_slippage_bps,
            skipped_row_count=summary_artifact_skipped_row_count,
        )
        if execution_quality_label == "insufficient_window_evidence":
            insufficient_family_count += 1
        lower_confidence_bound_net_resolution_pnl = resolved_outcome_summary[
            "lower_confidence_bound_net_resolution_pnl"
        ]
        segment_scorecard_label, segment_scorecard_blockers = _segment_scorecard_label(
            cycle_count=len(all_cycle_ids),
            holdout_row_count=len(holdout_rows),
            paper_evidence_label=paper_evidence_label,
            resolved_outcome_sample_count=int(resolved_outcome_summary["resolved_outcome_sample_count"]),
            lower_confidence_bound_net_resolution_pnl=lower_confidence_bound_net_resolution_pnl,
            max_resolution_drawdown_pnl=resolved_outcome_summary["max_resolution_drawdown_pnl"],
            capacity_p10=capacity_p10,
        )
        family_suppression_label, family_suppression_reasons = _family_suppression_label(
            family=family,
            resolution_profitability_label=resolution_profitability_label,
            segment_scorecard_label=segment_scorecard_label,
        )
        if paper_evidence_label == "paper_candidate_watch":
            paper_candidate_watch_family_count += 1
        if segment_scorecard_label == "candidate_phase3_governance":
            candidate_phase3_governance_family_count += 1
        if family_suppression_label.startswith("suppress"):
            suppressed_family_count += 1
        label_counter[execution_quality_label] += 1
        paper_gate_counter[paper_evidence_label] += 1
        segment_scorecard_counter[segment_scorecard_label] += 1
        family_suppression_counter[family_suppression_label] += 1

        family_rollups.append(
            ShadowExecutionReplayFamilyRollup(
                family=family,
                cycle_ids=all_cycle_ids,
                row_count=len(sorted_rows),
                requested_notional=requested_notional,
                executable_notional=executable_notional,
                unfilled_notional=unfilled_notional,
                fee_notional=fee_notional,
                mean_fill_ratio=mean_fill_ratio,
                markout_eligible_rate=markout_eligible_rate,
                mean_fee_bps=mean_fee_bps,
                mean_spread_slippage_bps=mean_spread_slippage_bps,
                capacity_p10=capacity_p10,
                train_cycle_ids=family_train_cycle_ids,
                holdout_cycle_ids=family_holdout_cycle_ids,
                train_row_count=len(train_rows),
                holdout_row_count=len(holdout_rows),
                train_mean_fill_ratio=train_mean_fill_ratio,
                holdout_mean_fill_ratio=holdout_mean_fill_ratio,
                execution_quality_label=execution_quality_label,
                execution_quality_delta=execution_quality_delta,
                paper_evidence_label=paper_evidence_label,
                paper_evidence_blockers=paper_evidence_blockers,
                observed_markout_count_by_horizon=observed_markout_count_by_horizon,
                mean_net_markout_after_entry_cost_bps_by_horizon=mean_net_markout_by_horizon,
                best_net_markout_horizon=best_net_markout_horizon,
                best_net_markout_after_entry_cost_bps=best_net_markout,
                resolved_outcome_sample_count=int(resolved_outcome_summary["resolved_outcome_sample_count"]),
                resolved_outcome_win_count=int(resolved_outcome_summary["resolved_outcome_win_count"]),
                resolved_outcome_loss_count=int(resolved_outcome_summary["resolved_outcome_loss_count"]),
                total_net_resolution_pnl=resolved_outcome_summary["total_net_resolution_pnl"],
                mean_net_resolution_pnl=resolved_outcome_summary["mean_net_resolution_pnl"],
                median_net_resolution_pnl=resolved_outcome_summary["median_net_resolution_pnl"],
                resolved_outcome_win_rate=resolved_outcome_summary["resolved_outcome_win_rate"],
                resolved_outcome_loss_rate=resolved_outcome_summary["resolved_outcome_loss_rate"],
                max_resolution_drawdown_pnl=resolved_outcome_summary["max_resolution_drawdown_pnl"],
                lower_confidence_bound_net_resolution_pnl=lower_confidence_bound_net_resolution_pnl,
                resolution_profitability_label=resolution_profitability_label,
                segment_scorecard_label=segment_scorecard_label,
                segment_scorecard_blockers=segment_scorecard_blockers,
                family_suppression_label=family_suppression_label,
                family_suppression_reasons=family_suppression_reasons,
                outcome_sources=tuple(str(value) for value in resolved_outcome_summary["outcome_sources"]),
            ).to_dict()
        )

    sorted_family_rollups = tuple(
        sorted(
            family_rollups,
            key=lambda row: (
                _PAPER_EVIDENCE_LABEL_PRIORITY.get(str(row.get("paper_evidence_label", "")), 99),
                _EXECUTION_QUALITY_LABEL_PRIORITY.get(str(row.get("execution_quality_label", "")), 99),
                -int(row.get("row_count", 0)),
                str(row.get("family", "")),
            ),
        )
    )

    row_counter_mismatch = summary_artifact_declared_row_count != (
        summary_artifact_loaded_row_count + summary_artifact_skipped_row_count
    )
    evidence_complete = (
        bool(cycle_ids)
        and summary_artifact_loaded_row_count > 0
        and summary_artifact_skipped_row_count == 0
        and not row_counter_mismatch
    )
    phase2_closeout_label, phase2_closeout_blockers = _phase2_closeout_label(
        candidate_family_count=candidate_phase3_governance_family_count,
        suppressed_family_count=suppressed_family_count,
        skipped_row_count=summary_artifact_skipped_row_count,
        row_counter_mismatch=row_counter_mismatch,
    )

    return ShadowExecutionReplayRollup(
        cycle_ids=cycle_ids,
        summary_artifact_count=summary_artifact_count,
        summary_artifact_declared_row_count=summary_artifact_declared_row_count,
        summary_artifact_loaded_row_count=summary_artifact_loaded_row_count,
        summary_artifact_skipped_row_count=summary_artifact_skipped_row_count,
        row_counter_mismatch=row_counter_mismatch,
        family_rollups=tuple(sorted_family_rollups),
        label_counts=dict(sorted((str(label), count) for label, count in label_counter.items())),
        insufficient_family_count=insufficient_family_count,
        evidence_complete=evidence_complete,
        paper_evidence_gate_counts=dict(sorted((str(label), count) for label, count in paper_gate_counter.items())),
        paper_candidate_watch_family_count=paper_candidate_watch_family_count,
        cost_adjusted_markout_family_count=cost_adjusted_markout_family_count,
        resolved_outcome_family_count=resolved_outcome_family_count,
        resolution_profitability_label_counts=dict(
            sorted((str(label), count) for label, count in resolution_profitability_counter.items())
        ),
        segment_scorecard_label_counts=dict(
            sorted((str(label), count) for label, count in segment_scorecard_counter.items())
        ),
        family_suppression_label_counts=dict(
            sorted((str(label), count) for label, count in family_suppression_counter.items())
        ),
        survival_label_counts=dict(sorted((str(label), count) for label, count in survival_label_counter.items())),
        survival_blocker_counts=dict(sorted((str(blocker), count) for blocker, count in survival_blocker_counter.items())),
        survival_funnel_counts=dict(survival_funnel["counts"]),
        survival_funnel_rates=dict(survival_funnel["rates"]),
        survival_stage_skip_blocker_counts=dict(survival_funnel["stage_skip_blocker_counts"]),
        survival_label_rollups=survival_rollups,
        opportunity_lifecycle_status_counts=opportunity_lifecycle_status_counts,
        opportunity_lifecycle_blocker_counts=opportunity_lifecycle_blocker_counts,
        opportunity_lifecycle_rollups=opportunity_lifecycle_rollups,
        opportunity_lifecycle_monetizable_after_closeout_or_resolution_count=opportunity_lifecycle_monetizable_count,
        phase2_closeout_label=phase2_closeout_label,
        phase2_closeout_blockers=phase2_closeout_blockers,
    )


def rollup_shadow_execution_replay_artifacts(
    artifacts_dir: str | Path,
    *,
    latest_n: int | None = None,
    strict_schema: bool = False,
) -> ShadowExecutionReplayRollup:
    artifacts, _ = load_shadow_execution_replay_artifacts(
        artifacts_dir,
        latest_n=latest_n,
        strict_schema=strict_schema,
    )
    return build_shadow_execution_replay_rollup(artifacts)


def format_shadow_execution_replay_rollup_markdown(rollup: ShadowExecutionReplayRollup) -> str:
    payload = rollup.to_dict()
    lines = [
        "# Shadow execution replay rollup",
        f"- schema: {payload['schema']}",
        f"- version: `{payload['version']}`",
        f"- advisory_only: `{payload['advisory_only']}`",
        f"- not_for_runtime_policy: `{payload['not_for_runtime_policy']}`",
        f"- evidence_complete: `{payload['evidence_complete']}`",
        f"- cycle_ids: `{','.join(str(cycle_id) for cycle_id in payload['cycle_ids']) or 'none'}`",
        f"- artifact_count: `{payload['shadow_execution_replay_artifact_count']}`",
        f"- artifact_loaded_rows: `{payload['shadow_execution_replay_artifact_loaded_row_count']}`",
        f"- artifact_skipped_rows: `{payload['shadow_execution_replay_artifact_skipped_row_count']}`",
        f"- family_count: `{payload['family_count']}`",
        f"- paper_candidate_watch_family_count: `{payload['paper_candidate_watch_family_count']}`",
        "",
        "## Survival labels",
    ]

    survival_label_counts = payload.get("survival_label_counts", {})
    if isinstance(survival_label_counts, Mapping) and survival_label_counts:
        for label, count in sorted(survival_label_counts.items()):
            lines.append(f"- {label}: `{count}`")
    else:
        lines.append("- none")

    lines.extend(["", "## Opportunity lifecycle statuses"])
    lifecycle_counts = payload.get("opportunity_lifecycle_status_counts", {})
    if isinstance(lifecycle_counts, Mapping) and lifecycle_counts:
        for label, count in sorted(lifecycle_counts.items()):
            lines.append(f"- {label}: `{count}`")
    else:
        lines.append("- none")

    lines.extend(["", "### Survival rollups"])
    survival_rollups = payload.get("survival_label_rollups", [])
    if isinstance(survival_rollups, Sequence) and survival_rollups:
        for row in survival_rollups:
            if not isinstance(row, Mapping):
                continue
            label_counts = row.get("label_counts", {})
            if isinstance(label_counts, Mapping):
                labels = ",".join(f"{label}:{count}" for label, count in sorted(label_counts.items())) or "none"
            else:
                labels = "none"
            lines.append(
                "- "
                f"{row.get('family', 'unknown')} / {row.get('category', 'unknown')} / {row.get('source', 'unknown')}"
                f" labels={labels}"
                f" rows={row.get('row_count', 0)}"
            )
    else:
        lines.append("- none")

    lines.extend([
        "",
        "## Family rollups",
    ])

    for family_row in payload["family_rollups"]:
        lines.append(
            "- "
            f"{family_row['family']}"
            f" label={family_row['execution_quality_label']}"
            f" paper_evidence={family_row['paper_evidence_label']}"
            f" blockers={','.join(family_row['paper_evidence_blockers']) or 'none'}"
            f" rows={family_row['row_count']}"
            f" fill={family_row['mean_fill_ratio']}"
            f" train_mean={family_row['train_mean_fill_ratio']}"
            f" holdout_mean={family_row['holdout_mean_fill_ratio']}"
        )

    if not payload["family_rollups"]:
        lines.append("- none")

    return "\n".join(lines) + "\n"


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an advisory-only shadow execution replay rollup.")
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--latest-n", type=int, default=None, dest="latest_n")
    parser.add_argument("--indent", type=int, default=2, dest="indent")
    parser.add_argument("--format", choices=("json", "markdown"), default="json", dest="output_format")
    parser.add_argument("--strict-schema", action="store_true", dest="strict_schema")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    rollup = rollup_shadow_execution_replay_artifacts(
        args.artifacts_dir,
        latest_n=args.latest_n,
        strict_schema=args.strict_schema,
    )
    if args.output_format == "markdown":
        print(format_shadow_execution_replay_rollup_markdown(rollup), end="")
    else:
        print(json.dumps(rollup.to_dict(), indent=args.indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
