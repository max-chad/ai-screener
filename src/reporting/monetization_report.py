from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.reporting.cycle_artifacts import (
    CanaryEvidenceManifest,
    CycleArtifact,
    load_canary_evidence_manifests,
    load_cycle_artifacts,
)
from src.reporting.phase3_ev_governance_artifacts import (
    build_phase3_ev_governance_artifacts,
)
from src.reporting.phase3_governance_artifacts import (
    build_phase3_governance_artifacts,
)
from src.reporting.shadow_execution_replay_rollup import (
    rollup_shadow_execution_replay_artifacts,
)

_LABEL_PRIORITY = {
    "candidate_live_canary": 0,
    "positive_watch": 1,
    "negative_edge_kill": 2,
    "noisy_monitor": 3,
    "insufficient_evidence": 4,
}

_HORIZON_DRILLDOWN_CONFIDENCE_METHOD = "aggregate_markout_lcb_floor_stderr_v1"
_HORIZON_MARKOUT_COST_BPS = 5.0
_HORIZON_LCB_Z_SCORE = 1.96
_HORIZON_LCB_STDERR_FLOOR_BPS = 5.0
_HORIZON_EDGE_LABEL_PRIORITY = {
    "positive_horizon_watch": 0,
    "short_horizon_watch": 1,
    "deprioritize_or_kill": 2,
    "insufficient_horizon_evidence": 3,
}
_MONETIZATION_PRIORITY_BY_HORIZON_LABEL = {
    "positive_horizon_watch": (
        "P1",
        "primary_monetization_focus",
        "rank_focused_subsegments_for_paper_canary",
    ),
    "short_horizon_watch": (
        "P2",
        "short_horizon_experiment",
        "test_30m_only_exit_and_latency_sensitivity",
    ),
    "deprioritize_or_kill": (
        "P3",
        "deprioritize_or_kill",
        "exclude_from_monetization_focus_or_use_as_negative_filter",
    ),
    "insufficient_horizon_evidence": (
        "P4",
        "evidence_backlog",
        "collect_more_evidence_before_priority_upgrade",
    ),
}
_MONETIZATION_PRIORITY_ORDER = {"P1": 0, "P2": 1, "P3": 2, "P4": 3}
_STABILITY_LABEL_PRIORITY = {
    "stable_positive": 0,
    "unstable_positive": 1,
    "negative_or_decaying": 2,
    "insufficient_window_evidence": 3,
}
_FOCUSED_SUBSEGMENT_PARENT_TIERS = {"P1", "P2"}
_FILL_CAPACITY_MIN_EXECUTABLE_FILL_RATIO = 0.90
_FILL_CAPACITY_MAX_DEPTH_UTILIZATION = 0.25
_FILL_CAPACITY_MAX_SPREAD_BPS = 50.0
_SUBSEGMENT_DRILLDOWN_LIMIT = 20
_SHADOW_OUTCOME_HORIZON_ORDER = ("5m", "30m", "2h", "24h")
_FOCUSED_EVIDENCE_PROBABILITY_SOURCES = (
    "model_probability",
    "predicted_probability",
    "forecast_probability",
    "hybrid_probability",
)
_POLYMARKET_DOCS_BASIS = "polymarket_docs_llms_clob_openapi_data_api_2026_05"
_POLYMARKET_IDENTIFIER_REQUIREMENTS = ("token_id_asset_id", "condition_id")
_POLYMARKET_FOCUSED_MARKET_DATA_REQUIREMENTS = (
    {
        "endpoint": "GET /prices-history",
        "identifier": "token_id_asset_id",
        "purpose": "momentum_price_path_and_30m_markout_cross_check",
        "doc_note": "market_query_parameter_is_asset_id_token_id_not_condition_id",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    },
    {
        "endpoint": "POST /batch-prices-history",
        "identifier": "token_id_asset_id",
        "purpose": "bulk_price_path_for_top_focused_tokens",
        "doc_note": "maximum_20_asset_ids_per_request",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    },
    {
        "endpoint": "GET /book",
        "identifier": "token_id_asset_id",
        "purpose": "entry_spread_depth_tick_min_order_snapshot",
        "doc_note": "token_id_query_parameter_is_asset_id",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    },
    {
        "endpoint": "GET /clob-markets/{condition_id}",
        "identifier": "condition_id",
        "purpose": "fee_tick_reward_rfq_market_constraints",
        "doc_note": "condition_id_path_parameter_for_market_level_constraints",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    },
    {
        "endpoint": "GET data-api /trades",
        "identifier": "condition_id",
        "purpose": "trade_flow_side_timestamp_sanity_check",
        "doc_note": "market_filter_uses_condition_ids",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    },
)
_POLYMARKET_FOCUSED_MARKET_DATA_MARKDOWN = "prices_history_token,book_token,clob_market_info,trades_condition"
_POLYMARKET_PROBABILITY_FEATURE_SOURCE = "doc_aligned_polymarket_market_microstructure_v1"
_POLYMARKET_PRICE_HISTORY_MAX_BATCH_SIZE = 20
_POLYMARKET_PROBABILITY_FEATURE_ENDPOINT_SEQUENCE = (
    "GET /prices-history?market=<token_id_asset_id>",
    "GET /book?token_id=<token_id_asset_id>",
    "GET /clob-markets/{condition_id}",
    "GET data-api /trades?market=<condition_id>",
)


@dataclass(slots=True, frozen=True)
class MonetizationSafetySummary:
    live_submit_attempts_in_cycle: int
    executions_submitted: int
    live_allowed: int
    live_readiness_blockers: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "live_submit_attempts_in_cycle": self.live_submit_attempts_in_cycle,
            "executions_submitted": self.executions_submitted,
            "live_allowed": self.live_allowed,
            "live_readiness_blockers": list(self.live_readiness_blockers),
        }


@dataclass(slots=True, frozen=True)
class MonetizationSegmentRollup:
    segment_id: str
    latest_label: str
    recommended_action: str
    observed_cycle_count: int
    first_cycle_id: int
    latest_cycle_id: int
    label_counts: Mapping[str, int]
    latest_sample_count: int
    latest_resolved_or_markout_sample_count: int
    latest_resolved_count: int
    latest_entry_edge_mean_bps: float | None
    latest_net_pnl_mean: float | None
    latest_net_pnl_median: float | None
    latest_markout_observed_count_by_horizon: Mapping[str, int]
    latest_markout_mean_bps_by_horizon: Mapping[str, float]
    latest_gate_failures: tuple[str, ...]
    trend_flags: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "segment_id": self.segment_id,
            "latest_label": self.latest_label,
            "recommended_action": self.recommended_action,
            "observed_cycle_count": self.observed_cycle_count,
            "first_cycle_id": self.first_cycle_id,
            "latest_cycle_id": self.latest_cycle_id,
            "label_counts": dict(self.label_counts),
            "latest_sample_count": self.latest_sample_count,
            "latest_resolved_or_markout_sample_count": self.latest_resolved_or_markout_sample_count,
            "latest_resolved_count": self.latest_resolved_count,
            "latest_entry_edge_mean_bps": self.latest_entry_edge_mean_bps,
            "latest_net_pnl_mean": self.latest_net_pnl_mean,
            "latest_net_pnl_median": self.latest_net_pnl_median,
            "latest_markout_observed_count_by_horizon": dict(self.latest_markout_observed_count_by_horizon),
            "latest_markout_mean_bps_by_horizon": dict(self.latest_markout_mean_bps_by_horizon),
            "latest_gate_failures": list(self.latest_gate_failures),
            "trend_flags": list(self.trend_flags),
        }


@dataclass(slots=True, frozen=True)
class MonetizationOperatorReport:
    version: int
    advisory_only: bool
    not_for_runtime_policy: bool
    cycle_ids: tuple[int, ...]
    safety: MonetizationSafetySummary
    segments: tuple[MonetizationSegmentRollup, ...]
    candidate_live_canary_segments: tuple[str, ...]
    positive_watch_segments: tuple[str, ...]
    negative_edge_segments: tuple[str, ...]
    noisy_monitor_segments: tuple[str, ...]
    insufficient_evidence_segments: tuple[str, ...]
    action_plan: Mapping[str, object]
    horizon_drilldowns: tuple[Mapping[str, object], ...]
    best_horizon_watch_segments: tuple[str, ...]
    kill_or_deprioritize_segments: tuple[str, ...]
    best_segments: tuple[Mapping[str, object], ...]
    watch_segments: tuple[Mapping[str, object], ...]
    kill_segments: tuple[Mapping[str, object], ...]
    canary_blockers: tuple[str, ...]
    subsegment_drilldowns: tuple[Mapping[str, object], ...]
    monetization_priority_matrix: tuple[Mapping[str, object], ...]
    low_priority_sink_segments: tuple[Mapping[str, object], ...]
    focused_subsegment_rankings: tuple[Mapping[str, object], ...]
    focused_subsegment_gaps: tuple[Mapping[str, object], ...]
    focused_subsegment_evidence_plan: tuple[Mapping[str, object], ...]
    probability_feature_collection_queue: tuple[Mapping[str, object], ...]
    out_of_sample_stability: tuple[Mapping[str, object], ...]
    fill_capacity_diagnostics: tuple[Mapping[str, object], ...]
    readiness_blocker_diagnostics: Mapping[str, object]
    readiness_blocker_resolution_queue: tuple[Mapping[str, object], ...]
    target_runtime_gate_diagnostics: Mapping[str, object]
    canary_evidence_manifest_diagnostics: Mapping[str, object]
    execution_replay_oos_summary: Mapping[str, object]
    phase3_governance_summary: Mapping[str, object]
    phase3_ev_governance_summary: Mapping[str, object]
    phase4_ev_promotion_summary: Mapping[str, object]
    phase5_paper_monetization_summary: Mapping[str, object]
    development_status: Mapping[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "advisory_only": self.advisory_only,
            "not_for_runtime_policy": self.not_for_runtime_policy,
            "cycle_ids": list(self.cycle_ids),
            "cycle_count": len(self.cycle_ids),
            "safety": self.safety.to_dict(),
            "candidate_live_canary_segments": list(self.candidate_live_canary_segments),
            "positive_watch_segments": list(self.positive_watch_segments),
            "negative_edge_segments": list(self.negative_edge_segments),
            "noisy_monitor_segments": list(self.noisy_monitor_segments),
            "insufficient_evidence_segments": list(self.insufficient_evidence_segments),
            "segments": [row.to_dict() for row in self.segments],
            "action_plan": dict(self.action_plan),
            "horizon_drilldown_version": 1,
            "horizon_drilldown_advisory_only": True,
            "horizon_drilldown_not_for_runtime_policy": True,
            "horizon_drilldowns": [dict(row) for row in self.horizon_drilldowns],
            "best_horizon_watch_segments": list(self.best_horizon_watch_segments),
            "kill_or_deprioritize_segments": list(self.kill_or_deprioritize_segments),
            "best_segments": [dict(row) for row in self.best_segments],
            "watch_segments": [dict(row) for row in self.watch_segments],
            "kill_segments": [dict(row) for row in self.kill_segments],
            "canary_blockers": list(self.canary_blockers),
            "subsegment_drilldown_version": 1,
            "subsegment_drilldown_advisory_only": True,
            "subsegment_drilldown_not_for_runtime_policy": True,
            "subsegment_drilldown_granularity": "candidate_distribution_only",
            "subsegment_drilldowns": [dict(row) for row in self.subsegment_drilldowns],
            "monetization_priority_matrix_version": 1,
            "monetization_priority_matrix_advisory_only": True,
            "monetization_priority_matrix_not_for_runtime_policy": True,
            "monetization_priority_matrix": [dict(row) for row in self.monetization_priority_matrix],
            "low_priority_sink_version": 1,
            "low_priority_sink_advisory_only": True,
            "low_priority_sink_not_for_runtime_policy": True,
            "low_priority_sink_segments": [dict(row) for row in self.low_priority_sink_segments],
            "focused_subsegment_ranking_version": 1,
            "focused_subsegment_ranking_advisory_only": True,
            "focused_subsegment_ranking_not_for_runtime_policy": True,
            "focused_subsegment_ranking_granularity": "candidate_distribution_only",
            "focused_subsegment_rankings": [dict(row) for row in self.focused_subsegment_rankings],
            "focused_subsegment_gap_version": 1,
            "focused_subsegment_gap_advisory_only": True,
            "focused_subsegment_gap_not_for_runtime_policy": True,
            "focused_subsegment_gaps": [dict(row) for row in self.focused_subsegment_gaps],
            "focused_subsegment_evidence_plan_version": 1,
            "focused_subsegment_evidence_plan_advisory_only": True,
            "focused_subsegment_evidence_plan_not_for_runtime_policy": True,
            "focused_subsegment_evidence_plan": [
                dict(row) for row in self.focused_subsegment_evidence_plan
            ],
            "probability_feature_collection_queue_version": 1,
            "probability_feature_collection_queue_advisory_only": True,
            "probability_feature_collection_queue_not_for_runtime_policy": True,
            "probability_feature_collection_queue": [
                dict(row) for row in self.probability_feature_collection_queue
            ],
            "out_of_sample_stability_version": 1,
            "out_of_sample_stability_advisory_only": True,
            "out_of_sample_stability_not_for_runtime_policy": True,
            "out_of_sample_stability": [dict(row) for row in self.out_of_sample_stability],
            "fill_capacity_diagnostic_version": 1,
            "fill_capacity_diagnostic_advisory_only": True,
            "fill_capacity_diagnostic_not_for_runtime_policy": True,
            "fill_capacity_diagnostics": [dict(row) for row in self.fill_capacity_diagnostics],
            "readiness_blocker_diagnostics_version": 1,
            "readiness_blocker_diagnostics_advisory_only": True,
            "readiness_blocker_diagnostics_not_for_runtime_policy": True,
            "readiness_blocker_diagnostics": dict(self.readiness_blocker_diagnostics),
            "readiness_blocker_resolution_queue_version": 1,
            "readiness_blocker_resolution_queue_advisory_only": True,
            "readiness_blocker_resolution_queue_not_for_runtime_policy": True,
            "readiness_blocker_resolution_queue": [
                dict(row) for row in self.readiness_blocker_resolution_queue
            ],
            "target_runtime_gate_diagnostics_version": 1,
            "target_runtime_gate_diagnostics_advisory_only": True,
            "target_runtime_gate_diagnostics_not_for_runtime_policy": True,
            "target_runtime_gate_diagnostics": dict(self.target_runtime_gate_diagnostics),
            "canary_evidence_manifest_diagnostics_version": 1,
            "canary_evidence_manifest_diagnostics_advisory_only": True,
            "canary_evidence_manifest_diagnostics_not_for_runtime_policy": True,
            "canary_evidence_manifest_diagnostics": dict(self.canary_evidence_manifest_diagnostics),
            "development_status_version": 1,
            "development_status_advisory_only": True,
            "development_status_not_for_runtime_policy": True,
            "development_status": dict(self.development_status),
            **dict(self.execution_replay_oos_summary),
            **{key: value for key, value in dict(self.phase3_governance_summary).items() if key.startswith("phase3_")},
            **{
                key: value
                for key, value in dict(self.phase3_ev_governance_summary).items()
                if key.startswith("phase3_ev_") or key.startswith("phase3_ev_governance_")
            },
            **{
                key: value
                for key, value in dict(self.phase4_ev_promotion_summary).items()
                if key.startswith("phase4_ev_")
            },
            "phase5_paper_monetization_summary": dict(self.phase5_paper_monetization_summary),
            **{
                key: value
                for key, value in dict(self.phase5_paper_monetization_summary).items()
                if key.startswith("phase5_")
            },
        }


def _payload(cycle: CycleArtifact | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(cycle, CycleArtifact):
        payload = dict(cycle.payload)
        payload["cycle_id"] = cycle.cycle_id
        return payload
    return cycle


def _safe_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if not math.isfinite(numeric):
        return default
    return int(numeric)


def _safe_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None
    return numeric


def _string_list(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple, set)):
        return ()
    cleaned = tuple(str(item).strip() for item in value if str(item).strip())
    return tuple(sorted(dict.fromkeys(cleaned)))


def _int_list(value: object) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple, set)):
        return ()
    return tuple(_safe_int(item) for item in value)


def _string_counter(value: object) -> Counter[str]:
    counter: Counter[str] = Counter()
    if isinstance(value, Mapping):
        for key, count in value.items():
            name = str(key).strip()
            if not name:
                continue
            counter[name] += max(0, _safe_int(count))
    return counter


def _numeric_map(value: object) -> dict[str, float]:
    result: dict[str, float] = {}
    if not isinstance(value, Mapping):
        return result
    for key, raw in value.items():
        numeric = _safe_float(raw)
        if numeric is not None:
            result[str(key)] = round(numeric, 6)
    return dict(sorted(result.items()))


def _int_map(value: object) -> dict[str, int]:
    result: dict[str, int] = {}
    if not isinstance(value, Mapping):
        return result
    for key, raw in value.items():
        result[str(key)] = max(0, _safe_int(raw))
    return dict(sorted(result.items()))


def _sorted_counter(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}


def _safe_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y"}:
            return True
        if normalized in {"false", "0", "no", "n"}:
            return False
    return False


def _trend_flags(markout_means: Mapping[str, float]) -> tuple[str, ...]:
    flags: list[str] = []
    markout_30m = _safe_float(markout_means.get("30m"))
    markout_2h = _safe_float(markout_means.get("2h"))
    if markout_30m is None and markout_2h is None:
        flags.append("markout_missing")
    elif markout_30m is not None and markout_2h is not None:
        if markout_30m > 0 and markout_2h < 0:
            flags.append("decays_after_30m")
        elif markout_30m > 0 and markout_2h > 0:
            flags.append("positive_30m_and_2h")
        elif markout_30m < 0 and markout_2h < 0:
            flags.append("negative_30m_and_2h")
        elif markout_30m < 0 and markout_2h > 0:
            flags.append("late_reversal_positive")
    return tuple(flags)


def _cycle_id(payload: Mapping[str, Any], fallback: int) -> int:
    return _safe_int(payload.get("cycle_id"), fallback)


def _normalize_cycles(
    cycles: Iterable[CycleArtifact | Mapping[str, Any]], *, latest_n: int | None
) -> tuple[Mapping[str, Any], ...]:
    payloads = tuple(_payload(cycle) for cycle in cycles)
    ordered = tuple(sorted(enumerate(payloads), key=lambda item: (_cycle_id(item[1], item[0]), item[0])))
    normalized = tuple(payload for _, payload in ordered)
    if latest_n is not None:
        if isinstance(latest_n, bool) or latest_n <= 0:
            raise ValueError("latest_n must be a positive integer when provided")
        normalized = normalized[-latest_n:]
    return normalized


def _build_segment_rollups(cycles: Sequence[Mapping[str, Any]]) -> tuple[MonetizationSegmentRollup, ...]:
    grouped: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
    for index, payload in enumerate(cycles):
        cycle_id = _cycle_id(payload, index)
        raw_segments = payload.get("monetization_candidate_segments", [])
        if not isinstance(raw_segments, Sequence) or isinstance(raw_segments, (str, bytes)):
            continue
        for raw_segment in raw_segments:
            if not isinstance(raw_segment, Mapping):
                continue
            segment_id = str(raw_segment.get("segment_id", "")).strip()
            if not segment_id:
                continue
            grouped.setdefault(segment_id, []).append((cycle_id, raw_segment))

    rollups: list[MonetizationSegmentRollup] = []
    for segment_id, rows in grouped.items():
        ordered_rows = sorted(rows, key=lambda item: item[0])
        latest_cycle_id, latest = ordered_rows[-1]
        latest_label = str(latest.get("profitability_label", "unknown")).strip() or "unknown"
        label_counts: Counter[str] = Counter(
            str(row.get("profitability_label", "unknown")).strip() or "unknown" for _, row in ordered_rows
        )
        markout_means = _numeric_map(latest.get("markout_mean_bps_by_horizon"))
        rollups.append(
            MonetizationSegmentRollup(
                segment_id=segment_id,
                latest_label=latest_label,
                recommended_action=str(latest.get("recommended_action", "")).strip(),
                observed_cycle_count=len(ordered_rows),
                first_cycle_id=ordered_rows[0][0],
                latest_cycle_id=latest_cycle_id,
                label_counts=dict(sorted(label_counts.items())),
                latest_sample_count=_safe_int(latest.get("sample_count")),
                latest_resolved_or_markout_sample_count=_safe_int(
                    latest.get("resolved_or_markout_sample_count")
                ),
                latest_resolved_count=_safe_int(latest.get("resolved_count")),
                latest_entry_edge_mean_bps=_safe_float(latest.get("entry_edge_mean_bps")),
                latest_net_pnl_mean=_safe_float(latest.get("net_pnl_mean")),
                latest_net_pnl_median=_safe_float(latest.get("net_pnl_median")),
                latest_markout_observed_count_by_horizon=_int_map(
                    latest.get("markout_observed_count_by_horizon")
                ),
                latest_markout_mean_bps_by_horizon=markout_means,
                latest_gate_failures=_string_list(latest.get("gate_failures")),
                trend_flags=_trend_flags(markout_means),
            )
        )

    return tuple(
        sorted(
            rollups,
            key=lambda row: (
                _LABEL_PRIORITY.get(row.latest_label, 99),
                -row.latest_resolved_or_markout_sample_count,
                -row.latest_sample_count,
                row.segment_id,
            ),
        )
    )


def _segments_with_label(segments: Iterable[MonetizationSegmentRollup], label: str) -> tuple[str, ...]:
    return tuple(row.segment_id for row in segments if row.latest_label == label)


def _build_safety(cycles: Sequence[Mapping[str, Any]]) -> MonetizationSafetySummary:
    blocker_counts: Counter[str] = Counter()
    for payload in cycles:
        raw_blockers = payload.get("monetization_live_readiness_blockers")
        if isinstance(raw_blockers, Mapping):
            blocker_counts.update(_string_counter(raw_blockers))
        else:
            for blocker in _string_list(raw_blockers):
                blocker_counts[blocker] += 1
    blockers = tuple(sorted(blocker_counts))
    return MonetizationSafetySummary(
        live_submit_attempts_in_cycle=sum(_safe_int(row.get("live_submit_attempts_in_cycle")) for row in cycles),
        executions_submitted=sum(_safe_int(row.get("executions_submitted")) for row in cycles),
        live_allowed=sum(_safe_int(row.get("live_allowed")) for row in cycles),
        live_readiness_blockers=blockers,
    )


def _readiness_summary_prefix(prefix: str, cycles: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    blockers: set[str] = set()
    blocked_families: set[str] = set()
    blocker_family_counts: Counter[str] = Counter()
    for payload in cycles:
        blockers.update(_string_list(payload.get(f"{prefix}_live_readiness_blockers")))
        blocked_families.update(_string_list(payload.get(f"{prefix}_live_readiness_blocked_families")))
        blocker_family_counts.update(
            _string_counter(payload.get(f"{prefix}_live_readiness_blocker_family_counts"))
        )

    sorted_blocked_families = sorted(blocked_families)
    return {
        f"{prefix}_live_readiness_blockers": sorted(blockers),
        f"{prefix}_live_readiness_blocked_families": sorted_blocked_families,
        f"{prefix}_live_readiness_blocked_family_count": len(sorted_blocked_families),
        f"{prefix}_live_readiness_blocker_family_counts": _sorted_counter(blocker_family_counts),
    }


def _build_readiness_blocker_diagnostics(cycles: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    diagnostics = {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "source": "cycle_profitability_and_window_stability_readiness_summaries_v1",
    }
    diagnostics.update(_readiness_summary_prefix("profitability", cycles))
    diagnostics.update(_readiness_summary_prefix("window_stability", cycles))
    return diagnostics


def _build_readiness_blocker_resolution_queue(
    readiness_blocker_diagnostics: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    profitability_counts = _string_counter(
        readiness_blocker_diagnostics.get("profitability_live_readiness_blocker_family_counts")
    )
    window_stability_counts = _string_counter(
        readiness_blocker_diagnostics.get("window_stability_live_readiness_blocker_family_counts")
    )
    blockers = sorted(set(profitability_counts) | set(window_stability_counts))
    rows: list[dict[str, object]] = []
    for blocker in blockers:
        profitability_count = profitability_counts[blocker]
        window_stability_count = window_stability_counts[blocker]
        source_sections: list[str] = []
        if profitability_count > 0:
            source_sections.append("profitability")
        if window_stability_count > 0:
            source_sections.append("window_stability")
        rows.append(
            {
                "blocker": blocker,
                "source_sections": source_sections,
                "profitability_blocked_family_count": profitability_count,
                "window_stability_blocked_family_count": window_stability_count,
                "total_blocked_family_count": profitability_count + window_stability_count,
                "resolution_action": "investigate_artifact_readiness_blocker_source",
                "canary_policy_effect": "blocks_canary_review_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(
        sorted(
            rows,
            key=lambda row: (-_safe_int(row.get("total_blocked_family_count")), str(row.get("blocker", ""))),
        )
    )


def _build_target_runtime_gate_diagnostics(cycles: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    enabled_count = 0
    disabled_count = 0
    missing_count = 0
    latest: bool | None = None
    for payload in cycles:
        if "target_adapter_runtime_enabled" not in payload:
            missing_count += 1
            latest = None
            continue
        enabled = _safe_bool(payload.get("target_adapter_runtime_enabled"))
        if enabled:
            enabled_count += 1
        else:
            disabled_count += 1
        latest = enabled

    if latest is True:
        latest_status = "enabled"
    elif latest is False:
        latest_status = "disabled"
    else:
        latest_status = "missing"

    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "source": "cycle_target_adapter_runtime_enabled_v1",
        "cycles_with_target_adapter_runtime_enabled": enabled_count,
        "cycles_with_target_adapter_runtime_disabled": disabled_count,
        "cycles_missing_target_adapter_runtime_gate": missing_count,
        "latest_target_adapter_runtime_enabled": latest,
        "latest_target_adapter_runtime_gate_status": latest_status,
    }


def _build_canary_evidence_manifest_diagnostics(
    manifests: Sequence[CanaryEvidenceManifest | Mapping[str, Any]],
    *,
    cycle_ids: Sequence[int] = (),
) -> dict[str, object]:
    normalized: list[tuple[int, str, Mapping[str, Any]]] = []
    for index, manifest in enumerate(manifests):
        if isinstance(manifest, CanaryEvidenceManifest):
            normalized.append((manifest.cycle_id, str(manifest.path), manifest.payload))
            continue
        cycle_id = _safe_int(manifest.get("cycle_id"), default=index)
        normalized.append((cycle_id, f"<memory:{index}>", manifest))
    normalized.sort(key=lambda item: item[0])
    loaded_cycle_ids = list(cycle_ids)
    loaded_cycle_id_set = set(loaded_cycle_ids)
    manifest_cycle_ids = [cycle_id for cycle_id, _, _ in normalized]
    manifest_cycle_id_set = set(manifest_cycle_ids)
    cycle_ids_without_manifest = [cycle_id for cycle_id in loaded_cycle_ids if cycle_id not in manifest_cycle_id_set]
    manifests_without_cycle = [cycle_id for cycle_id in manifest_cycle_ids if cycle_id not in loaded_cycle_id_set]
    latest_loaded_cycle_id = loaded_cycle_ids[-1] if loaded_cycle_ids else None

    if not normalized:
        return {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "source": "canary_evidence_manifest_v1",
            "manifest_count": 0,
            "manifest_cycle_ids": [],
            "latest_manifest_cycle_id": None,
            "latest_target_adapter_runtime_enabled": None,
            "latest_preflight_operationally_ready": None,
            "latest_cycle_artifact_validated": None,
            "latest_preflight_artifact_validated": None,
            "latest_preflight_blockers": [],
            "latest_manifest_path": None,
            "latest_preflight_artifact_path": None,
            "latest_cycle_artifact_path": None,
            "latest_loaded_cycle_id": latest_loaded_cycle_id,
            "cycle_ids_without_canary_evidence_manifest": cycle_ids_without_manifest,
            "manifest_cycle_ids_without_loaded_cycle_artifact": manifests_without_cycle,
            "latest_manifest_matches_latest_cycle": False,
        }

    latest_cycle_id, latest_path, latest_payload = normalized[-1]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "source": "canary_evidence_manifest_v1",
        "manifest_count": len(normalized),
        "manifest_cycle_ids": [cycle_id for cycle_id, _, _ in normalized],
        "latest_manifest_cycle_id": latest_cycle_id,
        "latest_target_adapter_runtime_enabled": _safe_bool(
            latest_payload.get("target_adapter_runtime_enabled")
        ),
        "latest_preflight_operationally_ready": _safe_bool(
            latest_payload.get("preflight_operationally_ready")
        ),
        "latest_cycle_artifact_validated": _safe_bool(latest_payload.get("cycle_artifact_validated")),
        "latest_preflight_artifact_validated": _safe_bool(
            latest_payload.get("preflight_artifact_validated")
        ),
        "latest_preflight_blockers": list(_string_list(latest_payload.get("preflight_blockers"))),
        "latest_manifest_path": latest_path,
        "latest_preflight_artifact_path": str(latest_payload.get("preflight_artifact_path") or ""),
        "latest_cycle_artifact_path": str(latest_payload.get("cycle_artifact_path") or ""),
        "latest_loaded_cycle_id": latest_loaded_cycle_id,
        "cycle_ids_without_canary_evidence_manifest": cycle_ids_without_manifest,
        "manifest_cycle_ids_without_loaded_cycle_artifact": manifests_without_cycle,
        "latest_manifest_matches_latest_cycle": latest_loaded_cycle_id == latest_cycle_id,
    }


def _diagnostic_readiness_blockers(readiness_blocker_diagnostics: Mapping[str, object]) -> tuple[str, ...]:
    blockers: set[str] = set()
    blockers.update(_string_list(readiness_blocker_diagnostics.get("profitability_live_readiness_blockers")))
    blockers.update(
        _string_list(readiness_blocker_diagnostics.get("window_stability_live_readiness_blockers"))
    )
    return tuple(sorted(blockers))


def _build_action_plan(
    *,
    candidate_live_canary_segments: Sequence[str],
    positive_watch_segments: Sequence[str],
    negative_edge_segments: Sequence[str],
    safety: MonetizationSafetySummary,
    readiness_blocker_diagnostics: Mapping[str, object] | None = None,
) -> dict[str, object]:
    blockers = ["do_not_enable_live_from_report"]
    if safety.live_submit_attempts_in_cycle:
        blockers.append("unexpected_live_submit_attempts_detected")
    if safety.executions_submitted:
        blockers.append("unexpected_executions_submitted_detected")
    if safety.live_allowed:
        blockers.append("unexpected_live_allowed_detected")
    blockers.extend(safety.live_readiness_blockers)
    if readiness_blocker_diagnostics is not None:
        blockers.extend(_diagnostic_readiness_blockers(readiness_blocker_diagnostics))

    if candidate_live_canary_segments:
        next_action = "manual_review_required_before_tiny_canary"
    elif positive_watch_segments:
        next_action = "collect_more_markout_then_recheck_positive_watch"
    elif negative_edge_segments:
        next_action = "prioritize_kill_list_and_search_new_segments"
    else:
        next_action = "continue_observe_only_evidence_collection"

    return {
        "live_canary_allowed": False,
        "blockers": sorted(dict.fromkeys(blockers)),
        "next_action": next_action,
    }


def _horizon_sort_key(horizon: str) -> tuple[float, str]:
    normalized = horizon.strip().lower()
    if not normalized:
        return (math.inf, horizon)
    unit = normalized[-1]
    multiplier = {"m": 60.0, "h": 3600.0, "d": 86400.0}.get(unit)
    if multiplier is not None:
        numeric = _safe_float(normalized[:-1])
        if numeric is not None:
            return (numeric * multiplier, normalized)
    numeric = _safe_float(normalized)
    if numeric is not None:
        return (numeric, normalized)
    return (math.inf, normalized)


def _round6(value: float) -> float:
    return round(value, 6)


def _horizon_lcb(net_mean_bps: float, observed_count: int) -> float | None:
    if observed_count <= 0:
        return None
    stderr = max(_HORIZON_LCB_STDERR_FLOOR_BPS, abs(net_mean_bps) / math.sqrt(observed_count))
    return _round6(net_mean_bps - _HORIZON_LCB_Z_SCORE * stderr)


def _build_horizon_drilldown(row: MonetizationSegmentRollup) -> dict[str, object]:
    observed_horizons = tuple(
        sorted(
            (
                horizon
                for horizon, count in row.latest_markout_observed_count_by_horizon.items()
                if count > 0 and horizon in row.latest_markout_mean_bps_by_horizon
            ),
            key=_horizon_sort_key,
        )
    )
    gross_mean_by_horizon = {
        horizon: row.latest_markout_mean_bps_by_horizon[horizon] for horizon in observed_horizons
    }
    net_mean_by_horizon = {
        horizon: _round6(gross_mean_by_horizon[horizon] - _HORIZON_MARKOUT_COST_BPS)
        for horizon in observed_horizons
    }
    lcb_by_horizon = {
        horizon: lcb
        for horizon in observed_horizons
        if (
            lcb := _horizon_lcb(
                net_mean_by_horizon[horizon],
                row.latest_markout_observed_count_by_horizon[horizon],
            )
        )
        is not None
    }

    best_horizon = None
    best_net_mean = None
    best_observed_count = 0
    if net_mean_by_horizon:
        best_horizon = sorted(
            net_mean_by_horizon,
            key=lambda horizon: (
                -net_mean_by_horizon[horizon],
                _horizon_sort_key(horizon),
            ),
        )[0]
        best_net_mean = net_mean_by_horizon[best_horizon]
        best_observed_count = row.latest_markout_observed_count_by_horizon[best_horizon]

    flags: list[str] = []
    blockers = list(row.latest_gate_failures)
    has_insufficient_sample_gate = any(
        blocker in {"min_resolved_or_markout_samples", "min_shadow_trade_candidates"}
        for blocker in blockers
    )
    has_insufficient_horizon_evidence = row.latest_label == "insufficient_evidence" or has_insufficient_sample_gate
    if not observed_horizons:
        label = "insufficient_horizon_evidence"
        flags.append("insufficient_horizon_evidence")
        blockers.append("insufficient_horizon_evidence")
    elif has_insufficient_horizon_evidence:
        label = "insufficient_horizon_evidence"
        flags.append("insufficient_horizon_evidence")
        blockers.append("insufficient_horizon_evidence")
    elif best_net_mean is None or best_net_mean <= 0:
        label = "deprioritize_or_kill"
        flags.append("no_positive_net_horizon")
        blockers.append("no_positive_net_horizon")
    else:
        best_lcb = lcb_by_horizon.get(best_horizon or "")
        if best_lcb is None or best_lcb <= 0:
            label = "insufficient_horizon_evidence"
            flags.append("lower_confidence_bound_net_markout_not_positive")
            blockers.append("lower_confidence_bound_net_markout_not_positive")
        else:
            best_index = observed_horizons.index(best_horizon) if best_horizon in observed_horizons else 0
            later_decay = any(
                net_mean_by_horizon[horizon] < 0 for horizon in observed_horizons[best_index + 1 :]
            )
            if later_decay:
                label = "short_horizon_watch"
                flags.append("later_horizon_decay")
            else:
                label = "positive_horizon_watch"

    return {
        "segment_id": row.segment_id,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "confidence_method": _HORIZON_DRILLDOWN_CONFIDENCE_METHOD,
        "cost_assumption_bps": _HORIZON_MARKOUT_COST_BPS,
        "best_exit_horizon": best_horizon,
        "best_net_markout_mean_bps": best_net_mean,
        "best_horizon_observed_count": best_observed_count,
        "horizon_edge_label": label,
        "horizon_drilldown_flags": sorted(dict.fromkeys(flags)),
        "canary_blockers": sorted(dict.fromkeys(blockers)),
        "observed_count_by_horizon": {
            horizon: row.latest_markout_observed_count_by_horizon[horizon] for horizon in observed_horizons
        },
        "gross_markout_mean_bps_by_horizon": gross_mean_by_horizon,
        "net_markout_mean_bps_by_horizon": net_mean_by_horizon,
        "lower_confidence_bound_net_markout_bps_by_horizon": lcb_by_horizon,
    }


def _build_horizon_drilldowns(
    segments: Sequence[MonetizationSegmentRollup],
) -> tuple[dict[str, object], ...]:
    drilldowns = [_build_horizon_drilldown(row) for row in segments]
    return tuple(
        sorted(
            drilldowns,
            key=lambda row: (
                _HORIZON_EDGE_LABEL_PRIORITY.get(str(row["horizon_edge_label"]), 99),
                str(row["segment_id"]),
            ),
        )
    )


def _segment_ids_with_horizon_labels(
    drilldowns: Iterable[Mapping[str, object]], labels: set[str]
) -> tuple[str, ...]:
    rows = [
        row
        for row in drilldowns
        if str(row.get("horizon_edge_label", "")) in labels
    ]
    return tuple(
        str(row["segment_id"])
        for row in sorted(
            rows,
            key=lambda row: (
                _HORIZON_EDGE_LABEL_PRIORITY.get(str(row.get("horizon_edge_label")), 99),
                str(row.get("segment_id", "")),
            ),
        )
    )


def _horizon_segment_summary(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "segment_id": str(row.get("segment_id", "")),
        "horizon_edge_label": str(row.get("horizon_edge_label", "")),
        "best_exit_horizon": row.get("best_exit_horizon"),
        "best_net_markout_mean_bps": row.get("best_net_markout_mean_bps"),
        "best_horizon_observed_count": row.get("best_horizon_observed_count"),
        "horizon_drilldown_flags": list(_string_list(row.get("horizon_drilldown_flags"))),
        "canary_blockers": list(_string_list(row.get("canary_blockers"))),
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _horizon_segment_summaries_with_labels(
    drilldowns: Iterable[Mapping[str, object]], labels: set[str]
) -> tuple[dict[str, object], ...]:
    rows = [
        row
        for row in drilldowns
        if str(row.get("horizon_edge_label", "")) in labels
    ]
    return tuple(
        _horizon_segment_summary(row)
        for row in sorted(
            rows,
            key=lambda row: (
                _HORIZON_EDGE_LABEL_PRIORITY.get(str(row.get("horizon_edge_label")), 99),
                str(row.get("segment_id", "")),
            ),
        )
    )


def _report_canary_blockers(
    action_plan: Mapping[str, object], horizon_drilldowns: Iterable[Mapping[str, object]]
) -> tuple[str, ...]:
    blockers: set[str] = set(_string_list(action_plan.get("blockers")))
    for row in horizon_drilldowns:
        blockers.update(_string_list(row.get("canary_blockers")))
    return tuple(sorted(blockers))


def _text(value: object, default: str = "missing") -> str:
    text = str(value).strip() if value is not None else ""
    return text or default


def _optional_text(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"", "missing", "none", "null", "nan"}:
        return ""
    return text


def _first_optional_text(*values: object) -> str:
    for value in values:
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            for item in value:
                if text := _optional_text(item):
                    return text
            continue
        if text := _optional_text(value):
            return text
    return ""


def _sorted_texts(values: Iterable[object]) -> list[str]:
    return sorted(dict.fromkeys(text for value in values if (text := _optional_text(value))))


def _candidate_token_id(row: Mapping[str, object]) -> str:
    return _first_optional_text(
        row.get("token_id"),
        row.get("clob_token_id"),
        row.get("asset_id"),
        row.get("clobTokenId"),
        row.get("clob_token_ids"),
        row.get("clobTokenIds"),
    )


def _candidate_condition_id(row: Mapping[str, object]) -> str:
    return _first_optional_text(row.get("condition_id"), row.get("conditionId"))


def _condition_id_by_token(rows: Iterable[Mapping[str, object]]) -> dict[str, str]:
    conditions_by_token: dict[str, set[str]] = {}
    for row in rows:
        token_id = _candidate_token_id(row)
        condition_id = _candidate_condition_id(row)
        if not token_id or not condition_id:
            continue
        conditions_by_token.setdefault(token_id, set()).add(condition_id)
    return {
        token_id: next(iter(condition_ids))
        for token_id, condition_ids in conditions_by_token.items()
        if len(condition_ids) == 1
    }


def _segment_id_for_family(family: str) -> str:
    return family if family.startswith("family:") else f"family:{family}"


def _price_bucket(value: object) -> str:
    price = _safe_float(value)
    if price is None:
        return "missing"
    if price < 0.30:
        return "low_0_30"
    if price <= 0.70:
        return "mid_30_70"
    return "high_70_100"


def _spread_bucket(value: object) -> str:
    spread = _safe_float(value)
    if spread is None:
        return "missing"
    if spread <= 25.0:
        return "0_25bps"
    if spread <= 50.0:
        return "25_50bps"
    if spread <= 100.0:
        return "50_100bps"
    return "100_plusbps"


def _mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return value
    return {}


def _as_sequence(value: object) -> tuple[object, ...]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return tuple(value)
    return ()


def _positive_count_tokens(values: Mapping[str, object]) -> str:
    tokens = [
        f"{key}={count}"
        for key, raw_count in sorted(values.items())
        if (count := _safe_int(raw_count)) > 0
    ]
    return ", ".join(tokens) or "none"


def _list_tokens(values: object) -> str:
    tokens = [str(value).strip() for value in _as_sequence(values) if str(value).strip()]
    return ", ".join(tokens) or "none"


def _phase3_ev_top_blocker_tokens(values: object) -> str:
    tokens: list[str] = []
    for raw_row in _as_sequence(values):
        row = _mapping(raw_row)
        blocker = str(row.get("blocker", "")).strip()
        group = str(row.get("group", "other")).strip() or "other"
        count = _safe_int(row.get("family_count"))
        if blocker and count > 0:
            tokens.append(f"{group}:{blocker}={count}")
    return ", ".join(tokens) or "none"


def _phase3_ev_evidence_gap_matrix_tokens(values: object, *, limit: int) -> str:
    tokens: list[str] = []
    for raw_row in _as_sequence(values)[:limit]:
        row = _mapping(raw_row)
        family = str(row.get("family", "")).strip() or "unknown"
        status = str(row.get("reviewer_status", "blocked_before_review")).strip() or "blocked_before_review"
        missing = tuple(
            str(value).strip()
            for value in _as_sequence(row.get("missing_evidence"))
            if str(value).strip()
        )
        if missing:
            tokens.append(f"{family} {status} missing={','.join(missing)}")
    if not tokens:
        return "none"
    return "; ".join(tokens) + "; repair before advisory EV review"


def _phase3_ev_wording_guardrail_tokens() -> str:
    return (
        "no policy/live/promotion/CLOB authorization from this report; "
        "positive EV-like signals require complete advisory evidence chain before review"
    )


def _phase3_ev_review_scope_tokens(value: object) -> str:
    scope = _mapping(value)
    advisory_only = scope.get("advisory_only") is True
    not_for_runtime_policy = scope.get("not_for_runtime_policy") is True
    human_review_clause = (
        "human review required before any policy change"
        if scope.get("human_review_required_before_policy_change") is True
        else "human review requirement missing"
    )
    return (
        f"advisory_only={str(advisory_only).lower()}; "
        f"not_for_runtime_policy={str(not_for_runtime_policy).lower()}; "
        f"{human_review_clause}; "
        f"promotion_authorized={str(scope.get('promotion_authorized') is True).lower()}; "
        f"live_execution_authorized={str(scope.get('live_execution_authorized') is True).lower()}; "
        f"clob_submission_authorized={str(scope.get('clob_submission_authorized') is True).lower()}; "
        f"clob_cancellation_authorized={str(scope.get('clob_cancellation_authorized') is True).lower()}"
    )


def _ordered_horizon_items(values: Mapping[str, object]) -> tuple[tuple[str, float], ...]:
    parsed: dict[str, float] = {}
    for horizon, raw in values.items():
        numeric = _safe_float(raw)
        if numeric is not None:
            parsed[str(horizon)] = numeric
    ordered_horizons = [horizon for horizon in _SHADOW_OUTCOME_HORIZON_ORDER if horizon in parsed]
    ordered_horizons.extend(sorted(horizon for horizon in parsed if horizon not in set(_SHADOW_OUTCOME_HORIZON_ORDER)))
    return tuple((horizon, parsed[horizon]) for horizon in ordered_horizons)


def _shadow_outcome_row_values(
    row: Mapping[str, object], ev_diagnostics: Mapping[str, object]
) -> tuple[dict[str, float], dict[str, float], dict[str, bool]]:
    diagnostics = _mapping(row.get("shadow_outcome_ev_diagnostics"))
    raw_markouts = diagnostics.get("markout_bps_by_horizon")
    if not isinstance(raw_markouts, Mapping):
        raw_markouts = row.get("markout_mean_bps_by_horizon")
    markouts = {horizon: value for horizon, value in _ordered_horizon_items(_mapping(raw_markouts))}
    if not markouts:
        return {}, {}, {}

    raw_nets = diagnostics.get("net_markout_after_entry_cost_bps_by_horizon")
    nets = {horizon: value for horizon, value in _ordered_horizon_items(_mapping(raw_nets))}
    if not nets:
        entry_cost_bps = _safe_float(diagnostics.get("entry_cost_bps"))
        if entry_cost_bps is None:
            entry_cost_bps = _safe_float(ev_diagnostics.get("spread_cost_probability_bps")) or 0.0
        nets = {horizon: round(markout - max(0.0, entry_cost_bps), 6) for horizon, markout in markouts.items()}
    positives = {horizon: net_value > 0.0 for horizon, net_value in nets.items()}
    return markouts, nets, positives


def _shadow_outcome_proxy_label(*, observed_count_by_horizon: Mapping[str, int], mean_net_by_horizon: Mapping[str, float]) -> str:
    if not observed_count_by_horizon:
        return "missing_shadow_markout_proxy"
    if any(value > 0.0 for value in mean_net_by_horizon.values()):
        return "positive_shadow_markout_proxy"
    if all(value <= 0.0 for value in mean_net_by_horizon.values()):
        return "negative_shadow_markout_proxy"
    return "mixed_shadow_markout_proxy"


def _candidate_distribution_row_identity(
    row: Mapping[str, object],
    *,
    artifact_cycle_id: object,
) -> tuple[object, ...]:
    cycle_id = str(row.get("cycle_id", artifact_cycle_id)).strip() or str(artifact_cycle_id).strip()
    candidate_key = str(row.get("candidate_key", "")).strip()
    source_type = str(row.get("source_type", row.get("candidate_distribution_source", ""))).strip()
    granularity = str(row.get("monetization_granularity", "")).strip()
    if candidate_key:
        return ("candidate_key", cycle_id, candidate_key, source_type, granularity)
    return (
        "fallback",
        cycle_id,
        str(row.get("family", "")).strip(),
        str(row.get("market_id", "")).strip(),
        str(row.get("token_id", "")).strip(),
        str(row.get("trade_side", "")).strip(),
        source_type,
        granularity,
    )


def _strategy_family_contract_rows(cycles: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, object], ...]:
    rows: list[Mapping[str, object]] = []
    seen_families: set[str] = set()
    for payload in cycles:
        for key in ("phase3_strategy_family_contract_rows", "strategy_family_contract_rows"):
            raw_rows = payload.get(key, [])
            if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
                continue
            for raw_row in raw_rows:
                if not isinstance(raw_row, Mapping):
                    continue
                family = str(raw_row.get("family") or raw_row.get("family_id") or "").strip()
                if not family or family in seen_families:
                    continue
                seen_families.add(family)
                rows.append(raw_row)
    return tuple(rows)


def _candidate_evidence_rows(cycles: Sequence[Mapping[str, Any]]) -> tuple[Mapping[str, object], ...]:
    rows: list[Mapping[str, object]] = []
    seen_distribution_rows: set[tuple[object, ...]] = set()

    def append_candidate_evidence(raw_rows: object) -> None:
        if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
            return
        rows.extend(row for row in raw_rows if isinstance(row, Mapping))

    def append_distribution_rows(raw_rows: object, *, artifact_cycle_id: object) -> None:
        if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes)):
            return
        for row in raw_rows:
            if not isinstance(row, Mapping):
                continue
            if not (_safe_bool(row.get("advisory_only")) and _safe_bool(row.get("not_for_runtime_policy"))):
                continue
            identity = _candidate_distribution_row_identity(row, artifact_cycle_id=artifact_cycle_id)
            if identity in seen_distribution_rows:
                continue
            seen_distribution_rows.add(identity)
            rows.append(row)

    for payload in cycles:
        artifact_cycle_id = payload.get("cycle_id", "")
        append_candidate_evidence(payload.get("candidate_evidence", []))
        distribution_is_advisory = _safe_bool(payload.get("monetization_candidate_distribution_advisory_only", False))
        distribution_not_for_policy = _safe_bool(
            payload.get("monetization_candidate_distribution_not_for_runtime_policy", False)
        )
        if distribution_is_advisory and distribution_not_for_policy:
            append_distribution_rows(
                payload.get("monetization_candidate_distribution_rows", []),
                artifact_cycle_id=artifact_cycle_id,
            )
    return tuple(rows)


def _first_numeric_value(row: Mapping[str, object], keys: Sequence[str]) -> float | None:
    for key in keys:
        numeric = _safe_float(row.get(key))
        if numeric is not None:
            return max(0.0, numeric)
    return None


def _fill_capacity_notional(row: Mapping[str, object], side: str) -> float | None:
    side_depth_key = "ask_depth_notional" if side == "buy" else "bid_depth_notional" if side == "sell" else ""
    keys = ["capacity_notional", "available_depth_notional", "depth_capacity_notional"]
    if side_depth_key:
        keys.append(side_depth_key)
    keys.append("book_depth_notional")
    return _first_numeric_value(row, keys)


def _fill_capacity_metrics(row: Mapping[str, object], side: str) -> dict[str, object] | None:
    requested = _first_numeric_value(row, ("requested_notional", "target_notional", "structural_pair_target_notional"))
    executable = _first_numeric_value(
        row,
        ("executable_notional", "structural_pair_executable_notional", "filled_notional"),
    )
    capacity = _fill_capacity_notional(row, side)
    spread = _first_numeric_value(row, ("spread_bps", "effective_spread_bps", "structural_pair_effective_spread_bps"))
    if spread is None:
        diagnostics = _mapping(row.get("expected_value_diagnostics"))
        spread = _first_numeric_value(diagnostics, ("spread_cost_probability_bps",))
    if requested is None or requested <= 0.0 or executable is None or capacity is None:
        return None

    fill_ratio = executable / requested
    depth_utilization = requested / capacity if capacity > 0.0 else math.inf
    blockers: list[str] = []
    if fill_ratio < _FILL_CAPACITY_MIN_EXECUTABLE_FILL_RATIO:
        blockers.append("insufficient_executable_fill_ratio")
    if not math.isfinite(depth_utilization) or depth_utilization > _FILL_CAPACITY_MAX_DEPTH_UTILIZATION:
        blockers.append("high_depth_utilization")
    if spread is not None and spread > _FILL_CAPACITY_MAX_SPREAD_BPS:
        blockers.append("wide_spread")
    return {
        "requested_notional": requested,
        "executable_notional": executable,
        "capacity_notional": capacity,
        "executable_fill_ratio": fill_ratio,
        "depth_utilization": depth_utilization,
        "spread_bps": spread,
        "blockers": tuple(blockers),
    }


def _build_subsegment_drilldowns(
    cycles: Sequence[Mapping[str, Any]], *, limit: int | None = _SUBSEGMENT_DRILLDOWN_LIMIT
) -> tuple[dict[str, object], ...]:
    grouped: dict[tuple[str, str, str, str, str, str], dict[str, object]] = {}
    candidate_rows = tuple(_candidate_evidence_rows(cycles))
    condition_id_by_token = _condition_id_by_token(candidate_rows)
    for row in candidate_rows:
        family = _text(row.get("family"))
        side = _text(row.get("trade_side")).lower()
        source = _text(row.get("source_type")).lower()
        ev_diagnostics = _mapping(row.get("expected_value_diagnostics"))
        ev_input_diagnostics = _mapping(row.get("expected_value_input_diagnostics"))
        price_value = row.get("reference_price")
        if price_value is None:
            price_value = ev_diagnostics.get("price")
        if price_value is None:
            price_value = ev_diagnostics.get("reference_price")
        price_bucket = _price_bucket(price_value)
        spread_bucket = _spread_bucket(ev_diagnostics.get("spread_cost_probability_bps"))
        segment_id = _segment_id_for_family(family)
        subsegment_id = (
            f"{segment_id}|side:{side}|source:{source}|price:{price_bucket}|spread:{spread_bucket}"
        )
        key = (segment_id, subsegment_id, side, source, price_bucket, spread_bucket)
        bucket = grouped.setdefault(
            key,
            {
                "segment_id": segment_id,
                "subsegment_id": subsegment_id,
                "side": side,
                "source_type": source,
                "price_bucket": price_bucket,
                "spread_bucket": spread_bucket,
                "candidate_count": 0,
                "probability_available_count": 0,
                "missing_probability_count": 0,
                "positive_ev_count": 0,
                "economics_evidence_complete_count": 0,
                "missing_economics_evidence_count": 0,
                "after_cost_ev_available_count": 0,
                "_after_cost_total_probability_cost_sum_bps": 0.0,
                "_after_cost_probability_margin_sum_bps": 0.0,
                "_after_cost_break_even_probability_sum": 0.0,
                "fill_input_available_count": 0,
                "fill_input_missing_count": 0,
                "weak_liquidity_count": 0,
                "fill_capacity_blocker_counts": Counter(),
                "_fill_requested_notional_sum": 0.0,
                "_fill_executable_notional_sum": 0.0,
                "_fill_capacity_notional_sum": 0.0,
                "_fill_executable_fill_ratio_sum": 0.0,
                "_fill_depth_utilization_sum": 0.0,
                "_fill_spread_bps_sum": 0.0,
                "_fill_spread_bps_count": 0,
                "decision_counts": Counter(),
                "promotion_block_reason_counts": Counter(),
                "validation_overlay_reason_counts": Counter(),
                "_shadow_outcome_observed_count_by_horizon": Counter(),
                "_shadow_outcome_positive_count_by_horizon": Counter(),
                "_shadow_outcome_markout_sum_bps_by_horizon": {},
                "_shadow_outcome_net_sum_bps_by_horizon": {},
                "_token_ids": set(),
                "_condition_ids": set(),
                "token_id_available_count": 0,
                "token_id_missing_count": 0,
                "condition_id_available_count": 0,
                "condition_id_missing_count": 0,
                "condition_id_inferred_from_token_count": 0,
                "monetization_granularity": "candidate_distribution_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            },
        )
        bucket["candidate_count"] = _safe_int(bucket["candidate_count"]) + 1
        if _safe_bool(ev_input_diagnostics.get("probability_available")):
            bucket["probability_available_count"] = _safe_int(bucket["probability_available_count"]) + 1
        else:
            bucket["missing_probability_count"] = _safe_int(bucket["missing_probability_count"]) + 1
        token_id = _candidate_token_id(row)
        token_ids = bucket.get("_token_ids")
        if token_id:
            bucket["token_id_available_count"] = _safe_int(bucket["token_id_available_count"]) + 1
            if isinstance(token_ids, set):
                token_ids.add(token_id)
        else:
            bucket["token_id_missing_count"] = _safe_int(bucket["token_id_missing_count"]) + 1
        condition_id = _candidate_condition_id(row)
        condition_inferred_from_token = False
        if not condition_id and token_id:
            condition_id = condition_id_by_token.get(token_id, "")
            condition_inferred_from_token = bool(condition_id)
        condition_ids = bucket.get("_condition_ids")
        if condition_id:
            bucket["condition_id_available_count"] = _safe_int(bucket["condition_id_available_count"]) + 1
            if condition_inferred_from_token:
                bucket["condition_id_inferred_from_token_count"] = (
                    _safe_int(bucket["condition_id_inferred_from_token_count"]) + 1
                )
            if isinstance(condition_ids, set):
                condition_ids.add(condition_id)
        else:
            bucket["condition_id_missing_count"] = _safe_int(bucket["condition_id_missing_count"]) + 1
        economics_evidence_complete = ev_diagnostics.get("economics_evidence_complete") is True
        if economics_evidence_complete:
            bucket["economics_evidence_complete_count"] = _safe_int(bucket.get("economics_evidence_complete_count")) + 1
        else:
            bucket["missing_economics_evidence_count"] = _safe_int(bucket.get("missing_economics_evidence_count")) + 1
        if economics_evidence_complete and _safe_bool(ev_diagnostics.get("positive_after_cost")):
            bucket["positive_ev_count"] = _safe_int(bucket.get("positive_ev_count")) + 1
        total_probability_cost = _safe_float(ev_diagnostics.get("total_probability_cost_bps"))
        probability_margin = _safe_float(ev_diagnostics.get("probability_margin_bps"))
        break_even_probability = _safe_float(ev_diagnostics.get("break_even_probability"))
        if (
            total_probability_cost is not None
            and probability_margin is not None
            and break_even_probability is not None
            and economics_evidence_complete
        ):
            bucket["after_cost_ev_available_count"] = _safe_int(bucket.get("after_cost_ev_available_count")) + 1
            bucket["_after_cost_total_probability_cost_sum_bps"] = (
                _safe_float(bucket.get("_after_cost_total_probability_cost_sum_bps")) or 0.0
            ) + total_probability_cost
            bucket["_after_cost_probability_margin_sum_bps"] = (
                _safe_float(bucket.get("_after_cost_probability_margin_sum_bps")) or 0.0
            ) + probability_margin
            bucket["_after_cost_break_even_probability_sum"] = (
                _safe_float(bucket.get("_after_cost_break_even_probability_sum")) or 0.0
            ) + break_even_probability
        fill_metrics = _fill_capacity_metrics(row, side)
        if fill_metrics is None:
            bucket["fill_input_missing_count"] = _safe_int(bucket.get("fill_input_missing_count")) + 1
        else:
            bucket["fill_input_available_count"] = _safe_int(bucket.get("fill_input_available_count")) + 1
            bucket["_fill_requested_notional_sum"] = (
                _safe_float(bucket.get("_fill_requested_notional_sum")) or 0.0
            ) + float(fill_metrics["requested_notional"])
            bucket["_fill_executable_notional_sum"] = (
                _safe_float(bucket.get("_fill_executable_notional_sum")) or 0.0
            ) + float(fill_metrics["executable_notional"])
            bucket["_fill_capacity_notional_sum"] = (
                _safe_float(bucket.get("_fill_capacity_notional_sum")) or 0.0
            ) + float(fill_metrics["capacity_notional"])
            bucket["_fill_executable_fill_ratio_sum"] = (
                _safe_float(bucket.get("_fill_executable_fill_ratio_sum")) or 0.0
            ) + float(fill_metrics["executable_fill_ratio"])
            depth_utilization = float(fill_metrics["depth_utilization"])
            if math.isfinite(depth_utilization):
                bucket["_fill_depth_utilization_sum"] = (
                    _safe_float(bucket.get("_fill_depth_utilization_sum")) or 0.0
                ) + depth_utilization
            spread_bps = fill_metrics.get("spread_bps")
            if spread_bps is not None:
                bucket["_fill_spread_bps_sum"] = (_safe_float(bucket.get("_fill_spread_bps_sum")) or 0.0) + float(
                    spread_bps
                )
                bucket["_fill_spread_bps_count"] = _safe_int(bucket.get("_fill_spread_bps_count")) + 1
            blockers = _string_list(fill_metrics.get("blockers"))
            if blockers:
                bucket["weak_liquidity_count"] = _safe_int(bucket.get("weak_liquidity_count")) + 1
                blocker_counter = bucket.get("fill_capacity_blocker_counts")
                if isinstance(blocker_counter, Counter):
                    blocker_counter.update(blockers)
        decision_counter = bucket["decision_counts"]
        if isinstance(decision_counter, Counter):
            decision_counter[_text(row.get("decision"))] += 1
        promotion_counter = bucket["promotion_block_reason_counts"]
        if isinstance(promotion_counter, Counter):
            promotion_counter.update(_string_list(row.get("promotion_block_reasons")))
        validation_counter = bucket["validation_overlay_reason_counts"]
        if isinstance(validation_counter, Counter):
            validation_counter.update(_string_list(row.get("validation_overlay_reasons")))
        markouts, net_markouts, positives = _shadow_outcome_row_values(row, ev_diagnostics)
        observed_counter = bucket["_shadow_outcome_observed_count_by_horizon"]
        positive_counter = bucket["_shadow_outcome_positive_count_by_horizon"]
        markout_sum_by_horizon = bucket["_shadow_outcome_markout_sum_bps_by_horizon"]
        net_sum_by_horizon = bucket["_shadow_outcome_net_sum_bps_by_horizon"]
        if isinstance(observed_counter, Counter) and isinstance(positive_counter, Counter):
            for horizon, markout_bps in markouts.items():
                observed_counter[horizon] += 1
                if isinstance(markout_sum_by_horizon, dict):
                    markout_sum_by_horizon[horizon] = _safe_float(markout_sum_by_horizon.get(horizon)) or 0.0
                    markout_sum_by_horizon[horizon] += markout_bps
                if horizon in net_markouts and isinstance(net_sum_by_horizon, dict):
                    net_sum_by_horizon[horizon] = _safe_float(net_sum_by_horizon.get(horizon)) or 0.0
                    net_sum_by_horizon[horizon] += net_markouts[horizon]
                if positives.get(horizon):
                    positive_counter[horizon] += 1

    drilldowns: list[dict[str, object]] = []
    for bucket in grouped.values():
        row = dict(bucket)
        for key in (
            "decision_counts",
            "promotion_block_reason_counts",
            "validation_overlay_reason_counts",
        ):
            counter = row[key]
            row[key] = _sorted_counter(counter) if isinstance(counter, Counter) else {}

        observed_counter = row.pop("_shadow_outcome_observed_count_by_horizon", Counter())
        positive_counter = row.pop("_shadow_outcome_positive_count_by_horizon", Counter())
        markout_sums = row.pop("_shadow_outcome_markout_sum_bps_by_horizon", {})
        net_sums = row.pop("_shadow_outcome_net_sum_bps_by_horizon", {})
        after_cost_count = _safe_int(row.get("after_cost_ev_available_count"))
        after_cost_total_cost_sum = _safe_float(row.pop("_after_cost_total_probability_cost_sum_bps", 0.0)) or 0.0
        after_cost_probability_margin_sum = _safe_float(row.pop("_after_cost_probability_margin_sum_bps", 0.0)) or 0.0
        after_cost_break_even_sum = _safe_float(row.pop("_after_cost_break_even_probability_sum", 0.0)) or 0.0
        fill_available_count = _safe_int(row.get("fill_input_available_count"))
        fill_blocker_counter = row.pop("fill_capacity_blocker_counts", Counter())
        fill_requested_sum = _safe_float(row.pop("_fill_requested_notional_sum", 0.0)) or 0.0
        fill_executable_sum = _safe_float(row.pop("_fill_executable_notional_sum", 0.0)) or 0.0
        fill_capacity_sum = _safe_float(row.pop("_fill_capacity_notional_sum", 0.0)) or 0.0
        fill_ratio_sum = _safe_float(row.pop("_fill_executable_fill_ratio_sum", 0.0)) or 0.0
        fill_depth_utilization_sum = _safe_float(row.pop("_fill_depth_utilization_sum", 0.0)) or 0.0
        fill_spread_sum = _safe_float(row.pop("_fill_spread_bps_sum", 0.0)) or 0.0
        fill_spread_count = _safe_int(row.pop("_fill_spread_bps_count", 0))
        token_ids = _sorted_texts(row.pop("_token_ids", set()))
        condition_ids = _sorted_texts(row.pop("_condition_ids", set()))
        observed_counts = _sorted_counter(observed_counter) if isinstance(observed_counter, Counter) else {}
        positive_counts = _sorted_counter(positive_counter) if isinstance(positive_counter, Counter) else {}
        mean_markouts: dict[str, float] = {}
        mean_nets: dict[str, float] = {}
        positive_rates: dict[str, float] = {}
        if isinstance(markout_sums, Mapping) and isinstance(net_sums, Mapping):
            for horizon in _SHADOW_OUTCOME_HORIZON_ORDER + tuple(sorted(set(observed_counts) - set(_SHADOW_OUTCOME_HORIZON_ORDER))):
                count = observed_counts.get(horizon, 0)
                if count <= 0:
                    continue
                markout_sum = _safe_float(markout_sums.get(horizon))
                net_sum = _safe_float(net_sums.get(horizon))
                if markout_sum is not None:
                    mean_markouts[horizon] = round(markout_sum / count, 6)
                if net_sum is not None:
                    mean_nets[horizon] = round(net_sum / count, 6)
                positive_rates[horizon] = round(positive_counts.get(horizon, 0) / count, 6)
        best_horizon = max(mean_nets, key=lambda horizon: mean_nets[horizon]) if mean_nets else None
        missing_requirements: list[str] = []
        if _safe_int(row.get("token_id_missing_count")) > 0 or not token_ids:
            missing_requirements.append("token_id_asset_id")
        if _safe_int(row.get("condition_id_missing_count")) > 0 or not condition_ids:
            missing_requirements.append("condition_id")
        if not token_ids and not condition_ids:
            readiness_label = "missing_token_and_condition"
        elif not token_ids:
            readiness_label = "missing_token_id_asset_id"
        elif not condition_ids:
            readiness_label = "missing_condition_id"
        elif missing_requirements:
            readiness_label = "partial_identifier_coverage"
        else:
            readiness_label = "token_and_condition_ready"
        price_history_batch_request_count = (
            math.ceil(len(token_ids) / _POLYMARKET_PRICE_HISTORY_MAX_BATCH_SIZE) if token_ids else 0
        )
        row.update(
            {
                "price_history_token_ids": token_ids,
                "book_token_ids": token_ids,
                "trade_condition_ids": condition_ids,
                "clob_market_condition_ids": condition_ids,
                "probability_feature_source": _POLYMARKET_PROBABILITY_FEATURE_SOURCE,
                "probability_feature_input_coverage": {
                    "token_id_available_count": _safe_int(row.get("token_id_available_count")),
                    "token_id_missing_count": _safe_int(row.get("token_id_missing_count")),
                    "condition_id_available_count": _safe_int(row.get("condition_id_available_count")),
                    "condition_id_missing_count": _safe_int(row.get("condition_id_missing_count")),
                    "condition_id_inferred_from_token_count": _safe_int(
                        row.get("condition_id_inferred_from_token_count")
                    ),
                    "candidate_count": _safe_int(row.get("candidate_count")),
                    "price_history_batch_request_count": price_history_batch_request_count,
                    "max_price_history_batch_size": _POLYMARKET_PRICE_HISTORY_MAX_BATCH_SIZE,
                    "readiness_label": readiness_label,
                },
                "after_cost_ev_available_count": after_cost_count,
                "after_cost_ev_mean_total_probability_cost_bps": (
                    round(after_cost_total_cost_sum / after_cost_count, 6) if after_cost_count > 0 else None
                ),
                "after_cost_ev_mean_probability_margin_bps": (
                    round(after_cost_probability_margin_sum / after_cost_count, 6) if after_cost_count > 0 else None
                ),
                "after_cost_ev_mean_break_even_probability": (
                    round(after_cost_break_even_sum / after_cost_count, 8) if after_cost_count > 0 else None
                ),
                "after_cost_ev_basis": "probability_margin_after_fee_spread_and_adverse_selection_allowance",
                "after_cost_ev_not_for_runtime_policy": True,
                "fill_capacity_requested_notional_mean": (
                    round(fill_requested_sum / fill_available_count, 6) if fill_available_count > 0 else None
                ),
                "fill_capacity_executable_notional_mean": (
                    round(fill_executable_sum / fill_available_count, 6) if fill_available_count > 0 else None
                ),
                "fill_capacity_notional_mean": (
                    round(fill_capacity_sum / fill_available_count, 6) if fill_available_count > 0 else None
                ),
                "fill_capacity_executable_fill_ratio_mean": (
                    round(fill_ratio_sum / fill_available_count, 6) if fill_available_count > 0 else None
                ),
                "fill_capacity_depth_utilization_mean": (
                    round(fill_depth_utilization_sum / fill_available_count, 6) if fill_available_count > 0 else None
                ),
                "fill_capacity_spread_bps_mean": (
                    round(fill_spread_sum / fill_spread_count, 6) if fill_spread_count > 0 else None
                ),
                "fill_capacity_weak_liquidity_rate": (
                    round(_safe_int(row.get("weak_liquidity_count")) / fill_available_count, 6)
                    if fill_available_count > 0
                    else None
                ),
                "fill_capacity_blocker_counts": (
                    _sorted_counter(fill_blocker_counter) if isinstance(fill_blocker_counter, Counter) else {}
                ),
                "fill_capacity_basis": "requested_vs_executable_notional_depth_utilization_and_spread",
                "fill_capacity_advisory_only": True,
                "fill_capacity_not_for_runtime_policy": True,
                "probability_feature_missing_requirements": missing_requirements,
                "probability_feature_endpoint_sequence": list(_POLYMARKET_PROBABILITY_FEATURE_ENDPOINT_SEQUENCE),
                "shadow_outcome_ev_proxy_available": bool(observed_counts),
                "shadow_outcome_ev_proxy_label": _shadow_outcome_proxy_label(
                    observed_count_by_horizon=observed_counts,
                    mean_net_by_horizon=mean_nets,
                ),
                "shadow_outcome_observed_count_by_horizon": observed_counts,
                "shadow_outcome_mean_markout_bps_by_horizon": mean_markouts,
                "shadow_outcome_mean_net_markout_bps_by_horizon": mean_nets,
                "shadow_outcome_positive_count_by_horizon": positive_counts,
                "shadow_outcome_positive_rate_by_horizon": positive_rates,
                "best_shadow_outcome_horizon": best_horizon,
                "best_shadow_outcome_net_markout_bps": mean_nets.get(best_horizon) if best_horizon else None,
                "best_shadow_outcome_positive_rate": positive_rates.get(best_horizon) if best_horizon else None,
                "shadow_outcome_ev_proxy_basis": "observed_shadow_markout_minus_entry_cost",
                "shadow_outcome_ev_proxy_not_for_runtime_policy": True,
            }
        )
        drilldowns.append(row)

    sorted_drilldowns = tuple(
        sorted(
            drilldowns,
            key=lambda row: (
                -_safe_int(row.get("candidate_count")),
                str(row.get("segment_id", "")),
                str(row.get("subsegment_id", "")),
            ),
        )
    )
    if limit is None:
        return sorted_drilldowns
    return sorted_drilldowns[:limit]


def _priority_sort_key(row: Mapping[str, object]) -> tuple[int, float, int, str]:
    priority_tier = str(row.get("priority_tier", ""))
    best_net = _safe_float(row.get("best_net_markout_mean_bps"))
    evidence_count = _safe_int(row.get("evidence_count"))
    return (
        _MONETIZATION_PRIORITY_ORDER.get(priority_tier, 99),
        -(best_net if best_net is not None else -math.inf),
        -evidence_count,
        str(row.get("segment_id", "")),
    )


def _build_monetization_priority_matrix(
    horizon_drilldowns: Iterable[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    matrix: list[dict[str, object]] = []
    for row in horizon_drilldowns:
        horizon_label = str(row.get("horizon_edge_label", ""))
        priority = _MONETIZATION_PRIORITY_BY_HORIZON_LABEL.get(horizon_label)
        if priority is None:
            continue
        priority_tier, priority_label, operator_next_step = priority
        if priority_tier == "P3":
            continue
        matrix.append(
            {
                "segment_id": str(row.get("segment_id", "")),
                "priority_tier": priority_tier,
                "priority_label": priority_label,
                "operator_next_step": operator_next_step,
                "horizon_edge_label": horizon_label,
                "best_exit_horizon": row.get("best_exit_horizon"),
                "best_net_markout_mean_bps": row.get("best_net_markout_mean_bps"),
                "evidence_count": _safe_int(row.get("best_horizon_observed_count")),
                "rationale_flags": list(_string_list(row.get("horizon_drilldown_flags"))),
                "canary_blockers": list(_string_list(row.get("canary_blockers"))),
                "ranking_basis": "horizon_edge_then_net_markout_evidence",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(sorted(matrix, key=_priority_sort_key))


def _build_low_priority_sink_segments(
    horizon_drilldowns: Iterable[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    sink: list[dict[str, object]] = []
    for row in horizon_drilldowns:
        horizon_label = str(row.get("horizon_edge_label", ""))
        priority = _MONETIZATION_PRIORITY_BY_HORIZON_LABEL.get(horizon_label)
        if priority is None:
            continue
        priority_tier, priority_label, operator_next_step = priority
        if priority_tier != "P3":
            continue
        sink.append(
            {
                "segment_id": str(row.get("segment_id", "")),
                "priority_tier": priority_tier,
                "priority_label": priority_label,
                "sink_label": "low_priority_negative_edge_sink",
                "collection_policy": "suppress_from_focus_evidence_collection",
                "operator_next_step": operator_next_step,
                "horizon_edge_label": horizon_label,
                "best_exit_horizon": row.get("best_exit_horizon"),
                "best_net_markout_mean_bps": row.get("best_net_markout_mean_bps"),
                "evidence_count": _safe_int(row.get("best_horizon_observed_count")),
                "rationale_flags": list(_string_list(row.get("horizon_drilldown_flags"))),
                "canary_blockers": list(_string_list(row.get("canary_blockers"))),
                "ranking_basis": "negative_horizon_edge_low_priority_sink",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(sorted(sink, key=_priority_sort_key))


def _build_out_of_sample_stability(
    cycles: Sequence[Mapping[str, Any]],
    horizon_drilldowns: Iterable[Mapping[str, object]],
    *,
    min_material_windows: int = 3,
) -> tuple[dict[str, object], ...]:
    prioritized = tuple(
        row
        for row in horizon_drilldowns
        if str(row.get("horizon_edge_label", "")) in {"positive_horizon_watch", "short_horizon_watch"}
        and _optional_text(row.get("segment_id"))
        and _optional_text(row.get("best_exit_horizon"))
    )
    rows: list[dict[str, object]] = []
    for priority_row in prioritized:
        segment_id = _optional_text(priority_row.get("segment_id"))
        horizon = _optional_text(priority_row.get("best_exit_horizon"))
        window_cycle_ids: list[int] = []
        window_net_markout_bps: list[float] = []
        window_observed_counts: list[int] = []
        for index, payload in enumerate(cycles):
            raw_segments = payload.get("monetization_candidate_segments", [])
            if not isinstance(raw_segments, Sequence) or isinstance(raw_segments, (str, bytes)):
                continue
            for raw_segment in raw_segments:
                if not isinstance(raw_segment, Mapping):
                    continue
                if _optional_text(raw_segment.get("segment_id")) != segment_id:
                    continue
                means = _numeric_map(raw_segment.get("markout_mean_bps_by_horizon"))
                counts = _int_map(raw_segment.get("markout_observed_count_by_horizon"))
                observed_count = counts.get(horizon, 0)
                if observed_count <= 0 or horizon not in means:
                    break
                window_cycle_ids.append(_cycle_id(payload, index))
                window_net_markout_bps.append(_round6(means[horizon] - _HORIZON_MARKOUT_COST_BPS))
                window_observed_counts.append(observed_count)
                break

        material_window_count = len(window_net_markout_bps)
        positive_window_count = sum(1 for value in window_net_markout_bps if value > 0)
        windows_not_decaying = (
            material_window_count < 2 or window_net_markout_bps[-1] >= window_net_markout_bps[0]
        )
        blockers: list[str] = []
        if material_window_count < min_material_windows:
            blockers.append("insufficient_material_windows")
        if positive_window_count < material_window_count:
            blockers.append("non_positive_window_detected")
        if not windows_not_decaying:
            blockers.append("decaying_positive_windows")

        if material_window_count < min_material_windows:
            stability_label = "insufficient_window_evidence"
        elif positive_window_count == material_window_count and windows_not_decaying:
            stability_label = "stable_positive"
        elif positive_window_count > 0:
            stability_label = "negative_or_decaying"
        else:
            stability_label = "negative_or_decaying"

        rows.append(
            {
                "segment_id": segment_id,
                "stability_label": stability_label,
                "best_exit_horizon": horizon,
                "window_cycle_ids": window_cycle_ids,
                "window_count": material_window_count,
                "material_window_count": material_window_count,
                "min_material_windows": min_material_windows,
                "window_net_markout_bps": window_net_markout_bps,
                "window_observed_counts": window_observed_counts,
                "positive_window_count": positive_window_count,
                "positive_window_rate": (
                    round(positive_window_count / material_window_count, 6)
                    if material_window_count > 0
                    else None
                ),
                "windows_not_decaying": windows_not_decaying,
                "stability_blockers": tuple(sorted(dict.fromkeys(blockers))),
                "stability_basis": "cycle_segment_best_exit_horizon_net_markout_after_cost_bps",
                "cost_assumption_bps": _HORIZON_MARKOUT_COST_BPS,
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )

    return tuple(
        sorted(
            rows,
            key=lambda row: (
                _STABILITY_LABEL_PRIORITY.get(str(row.get("stability_label", "")), 99),
                str(row.get("segment_id", "")),
            ),
        )
    )


def _build_focused_subsegment_rankings(
    subsegment_drilldowns: Iterable[Mapping[str, object]],
    monetization_priority_matrix: Iterable[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    priority_by_segment = {
        str(row.get("segment_id", "")): row
        for row in monetization_priority_matrix
        if str(row.get("priority_tier", "")) in _FOCUSED_SUBSEGMENT_PARENT_TIERS
    }
    rankings: list[dict[str, object]] = []
    for row in subsegment_drilldowns:
        segment_id = str(row.get("segment_id", ""))
        parent = priority_by_segment.get(segment_id)
        if parent is None:
            continue
        ranking = dict(row)
        ranking.update(
            {
                "parent_priority_tier": str(parent.get("priority_tier", "")),
                "parent_priority_label": str(parent.get("priority_label", "")),
                "ranking_basis": "parent_priority_then_candidate_distribution",
                "ranking_intent": "investigate_first_not_runtime_policy",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
        rankings.append(ranking)

    return tuple(
        sorted(
            rankings,
            key=lambda row: (
                _MONETIZATION_PRIORITY_ORDER.get(str(row.get("parent_priority_tier", "")), 99),
                -_safe_int(row.get("candidate_count")),
                -_safe_int(row.get("positive_ev_count")),
                -_safe_int(row.get("probability_available_count")),
                str(row.get("subsegment_id", "")),
            ),
        )[:_SUBSEGMENT_DRILLDOWN_LIMIT]
    )


def _build_fill_capacity_diagnostics(
    focused_subsegment_rankings: Iterable[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    diagnostics: list[dict[str, object]] = []
    for row in focused_subsegment_rankings:
        candidate_count = _safe_int(row.get("candidate_count"))
        available_count = _safe_int(row.get("fill_input_available_count"))
        missing_count = _safe_int(row.get("fill_input_missing_count"))
        weak_count = _safe_int(row.get("weak_liquidity_count"))
        blocker_counts = _string_counter(row.get("fill_capacity_blocker_counts"))
        blockers = tuple(sorted(blocker_counts))
        if available_count <= 0:
            label = "missing_fill_capacity_inputs"
            blockers = ("missing_fill_capacity_inputs",)
        elif weak_count > 0:
            label = "capacity_constrained"
        else:
            label = "capacity_supported"
        diagnostics.append(
            {
                "segment_id": str(row.get("segment_id", "")),
                "subsegment_id": str(row.get("subsegment_id", "")),
                "parent_priority_tier": str(row.get("parent_priority_tier", "")),
                "parent_priority_label": str(row.get("parent_priority_label", "")),
                "fill_capacity_label": label,
                "candidate_count": candidate_count,
                "fill_input_available_count": available_count,
                "fill_input_missing_count": missing_count,
                "weak_liquidity_count": weak_count,
                "weak_liquidity_rate": (
                    round(weak_count / available_count, 6) if available_count > 0 else None
                ),
                "requested_notional_mean": row.get("fill_capacity_requested_notional_mean"),
                "executable_notional_mean": row.get("fill_capacity_executable_notional_mean"),
                "capacity_notional_mean": row.get("fill_capacity_notional_mean"),
                "executable_fill_ratio_mean": row.get("fill_capacity_executable_fill_ratio_mean"),
                "depth_utilization_mean": row.get("fill_capacity_depth_utilization_mean"),
                "spread_bps_mean": row.get("fill_capacity_spread_bps_mean"),
                "fill_capacity_blockers": list(blockers),
                "fill_capacity_blocker_counts": dict(blocker_counts),
                "min_executable_fill_ratio": _FILL_CAPACITY_MIN_EXECUTABLE_FILL_RATIO,
                "max_depth_utilization": _FILL_CAPACITY_MAX_DEPTH_UTILIZATION,
                "max_spread_bps": _FILL_CAPACITY_MAX_SPREAD_BPS,
                "fill_capacity_basis": "focused_subsegment_requested_vs_executable_depth_and_spread",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(
        sorted(
            diagnostics,
            key=lambda row: (
                {"capacity_constrained": 0, "missing_fill_capacity_inputs": 1, "capacity_supported": 2}.get(
                    str(row.get("fill_capacity_label", "")), 99
                ),
                str(row.get("parent_priority_tier", "")),
                str(row.get("subsegment_id", "")),
            ),
        )
    )


def _build_focused_subsegment_gaps(
    subsegment_drilldowns: Iterable[Mapping[str, object]],
    monetization_priority_matrix: Iterable[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    segments_with_candidate_distribution = {
        str(row.get("segment_id", "")) for row in subsegment_drilldowns if str(row.get("segment_id", ""))
    }
    gaps: list[dict[str, object]] = []
    for row in monetization_priority_matrix:
        priority_tier = str(row.get("priority_tier", ""))
        segment_id = str(row.get("segment_id", ""))
        if priority_tier not in _FOCUSED_SUBSEGMENT_PARENT_TIERS:
            continue
        if not segment_id or segment_id in segments_with_candidate_distribution:
            continue
        gaps.append(
            {
                "segment_id": segment_id,
                "priority_tier": priority_tier,
                "priority_label": str(row.get("priority_label", "")),
                "gap_label": "missing_candidate_distribution_for_priority_segment",
                "operator_next_step": "collect_or_persist_candidate_distribution_for_priority_segment",
                "ranking_basis": "priority_segment_without_candidate_distribution_rows",
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(sorted(gaps, key=_priority_sort_key))


def _focused_probability_gap_count(row: Mapping[str, object]) -> int:
    explicit_gap = _safe_int(row.get("missing_probability_count"), default=-1)
    if explicit_gap >= 0:
        return explicit_gap
    candidate_count = _safe_int(row.get("candidate_count"))
    probability_available = _safe_int(row.get("probability_available_count"))
    return max(0, candidate_count - probability_available)


def _best_shadow_outcome_observed_count(row: Mapping[str, object], best_horizon: object) -> int:
    if best_horizon is None:
        return 0
    observed_by_horizon = _mapping(row.get("shadow_outcome_observed_count_by_horizon"))
    return _safe_int(observed_by_horizon.get(str(best_horizon)))


def _focused_evidence_action(
    *,
    best_shadow_outcome_horizon: object,
    best_shadow_outcome_observed_count: int,
    probability_gap_count: int,
    positive_ev_count: int,
) -> str:
    if not best_shadow_outcome_horizon or best_shadow_outcome_observed_count <= 0:
        return "collect_markout_first"
    if probability_gap_count > 0:
        return "derive_or_attach_explicit_forecast_probability"
    if positive_ev_count <= 0:
        return "verify_positive_ev_after_costs"
    return "ready_for_paper_canary_review"


def _build_focused_subsegment_evidence_plan(
    focused_subsegment_rankings: Iterable[Mapping[str, object]],
) -> tuple[dict[str, object], ...]:
    plan: list[dict[str, object]] = []
    for row in focused_subsegment_rankings:
        best_horizon = row.get("best_shadow_outcome_horizon")
        best_observed_count = _best_shadow_outcome_observed_count(row, best_horizon)
        probability_gap_count = _focused_probability_gap_count(row)
        positive_ev_count = _safe_int(row.get("positive_ev_count"))
        plan.append(
            {
                "subsegment_id": str(row.get("subsegment_id", "")),
                "parent_priority_tier": str(row.get("parent_priority_tier", "")),
                "segment_id": str(row.get("segment_id", "")),
                "evidence_action": _focused_evidence_action(
                    best_shadow_outcome_horizon=best_horizon,
                    best_shadow_outcome_observed_count=best_observed_count,
                    probability_gap_count=probability_gap_count,
                    positive_ev_count=positive_ev_count,
                ),
                "probability_gap_count": probability_gap_count,
                "positive_ev_count": positive_ev_count,
                "best_shadow_outcome_horizon": best_horizon,
                "best_shadow_outcome_net_markout_bps": row.get("best_shadow_outcome_net_markout_bps"),
                "best_shadow_outcome_observed_count": best_observed_count,
                "required_probability_sources": list(_FOCUSED_EVIDENCE_PROBABILITY_SOURCES),
                "polymarket_docs_basis": _POLYMARKET_DOCS_BASIS,
                "polymarket_identifier_requirements": list(_POLYMARKET_IDENTIFIER_REQUIREMENTS),
                "polymarket_market_data_requirements": [
                    dict(requirement) for requirement in _POLYMARKET_FOCUSED_MARKET_DATA_REQUIREMENTS
                ],
                "probability_feature_next_step": (
                    "build_doc_aligned_momentum_probability_features_from_token_history_book_and_trade_flow"
                ),
                "probability_feature_layer_version": 1,
                "probability_feature_layer_advisory_only": True,
                "probability_feature_layer_not_for_runtime_policy": True,
                "probability_feature_source": str(
                    row.get("probability_feature_source", _POLYMARKET_PROBABILITY_FEATURE_SOURCE)
                ),
                "probability_feature_input_coverage": dict(
                    _mapping(row.get("probability_feature_input_coverage"))
                ),
                "price_history_token_ids": list(_string_list(row.get("price_history_token_ids"))),
                "book_token_ids": list(_string_list(row.get("book_token_ids"))),
                "trade_condition_ids": list(_string_list(row.get("trade_condition_ids"))),
                "clob_market_condition_ids": list(_string_list(row.get("clob_market_condition_ids"))),
                "probability_feature_missing_requirements": list(
                    _string_list(row.get("probability_feature_missing_requirements"))
                ),
                "probability_feature_endpoint_sequence": (
                    list(row.get("probability_feature_endpoint_sequence", ()))
                    if isinstance(row.get("probability_feature_endpoint_sequence"), (list, tuple))
                    else []
                ),
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        )
    return tuple(plan)


def _candidate_subsegment_id(row: Mapping[str, object]) -> tuple[str, str, str, str, str, str]:
    family = _text(row.get("family"))
    side = _text(row.get("trade_side")).lower()
    source = _text(row.get("source_type", row.get("candidate_distribution_source"))).lower()
    ev_diagnostics = _mapping(row.get("expected_value_diagnostics"))
    price_value = row.get("reference_price")
    if price_value is None:
        price_value = ev_diagnostics.get("price")
    if price_value is None:
        price_value = ev_diagnostics.get("reference_price")
    price_bucket = _price_bucket(price_value)
    spread_bucket = _spread_bucket(ev_diagnostics.get("spread_cost_probability_bps"))
    segment_id = _segment_id_for_family(family)
    subsegment_id = f"{segment_id}|side:{side}|source:{source}|price:{price_bucket}|spread:{spread_bucket}"
    return segment_id, subsegment_id, side, source, price_bucket, spread_bucket


def _best_row_shadow_outcome(
    row: Mapping[str, object], ev_diagnostics: Mapping[str, object]
) -> tuple[str | None, float | None]:
    _markouts, net_markouts, _positives = _shadow_outcome_row_values(row, ev_diagnostics)
    if not net_markouts:
        return None, None
    horizon = max(net_markouts, key=lambda item: net_markouts[item])
    return horizon, net_markouts[horizon]


def _build_probability_feature_collection_queue(
    cycles: Sequence[Mapping[str, Any]],
    focused_subsegment_rankings: Iterable[Mapping[str, object]],
    *,
    limit: int = 20,
) -> tuple[dict[str, object], ...]:
    focus_by_subsegment = {
        str(row.get("subsegment_id", "")): row
        for row in focused_subsegment_rankings
        if str(row.get("parent_priority_tier", "")) in _FOCUSED_SUBSEGMENT_PARENT_TIERS
    }
    if not focus_by_subsegment:
        return ()

    candidate_rows = tuple(_candidate_evidence_rows(cycles))
    condition_id_by_token = _condition_id_by_token(candidate_rows)
    queue_by_key: dict[tuple[str, str, str], dict[str, object]] = {}
    for row in candidate_rows:
        segment_id, subsegment_id, side, source, price_bucket, spread_bucket = _candidate_subsegment_id(row)
        focus_row = focus_by_subsegment.get(subsegment_id)
        if focus_row is None:
            continue
        ev_diagnostics = _mapping(row.get("expected_value_diagnostics"))
        ev_input_diagnostics = _mapping(row.get("expected_value_input_diagnostics"))
        if _safe_bool(ev_input_diagnostics.get("probability_available")):
            continue
        token_id = _candidate_token_id(row)
        condition_id = _candidate_condition_id(row)
        inferred_condition = False
        if not condition_id and token_id:
            condition_id = condition_id_by_token.get(token_id, "")
            inferred_condition = bool(condition_id)
        if not token_id or not condition_id:
            continue
        best_horizon, best_net = _best_row_shadow_outcome(row, ev_diagnostics)
        if not best_horizon:
            continue
        key = (subsegment_id, token_id, condition_id)
        existing = queue_by_key.get(key)
        if existing is None:
            queue_by_key[key] = {
                "segment_id": segment_id,
                "subsegment_id": subsegment_id,
                "parent_priority_tier": str(focus_row.get("parent_priority_tier", "")),
                "side": side,
                "source_type": source,
                "price_bucket": price_bucket,
                "spread_bucket": spread_bucket,
                "token_id_asset_id": token_id,
                "condition_id": condition_id,
                "condition_id_inferred_from_token": inferred_condition,
                "market_id": _optional_text(row.get("market_id")),
                "collection_action": "collect_doc_aligned_probability_features",
                "probability_gap_count": 1,
                "candidate_count": 1,
                "best_shadow_outcome_horizon": best_horizon,
                "best_shadow_outcome_net_markout_bps": best_net,
                "required_probability_sources": list(_FOCUSED_EVIDENCE_PROBABILITY_SOURCES),
                "polymarket_docs_basis": _POLYMARKET_DOCS_BASIS,
                "probability_feature_source": _POLYMARKET_PROBABILITY_FEATURE_SOURCE,
                "endpoint_sequence": list(_POLYMARKET_PROBABILITY_FEATURE_ENDPOINT_SEQUENCE),
                "price_history_token_id": token_id,
                "book_token_id": token_id,
                "trade_condition_id": condition_id,
                "clob_market_condition_id": condition_id,
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
            continue
        existing["candidate_count"] = _safe_int(existing.get("candidate_count")) + 1
        existing["probability_gap_count"] = _safe_int(existing.get("probability_gap_count")) + 1
        existing_best = _safe_float(existing.get("best_shadow_outcome_net_markout_bps"))
        if best_net is not None and (existing_best is None or best_net > existing_best):
            existing["best_shadow_outcome_horizon"] = best_horizon
            existing["best_shadow_outcome_net_markout_bps"] = best_net
        if not existing.get("market_id"):
            existing["market_id"] = _optional_text(row.get("market_id"))
        existing["condition_id_inferred_from_token"] = bool(
            existing.get("condition_id_inferred_from_token")
        ) or inferred_condition

    return tuple(
        sorted(
            queue_by_key.values(),
            key=lambda row: (
                _MONETIZATION_PRIORITY_ORDER.get(str(row.get("parent_priority_tier", "")), 99),
                -(_safe_float(row.get("best_shadow_outcome_net_markout_bps")) or -math.inf),
                -_safe_int(row.get("candidate_count")),
                str(row.get("subsegment_id", "")),
                str(row.get("token_id_asset_id", "")),
            ),
        )[:limit]
    )


def _diagnostic_readiness_blocker_families(
    readiness_blocker_diagnostics: Mapping[str, object]
) -> tuple[str, ...]:
    families: set[str] = set()
    families.update(
        _string_list(readiness_blocker_diagnostics.get("profitability_live_readiness_blocked_families"))
    )
    families.update(
        _string_list(
            readiness_blocker_diagnostics.get("window_stability_live_readiness_blocked_families")
        )
    )
    return tuple(sorted(families))


def _build_development_status(
    *,
    action_plan: Mapping[str, object],
    monetization_priority_matrix: Sequence[Mapping[str, object]],
    low_priority_sink_segments: Sequence[Mapping[str, object]],
    focused_subsegment_rankings: Sequence[Mapping[str, object]],
    safety: MonetizationSafetySummary,
    readiness_blocker_diagnostics: Mapping[str, object],
    readiness_blocker_resolution_queue: Sequence[Mapping[str, object]],
    target_runtime_gate_diagnostics: Mapping[str, object],
    canary_evidence_manifest_diagnostics: Mapping[str, object],
) -> dict[str, object]:
    primary_focus = tuple(
        row
        for row in monetization_priority_matrix
        if str(row.get("priority_tier", "")) == "P1"
    )
    short_horizon = tuple(
        row
        for row in monetization_priority_matrix
        if str(row.get("priority_tier", "")) == "P2"
    )
    kill_segments = tuple(low_priority_sink_segments)
    focused_top = tuple(focused_subsegment_rankings[:5])

    probability_available = sum(_safe_int(row.get("probability_available_count")) for row in focused_top)
    positive_ev = sum(_safe_int(row.get("positive_ev_count")) for row in focused_top)
    readiness_blockers = _diagnostic_readiness_blockers(readiness_blocker_diagnostics)
    readiness_blocker_families = _diagnostic_readiness_blocker_families(readiness_blocker_diagnostics)
    top_readiness_blocker = readiness_blocker_resolution_queue[0] if readiness_blocker_resolution_queue else {}
    primary_bottlenecks: list[str] = []
    if safety.live_submit_attempts_in_cycle or safety.executions_submitted or safety.live_allowed:
        primary_bottlenecks.append("unexpected_live_activity")
    if not primary_focus:
        primary_bottlenecks.append("no_primary_monetization_focus")
    if focused_top and probability_available == 0:
        primary_bottlenecks.append("focused_subsegments_missing_probability_ev")
    if focused_top and positive_ev == 0:
        primary_bottlenecks.append("focused_subsegments_no_positive_ev")
    if _string_list(action_plan.get("blockers")):
        primary_bottlenecks.append("live_canary_blocked_by_safety_gates")
    if readiness_blocker_families:
        primary_bottlenecks.append("readiness_blockers_prevent_live_canary")
    canary_evidence_manifest_coverage_gap_count = len(
        _int_list(canary_evidence_manifest_diagnostics.get("cycle_ids_without_canary_evidence_manifest"))
    ) + len(
        _int_list(
            canary_evidence_manifest_diagnostics.get(
                "manifest_cycle_ids_without_loaded_cycle_artifact"
            )
        )
    )
    has_canary_evidence_manifests = _safe_int(
        canary_evidence_manifest_diagnostics.get("manifest_count")
    ) > 0
    if has_canary_evidence_manifests and canary_evidence_manifest_coverage_gap_count:
        primary_bottlenecks.append("canary_evidence_manifest_coverage_gap")

    operator_todos = [
        "deepen_probability_and_ev_evidence_for_primary_focus_segments",
        "rank_subsegments_by_markout_probability_and_positive_ev",
    ]
    if readiness_blocker_families:
        operator_todos.append("resolve_readiness_blockers_before_canary_review")
    if has_canary_evidence_manifests and canary_evidence_manifest_coverage_gap_count:
        operator_todos.append("reconcile_canary_evidence_manifest_coverage")
    if kill_segments:
        operator_todos.append("deprioritized_segments_suppressed_from_focus_collection")
    if short_horizon:
        operator_todos.append("validate_short_horizon_decay_before_any_canary")

    if primary_focus and focused_top:
        stage = "focused_paper_canary_design"
        next_slice = "collect_markout_and_probability_evidence_for_top_focused_subsegments"
    elif primary_focus:
        stage = "primary_family_identified_missing_subsegment_distribution"
        next_slice = "persist_candidate_distribution_for_primary_focus_segments"
    else:
        stage = "observe_only_evidence_collection"
        next_slice = "continue_observe_only_evidence_collection"
    if readiness_blocker_families:
        next_slice = "resolve_readiness_blockers_before_canary_review"
    if has_canary_evidence_manifests and canary_evidence_manifest_coverage_gap_count:
        next_slice = "reconcile_canary_evidence_manifest_coverage"

    return {
        "stage": stage,
        "live_canary_allowed": bool(action_plan.get("live_canary_allowed")),
        "next_engineering_slice": next_slice,
        "primary_focus_segments": [str(row.get("segment_id", "")) for row in primary_focus],
        "short_horizon_experiment_segments": [str(row.get("segment_id", "")) for row in short_horizon],
        "deprioritize_or_kill_segments": [str(row.get("segment_id", "")) for row in kill_segments],
        "low_priority_sink_segments": [str(row.get("segment_id", "")) for row in kill_segments],
        "top_focused_subsegments": [str(row.get("subsegment_id", "")) for row in focused_top],
        "readiness_blockers": list(readiness_blockers),
        "readiness_blocker_families": list(readiness_blocker_families),
        "readiness_blocked_family_count": len(readiness_blocker_families),
        "top_readiness_blocker": str(top_readiness_blocker.get("blocker", "")),
        "top_readiness_blocker_source_sections": list(
            _string_list(top_readiness_blocker.get("source_sections"))
        ),
        "top_readiness_blocker_resolution_action": str(
            top_readiness_blocker.get("resolution_action", "")
        ),
        "readiness_blocker_resolution_queue_size": len(readiness_blocker_resolution_queue),
        "latest_target_adapter_runtime_gate_status": str(
            target_runtime_gate_diagnostics.get("latest_target_adapter_runtime_gate_status", "missing")
        ),
        "target_adapter_runtime_enabled_cycles": _safe_int(
            target_runtime_gate_diagnostics.get("cycles_with_target_adapter_runtime_enabled")
        ),
        "target_adapter_runtime_disabled_cycles": _safe_int(
            target_runtime_gate_diagnostics.get("cycles_with_target_adapter_runtime_disabled")
        ),
        "canary_evidence_manifest_count": _safe_int(
            canary_evidence_manifest_diagnostics.get("manifest_count")
        ),
        "canary_evidence_manifest_coverage_gap_count": canary_evidence_manifest_coverage_gap_count,
        "latest_canary_evidence_cycle_id": canary_evidence_manifest_diagnostics.get(
            "latest_manifest_cycle_id"
        ),
        "latest_canary_evidence_preflight_ready": canary_evidence_manifest_diagnostics.get(
            "latest_preflight_operationally_ready"
        ),
        "operator_todos": tuple(operator_todos),
        "primary_bottlenecks": tuple(sorted(dict.fromkeys(primary_bottlenecks))),
        "evidence_basis": "advisory_cycle_artifacts_only",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _empty_phase3_governance_summary() -> dict[str, object]:
    return {
        "phase3_governance_schema_version": "phase3_family_governance_table_v1",
        "phase3_governance_gate_version": "phase3_profitability_replay_bridge_v1",
        "phase3_governance_advisory_only": True,
        "phase3_governance_not_for_runtime_policy": True,
        "phase3_family_governance_rows": [],
        "phase3_advisory_allowlist_review_families": [],
        "phase3_advisory_kill_review_families": [],
        "phase3_advisory_suppressed_families": [],
        "phase3_advisory_watch_families": [],
        "phase3_advisory_monitor_only_families": [],
        "phase3_insufficient_evidence_families": [],
    }


def _empty_phase3_ev_governance_summary() -> dict[str, object]:
    return {
        "phase3_ev_governance_schema_version": "phase3_family_ev_governance_table_v1",
        "phase3_ev_governance_gate_version": "phase3_expected_value_governance_v1",
        "phase3_ev_governance_advisory_only": True,
        "phase3_ev_governance_not_for_runtime_policy": True,
        "phase3_ev_family_governance_rows": [],
        "phase3_ev_candidate_ev_governance_families": [],
        "phase3_ev_positive_ev_watch_families": [],
        "phase3_ev_ev_negative_or_decaying_families": [],
        "phase3_ev_insufficient_ev_evidence_families": [],
        "phase3_ev_governance_label_counts": {
            "candidate_ev_governance": 0,
            "positive_ev_watch": 0,
            "ev_negative_or_decaying": 0,
            "insufficient_ev_evidence": 0,
        },
        "phase3_ev_strategy_contract_gap_counts": {},
        "phase3_ev_reviewer_decision_rows": [],
        "phase3_ev_reviewer_status_counts": {},
        "phase3_ev_reviewer_blocker_group_counts": {
            "ev": 0,
            "forecast_quality": 0,
            "oos_leakage": 0,
            "semantic_resolution": 0,
            "phase3_readiness": 0,
            "strategy_contract": 0,
            "safety_flags": 0,
            "other": 0,
        },
        "phase3_ev_reviewer_next_action_counts": {},
        "phase3_ev_reviewer_top_blockers": [],
        "phase3_ev_review_scope": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "human_review_required_before_policy_change": True,
            "promotion_authorized": False,
            "live_execution_authorized": False,
            "clob_submission_authorized": False,
            "clob_cancellation_authorized": False,
        },
        "phase3_ev_reviewer_evidence_gap_counts": {
            "net_ev_after_costs_positive": 0,
            "aggregate_lcb_positive": 0,
            "holdout_ev_positive": 0,
            "holdout_lcb_positive": 0,
            "forecast_metrics_complete": 0,
            "forecast_oos_time_split": 0,
            "forecast_leakage_clear": 0,
            "semantic_resolution_risk_clear": 0,
            "phase3_allowlist_ready": 0,
            "strategy_family_contract_complete": 0,
            "advisory_only_not_runtime_policy": 0,
        },
        "phase3_ev_reviewer_ready_family_count": 0,
        "phase3_ev_reviewer_blocked_family_count": 0,
        "phase3_ev_reviewer_human_review_required_family_count": 0,
        "phase3_ev_reviewer_evidence_gap_matrix": [],
        "phase3_ev_rows_examined": 0,
        "phase3_ev_rows_valid": 0,
        "phase3_ev_rows_skipped": 0,
        "phase3_ev_rows_skipped_by_reason": {},
        "phase3_ev_governance_thresholds": {"min_total_samples": 5, "min_holdout_samples": 2},
    }


def _empty_execution_replay_oos_summary() -> dict[str, object]:
    return {
        "execution_replay_oos_cycle_ids": [],
        "execution_replay_oos_cycle_count": 0,
        "execution_replay_oos_family_count": 0,
        "execution_replay_oos_family_label_counts": {},
        "execution_replay_oos_insufficient_family_count": 0,
        "execution_replay_oos_evidence_complete": False,
        "execution_replay_oos_artifact_count": 0,
        "execution_replay_oos_artifact_declared_row_count": 0,
        "execution_replay_oos_artifact_loaded_row_count": 0,
        "execution_replay_oos_artifact_skipped_row_count": 0,
        "execution_replay_oos_artifact_row_counter_mismatch": False,
        "execution_replay_oos_top_family_rollups": [],
        "execution_replay_oos_paper_evidence_gate_counts": {},
        "execution_replay_oos_paper_candidate_watch_family_count": 0,
        "execution_replay_oos_paper_evidence_gate_thresholds": {},
        "execution_replay_oos_paper_evidence_gate_advisory_only": True,
        "execution_replay_oos_paper_evidence_gate_not_for_runtime_policy": True,
        "execution_replay_oos_cost_adjusted_markout_family_count": 0,
        "execution_replay_oos_cost_adjusted_markout_advisory_only": True,
        "execution_replay_oos_cost_adjusted_markout_not_for_runtime_policy": True,
        "execution_replay_oos_resolved_outcome_family_count": 0,
        "execution_replay_oos_resolution_profitability_label_counts": {},
        "execution_replay_oos_segment_scorecard_label_counts": {},
        "execution_replay_oos_family_suppression_label_counts": {},
        "execution_replay_oos_survival_label_counts": {},
        "execution_replay_oos_survival_blocker_counts": {},
        "execution_replay_oos_survival_funnel_counts": {
            "raw_candidate_rows": 0,
            "observed_quote_or_replay_evidence": 0,
            "quote_checked": 0,
            "book_walk_fill_qualified": 0,
            "markout_observed": 0,
            "positive_markout_after_cost": 0,
            "closeout_resolved_after_markout": 0,
            "positive_closeout_after_markout": 0,
        },
        "execution_replay_oos_survival_funnel_rates": {},
        "execution_replay_oos_survival_stage_skip_blocker_counts": {},
        "execution_replay_oos_survival_label_rollups": [],
        "execution_replay_oos_opportunity_lifecycle_status_counts": {},
        "execution_replay_oos_opportunity_lifecycle_blocker_counts": {},
        "execution_replay_oos_opportunity_lifecycle_rollups": [],
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 0,
        "execution_replay_oos_opportunity_lifecycle_advisory_only": True,
        "execution_replay_oos_opportunity_lifecycle_not_for_runtime_policy": True,
        "execution_replay_oos_survival_label_advisory_only": True,
        "execution_replay_oos_survival_label_not_for_runtime_policy": True,
        "execution_replay_oos_survival_blocker_advisory_only": True,
        "execution_replay_oos_survival_blocker_not_for_runtime_policy": True,
        "execution_replay_oos_survival_funnel_advisory_only": True,
        "execution_replay_oos_survival_funnel_not_for_runtime_policy": True,
        "execution_replay_oos_phase2_closeout_label": "phase2_closeout_blocked",
        "execution_replay_oos_phase2_closeout_blockers": ["missing_execution_replay_artifacts"],
        "execution_replay_oos_phase2_closeout_advisory_only": True,
        "execution_replay_oos_phase2_closeout_not_for_runtime_policy": True,
        "execution_replay_oos_resolution_profitability_advisory_only": True,
        "execution_replay_oos_resolution_profitability_not_for_runtime_policy": True,
        "execution_replay_oos_resolved_outcome_advisory_only": True,
        "execution_replay_oos_resolved_outcome_not_for_runtime_policy": True,
        "execution_replay_oos_advisory_only": True,
        "execution_replay_oos_not_for_runtime_policy": True,
    }


def _build_execution_replay_oos_rollup_payload(
    *,
    artifacts_dir: str | Path | None,
    latest_n: int | None = None,
) -> dict[str, object] | None:
    if artifacts_dir is None:
        return None
    try:
        rollup = rollup_shadow_execution_replay_artifacts(artifacts_dir, latest_n=latest_n)
    except Exception:
        return None
    return rollup.to_dict()


def _build_execution_replay_oos_summary_from_payload(
    payload: Mapping[str, object] | None,
) -> dict[str, object]:
    if payload is None:
        return _empty_execution_replay_oos_summary()

    raw_family_rollups = payload.get("family_rollups")
    compact_families: list[dict[str, object]] = []
    if isinstance(raw_family_rollups, Sequence) and not isinstance(
        raw_family_rollups, (str, bytes, bytearray)
    ):
        for raw_row in raw_family_rollups[:3]:
            if not isinstance(raw_row, Mapping):
                continue
            compact_families.append(
                {
                    "family": str(raw_row.get("family", "")),
                    "row_count": _safe_int(raw_row.get("row_count")),
                    "execution_quality_label": str(raw_row.get("execution_quality_label", "")),
                    "train_cycle_ids": list(raw_row.get("train_cycle_ids", ())),
                    "holdout_cycle_ids": list(raw_row.get("holdout_cycle_ids", ())),
                    "train_mean_fill_ratio": raw_row.get("train_mean_fill_ratio"),
                    "holdout_mean_fill_ratio": raw_row.get("holdout_mean_fill_ratio"),
                    "execution_quality_delta": raw_row.get("execution_quality_delta"),
                    "paper_evidence_label": str(raw_row.get("paper_evidence_label", "")),
                    "paper_evidence_blockers": list(_string_list(raw_row.get("paper_evidence_blockers"))),
                    "paper_evidence_advisory_only": raw_row.get("paper_evidence_advisory_only") is True,
                    "paper_evidence_not_for_runtime_policy": raw_row.get("paper_evidence_not_for_runtime_policy") is True,
                    "observed_markout_count_by_horizon": dict(raw_row.get("observed_markout_count_by_horizon", {})),
                    "mean_net_markout_after_entry_cost_bps_by_horizon": dict(
                        raw_row.get("mean_net_markout_after_entry_cost_bps_by_horizon", {})
                    ),
                    "best_net_markout_horizon": str(raw_row.get("best_net_markout_horizon", "")),
                    "best_net_markout_after_entry_cost_bps": raw_row.get(
                        "best_net_markout_after_entry_cost_bps"
                    ),
                    "cost_adjusted_markout_advisory_only": raw_row.get("cost_adjusted_markout_advisory_only") is True,
                    "cost_adjusted_markout_not_for_runtime_policy": raw_row.get(
                        "cost_adjusted_markout_not_for_runtime_policy"
                    )
                    is True,
                    "resolved_outcome_sample_count": _safe_int(raw_row.get("resolved_outcome_sample_count")),
                    "resolved_outcome_win_count": _safe_int(raw_row.get("resolved_outcome_win_count")),
                    "resolved_outcome_loss_count": _safe_int(raw_row.get("resolved_outcome_loss_count")),
                    "total_net_resolution_pnl": raw_row.get("total_net_resolution_pnl"),
                    "mean_net_resolution_pnl": raw_row.get("mean_net_resolution_pnl"),
                    "median_net_resolution_pnl": raw_row.get("median_net_resolution_pnl"),
                    "resolved_outcome_win_rate": raw_row.get("resolved_outcome_win_rate"),
                    "resolved_outcome_loss_rate": raw_row.get("resolved_outcome_loss_rate"),
                    "max_resolution_drawdown_pnl": raw_row.get("max_resolution_drawdown_pnl"),
                    "lower_confidence_bound_net_resolution_pnl": raw_row.get(
                        "lower_confidence_bound_net_resolution_pnl"
                    ),
                    "resolution_profitability_label": str(raw_row.get("resolution_profitability_label", "")),
                    "segment_scorecard_label": str(raw_row.get("segment_scorecard_label", "")),
                    "segment_scorecard_blockers": list(_string_list(raw_row.get("segment_scorecard_blockers"))),
                    "segment_scorecard_advisory_only": raw_row.get("segment_scorecard_advisory_only") is True,
                    "segment_scorecard_not_for_runtime_policy": raw_row.get(
                        "segment_scorecard_not_for_runtime_policy"
                    )
                    is True,
                    "family_suppression_label": str(raw_row.get("family_suppression_label", "")),
                    "family_suppression_reasons": list(_string_list(raw_row.get("family_suppression_reasons"))),
                    "family_suppression_advisory_only": raw_row.get("family_suppression_advisory_only") is True,
                    "family_suppression_not_for_runtime_policy": raw_row.get(
                        "family_suppression_not_for_runtime_policy"
                    )
                    is True,
                    "resolution_profitability_advisory_only": raw_row.get("resolution_profitability_advisory_only") is True,
                    "resolution_profitability_not_for_runtime_policy": raw_row.get(
                        "resolution_profitability_not_for_runtime_policy"
                    )
                    is True,
                    "outcome_sources": list(_string_list(raw_row.get("outcome_sources"))),
                    "resolved_outcome_advisory_only": raw_row.get("resolved_outcome_advisory_only") is True,
                    "resolved_outcome_not_for_runtime_policy": raw_row.get("resolved_outcome_not_for_runtime_policy") is True,
                    "opportunity_lifecycle_status_counts": dict(raw_row.get("opportunity_lifecycle_status_counts", {})),
                    "opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": _safe_int(raw_row.get("opportunity_lifecycle_monetizable_after_closeout_or_resolution_count")),
                }
            )

    return {
        "execution_replay_oos_cycle_ids": list(payload.get("cycle_ids", ())),
        "execution_replay_oos_cycle_count": _safe_int(payload.get("family_rollup_cycle_count")),
        "execution_replay_oos_family_count": _safe_int(payload.get("family_count")),
        "execution_replay_oos_family_label_counts": dict(
            payload.get("family_label_counts", {})
        ),
        "execution_replay_oos_insufficient_family_count": _safe_int(
            payload.get("insufficient_family_count")
        ),
        "execution_replay_oos_evidence_complete": bool(payload.get("evidence_complete")),
        "execution_replay_oos_artifact_count": _safe_int(payload.get("shadow_execution_replay_artifact_count")),
        "execution_replay_oos_artifact_declared_row_count": _safe_int(
            payload.get("shadow_execution_replay_artifact_declared_row_count")
        ),
        "execution_replay_oos_artifact_loaded_row_count": _safe_int(
            payload.get("shadow_execution_replay_artifact_loaded_row_count")
        ),
        "execution_replay_oos_artifact_skipped_row_count": _safe_int(
            payload.get("shadow_execution_replay_artifact_skipped_row_count")
        ),
        "execution_replay_oos_artifact_row_counter_mismatch": bool(
            payload.get("shadow_execution_replay_artifact_row_counter_mismatch")
        ),
        "execution_replay_oos_top_family_rollups": tuple(compact_families),
        "execution_replay_oos_paper_evidence_gate_counts": dict(
            payload.get("paper_evidence_gate_counts", {})
        ),
        "execution_replay_oos_paper_candidate_watch_family_count": _safe_int(
            payload.get("paper_candidate_watch_family_count")
        ),
        "execution_replay_oos_paper_evidence_gate_thresholds": dict(
            payload.get("paper_evidence_gate_thresholds", {})
        ),
        "execution_replay_oos_paper_evidence_gate_advisory_only": payload.get(
            "paper_evidence_gate_advisory_only"
        )
        is True,
        "execution_replay_oos_paper_evidence_gate_not_for_runtime_policy": payload.get(
            "paper_evidence_gate_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_cost_adjusted_markout_family_count": _safe_int(
            payload.get("cost_adjusted_markout_family_count")
        ),
        "execution_replay_oos_cost_adjusted_markout_advisory_only": payload.get(
            "cost_adjusted_markout_advisory_only"
        )
        is True,
        "execution_replay_oos_cost_adjusted_markout_not_for_runtime_policy": payload.get(
            "cost_adjusted_markout_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_resolved_outcome_family_count": _safe_int(
            payload.get("resolved_outcome_family_count")
        ),
        "execution_replay_oos_resolution_profitability_label_counts": dict(
            payload.get("resolution_profitability_label_counts", {})
        ),
        "execution_replay_oos_segment_scorecard_label_counts": dict(
            payload.get("segment_scorecard_label_counts", {})
        ),
        "execution_replay_oos_family_suppression_label_counts": dict(
            payload.get("family_suppression_label_counts", {})
        ),
        "execution_replay_oos_survival_label_counts": dict(payload.get("survival_label_counts", {})),
        "execution_replay_oos_survival_blocker_counts": dict(payload.get("survival_blocker_counts", {})),
        "execution_replay_oos_survival_funnel_counts": dict(payload.get("survival_funnel_counts", {})),
        "execution_replay_oos_survival_funnel_rates": dict(payload.get("survival_funnel_rates", {})),
        "execution_replay_oos_survival_stage_skip_blocker_counts": dict(
            payload.get("survival_stage_skip_blocker_counts", {})
        ),
        "execution_replay_oos_survival_label_rollups": tuple(
            dict(row)
            for row in payload.get("survival_label_rollups", [])
            if isinstance(row, Mapping)
        ),
        "execution_replay_oos_opportunity_lifecycle_status_counts": dict(payload.get("opportunity_lifecycle_status_counts", {})),
        "execution_replay_oos_opportunity_lifecycle_blocker_counts": dict(payload.get("opportunity_lifecycle_blocker_counts", {})),
        "execution_replay_oos_opportunity_lifecycle_rollups": tuple(
            dict(row)
            for row in payload.get("opportunity_lifecycle_rollups", [])
            if isinstance(row, Mapping)
        ),
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": _safe_int(
            payload.get("opportunity_lifecycle_monetizable_after_closeout_or_resolution_count")
        ),
        "execution_replay_oos_opportunity_lifecycle_advisory_only": payload.get("opportunity_lifecycle_advisory_only") is True,
        "execution_replay_oos_opportunity_lifecycle_not_for_runtime_policy": payload.get("opportunity_lifecycle_not_for_runtime_policy") is True,
        "execution_replay_oos_survival_label_advisory_only": payload.get("survival_label_advisory_only") is True,
        "execution_replay_oos_survival_label_not_for_runtime_policy": payload.get(
            "survival_label_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_survival_blocker_advisory_only": payload.get("survival_blocker_advisory_only") is True,
        "execution_replay_oos_survival_blocker_not_for_runtime_policy": payload.get(
            "survival_blocker_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_survival_funnel_advisory_only": payload.get("survival_funnel_advisory_only")
        is True,
        "execution_replay_oos_survival_funnel_not_for_runtime_policy": payload.get(
            "survival_funnel_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_phase2_closeout_label": str(payload.get("phase2_closeout_label", "")),
        "execution_replay_oos_phase2_closeout_blockers": list(
            _string_list(payload.get("phase2_closeout_blockers"))
        ),
        "execution_replay_oos_phase2_closeout_advisory_only": payload.get("phase2_closeout_advisory_only")
        is True,
        "execution_replay_oos_phase2_closeout_not_for_runtime_policy": payload.get(
            "phase2_closeout_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_resolution_profitability_advisory_only": payload.get(
            "resolution_profitability_advisory_only"
        )
        is True,
        "execution_replay_oos_resolution_profitability_not_for_runtime_policy": payload.get(
            "resolution_profitability_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_resolved_outcome_advisory_only": payload.get("resolved_outcome_advisory_only")
        is True,
        "execution_replay_oos_resolved_outcome_not_for_runtime_policy": payload.get(
            "resolved_outcome_not_for_runtime_policy"
        )
        is True,
        "execution_replay_oos_advisory_only": True,
        "execution_replay_oos_not_for_runtime_policy": True,
    }


def _build_execution_replay_oos_summary(
    *,
    artifacts_dir: str | Path | None,
    latest_n: int | None = None,
) -> dict[str, object]:
    return _build_execution_replay_oos_summary_from_payload(
        _build_execution_replay_oos_rollup_payload(artifacts_dir=artifacts_dir, latest_n=latest_n)
    )



_PHASE4_EV_REGRESSION_REQUIRED_CASES = (
    "phase4_compare_only_evidence_blocked",
    "phase4_compare_only_no_trusted_ev_evidence",
    "phase4_compare_only_policy_ev_aligned_for_review",
    "phase4_compare_only_policy_ev_mismatch_detected",
)

_PHASE4_EV_CLOSEOUT_REQUIRED_CHECKS = (
    "regression_fixture_coverage",
    "operator_closeout_consistency",
    "generated_artifact_snapshot",
    "forbidden_readiness_wording_guardrail",
    "authorization_flags_false",
)

_PHASE4_EV_FORBIDDEN_READINESS_WORDING = (
    "policy-ready",
    "live-ready",
    "promotion-ready",
    "runtime-ready",
    "clob-ready",
)


def _contains_phase4_ev_forbidden_readiness_wording(value: object) -> bool:
    if isinstance(value, str):
        lowered = value.lower()
        return any(token in lowered for token in _PHASE4_EV_FORBIDDEN_READINESS_WORDING)
    if isinstance(value, Mapping):
        return any(
            _contains_phase4_ev_forbidden_readiness_wording(key)
            or _contains_phase4_ev_forbidden_readiness_wording(item)
            for key, item in value.items()
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return any(_contains_phase4_ev_forbidden_readiness_wording(item) for item in value)
    return False


def _phase4_ev_regression_fixture_coverage_complete(statuses: Iterable[str]) -> bool:
    status_counts = Counter(str(status).strip() for status in statuses if str(status).strip())
    return all(status_counts.get(case, 0) > 0 for case in _PHASE4_EV_REGRESSION_REQUIRED_CASES)


def _phase4_ev_payload_present(payload: Mapping[str, object]) -> bool:
    return any(str(key).startswith("phase4_ev_") for key in payload)


def _classify_phase4_ev_regression_status(payload: Mapping[str, object]) -> str:
    blockers = _mapping(payload.get("phase4_ev_blocker_counts"))
    has_blockers = any(_safe_int(value) > 0 for value in blockers.values())
    untrusted = _safe_int(payload.get("phase4_ev_untrusted_or_missing_row_count"))
    trusted = _safe_int(payload.get("phase4_ev_trusted_ev_row_count"))
    mismatch = _safe_int(payload.get("phase4_ev_mismatch_count"))
    current_promoted_ev_negative = _safe_int(
        payload.get("phase4_ev_current_promoted_ev_negative_count")
    )
    positive_not_promoted = _safe_int(payload.get("phase4_ev_positive_not_promoted_count"))
    authorization_keys = (
        "phase4_ev_promotion_policy_changed",
        "phase4_ev_live_execution_authorized",
        "phase4_ev_clob_submission_authorized",
        "phase4_ev_clob_cancellation_authorized",
    )
    source_scope_safe = (
        payload.get("phase4_ev_compare_only_advisory_only") is True
        and payload.get("phase4_ev_not_for_runtime_policy") is True
    )
    authorization_unsafe = not source_scope_safe or any(
        payload.get(key) is not False for key in authorization_keys
    )
    if has_blockers or untrusted > 0 or authorization_unsafe:
        return "phase4_compare_only_evidence_blocked"
    if trusted <= 0:
        return "phase4_compare_only_no_trusted_ev_evidence"
    if mismatch > 0 or current_promoted_ev_negative > 0 or positive_not_promoted > 0:
        return "phase4_compare_only_policy_ev_mismatch_detected"
    return "phase4_compare_only_policy_ev_aligned_for_review"


def _expected_phase4_ev_operator_closeout_status(status: str) -> str:
    if status in {
        "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_compare_only_evidence_blocked",
    }:
        return "phase4_ev_operator_closeout_blocked"
    if status == "phase4_compare_only_policy_ev_mismatch_detected":
        return "phase4_ev_operator_closeout_review_required"
    if status == "phase4_compare_only_policy_ev_aligned_for_review":
        return "phase4_ev_operator_closeout_human_review_only"
    return "phase4_ev_operator_closeout_blocked"


def _expected_phase4_ev_operator_closeout_next_action(
    status: str,
    source_next_action: str,
) -> str:
    if source_next_action:
        return source_next_action
    if status == "phase4_compare_only_policy_ev_mismatch_detected":
        return "review_ev_policy_alignment_without_changing_runtime_policy"
    if status == "phase4_compare_only_policy_ev_aligned_for_review":
        return "continue_phase4_compare_only_observation"
    if status in {
        "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_compare_only_evidence_blocked",
    }:
        return "repair_expected_value_evidence_before_alignment_review"
    return "repair_phase4_ev_evidence_before_policy_discussion"


def _phase4_ev_operator_closeout_present(payload: Mapping[str, Any]) -> bool:
    return any(str(key).startswith("phase4_ev_operator_closeout_") for key in payload)


def _phase4_ev_report_diagnostics_present(payload: Mapping[str, Any]) -> bool:
    return any(str(key).startswith("phase4_ev_") for key in payload)


def _build_phase4_ev_operator_closeout_consistency_summary(
    cycles: Iterable[Mapping[str, Any]],
) -> dict[str, object]:
    issue_counts = Counter[str]()
    reviewer_examples: list[dict[str, object]] = []
    checked_cycle_count = 0
    inconsistent_cycle_count = 0
    for payload in cycles:
        if not _phase4_ev_report_diagnostics_present(payload):
            continue
        closeout_present = _phase4_ev_operator_closeout_present(payload)
        checked_cycle_count += 1
        cycle_id = _safe_int(payload.get("cycle_id"))
        phase4_status = str(payload.get("phase4_ev_status", "")).strip()
        phase4_next_action = str(payload.get("phase4_ev_next_action", "")).strip()
        source_status = str(payload.get("phase4_ev_operator_closeout_source_status", "")).strip()
        closeout_status = str(payload.get("phase4_ev_operator_closeout_status", "")).strip()
        closeout_next_action = str(payload.get("phase4_ev_operator_closeout_next_action", "")).strip()
        expected_closeout_status = _expected_phase4_ev_operator_closeout_status(phase4_status)
        expected_closeout_next_action = _expected_phase4_ev_operator_closeout_next_action(
            phase4_status,
            phase4_next_action,
        )
        issues: list[str] = []
        if not closeout_present:
            issues.append("phase4_ev_operator_closeout_missing")
        if not phase4_status:
            issues.append("phase4_ev_operator_closeout_phase4_status_missing")
        if not source_status:
            issues.append("phase4_ev_operator_closeout_source_status_missing")
        elif source_status != phase4_status:
            issues.append("phase4_ev_operator_closeout_source_status_mismatch")
        if not closeout_status:
            issues.append("phase4_ev_operator_closeout_status_missing")
        elif closeout_status != expected_closeout_status:
            issues.append("phase4_ev_operator_closeout_status_mismatch")
        if not closeout_next_action:
            issues.append("phase4_ev_operator_closeout_next_action_missing")
        elif closeout_next_action != expected_closeout_next_action:
            issues.append("phase4_ev_operator_closeout_next_action_mismatch")
        scope_safe = (
            payload.get("phase4_ev_operator_closeout_advisory_only") is True
            and payload.get("phase4_ev_operator_closeout_not_for_runtime_policy") is True
            and payload.get("phase4_ev_operator_closeout_runtime_policy_changed") is False
            and payload.get("phase4_ev_operator_closeout_live_execution_authorized") is False
            and payload.get("phase4_ev_operator_closeout_clob_submission_authorized") is False
            and payload.get("phase4_ev_operator_closeout_clob_cancellation_authorized") is False
        )
        if not scope_safe:
            issues.append("phase4_ev_operator_closeout_authorization_flags_unsafe")
        if issues:
            inconsistent_cycle_count += 1
            for issue in issues:
                issue_counts[issue] += 1
            if len(reviewer_examples) < 5:
                reviewer_examples.append(
                    {
                        "cycle_id": cycle_id,
                        "phase4_ev_status": phase4_status,
                        "operator_closeout_source_status": source_status,
                        "operator_closeout_status": closeout_status,
                        "operator_closeout_next_action": closeout_next_action,
                        "expected_operator_closeout_status": expected_closeout_status,
                        "expected_operator_closeout_next_action": expected_closeout_next_action,
                        "issues": issues,
                        "next_action": "repair_phase4_operator_closeout_emission_before_report_review",
                    }
                )

    status = (
        "phase4_ev_operator_closeout_repair_required"
        if issue_counts
        else "phase4_ev_operator_closeout_consistent"
    )
    next_action = (
        "repair_phase4_operator_closeout_emission_before_report_review"
        if issue_counts
        else "continue_phase4_compare_only_observation"
    )
    return {
        "version": 1,
        "status": status,
        "next_action": next_action,
        "checked_cycle_count": checked_cycle_count,
        "consistent_cycle_count": max(checked_cycle_count - inconsistent_cycle_count, 0),
        "inconsistent_cycle_count": inconsistent_cycle_count,
        "issue_counts": _sorted_counter(issue_counts),
        "reviewer_examples": reviewer_examples,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
    }


def _build_phase4_ev_generated_artifact_snapshot_summary(
    generated_artifact_cycles: Sequence[Mapping[str, Any]],
) -> dict[str, object]:
    generated_cycles = tuple(
        sorted(
            generated_artifact_cycles,
            key=lambda payload: _cycle_id(payload, 0),
        )
    )
    phase4_generated_cycles = tuple(
        payload for payload in generated_cycles if _phase4_ev_report_diagnostics_present(payload)
    )
    missing_phase4_count = max(len(generated_cycles) - len(phase4_generated_cycles), 0)
    generated_consistency_summary = _build_phase4_ev_operator_closeout_consistency_summary(
        phase4_generated_cycles
    )
    issue_counter = Counter(_mapping(generated_consistency_summary.get("issue_counts")))
    if missing_phase4_count > 0:
        issue_counter["phase4_ev_generated_artifact_phase4_payload_missing"] += missing_phase4_count
    generated_count = len(generated_cycles)
    inconsistent_count = min(
        _safe_int(generated_consistency_summary.get("inconsistent_cycle_count")) + missing_phase4_count,
        generated_count,
    )
    consistent_count = max(generated_count - inconsistent_count, 0)
    latest = generated_cycles[-1] if generated_cycles else {}
    status = (
        "phase4_ev_generated_artifact_snapshot_repair_required"
        if issue_counter or inconsistent_count > 0
        else "phase4_ev_generated_artifact_snapshot_consistent"
    )
    next_action = (
        "repair_phase4_generated_artifact_snapshot_before_report_review"
        if issue_counter or inconsistent_count > 0
        else "continue_phase4_generated_artifact_snapshot_regression"
    )
    return {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": status,
        "next_action": next_action,
        "generated_cycle_count": generated_count,
        "consistent_generated_cycle_count": consistent_count,
        "inconsistent_generated_cycle_count": inconsistent_count,
        "latest_cycle_id": _safe_int(latest.get("cycle_id")) if latest else 0,
        "latest_phase4_ev_status": str(latest.get("phase4_ev_status", "")) if latest else "missing",
        "latest_operator_closeout_status": str(latest.get("phase4_ev_operator_closeout_status", ""))
        if latest
        else "missing",
        "issue_counts": _sorted_counter(issue_counter),
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
    }


def _build_phase4_ev_phase_closeout_audit_summary(
    *,
    regression_fixture_coverage_complete: bool,
    operator_closeout_consistency_summary: Mapping[str, object],
    generated_artifact_snapshot_summary: Mapping[str, object],
    unsafe_authorization_seen: bool,
    forbidden_readiness_wording_present: bool,
) -> dict[str, object]:
    blocker_counts = Counter[str]()
    if not regression_fixture_coverage_complete:
        blocker_counts["phase4_ev_regression_fixture_coverage_incomplete"] += 1
    operator_issues = _mapping(operator_closeout_consistency_summary.get("issue_counts"))
    operator_authorization_issues = any("authorization" in str(key) for key in operator_issues)
    if operator_issues:
        blocker_counts["phase4_ev_operator_closeout_inconsistent"] += sum(
            max(_safe_int(value), 0) for value in operator_issues.values()
        ) or 1
    generated_issues = _mapping(generated_artifact_snapshot_summary.get("issue_counts"))
    generated_cycle_count = _safe_int(generated_artifact_snapshot_summary.get("generated_cycle_count"))
    if generated_cycle_count <= 0:
        blocker_counts["phase4_ev_generated_artifact_snapshot_missing"] += 1
    if generated_issues:
        blocker_counts["phase4_ev_generated_artifact_snapshot_repair_required"] += sum(
            max(_safe_int(value), 0) for value in generated_issues.values()
        ) or 1
    if forbidden_readiness_wording_present:
        blocker_counts["phase4_ev_forbidden_readiness_wording_present"] += 1
    if unsafe_authorization_seen or operator_authorization_issues:
        blocker_counts["phase4_ev_authorization_flags_unsafe"] += 1

    closeout_complete = not blocker_counts
    status = (
        "phase4_ev_phase_closeout_complete_for_observe_only_collection"
        if closeout_complete
        else "phase4_ev_phase_closeout_blocked"
    )
    next_action = (
        "start_or_continue_observe_only_data_collection"
        if closeout_complete
        else "repair_phase4_closeout_artifacts_before_collection_claims"
    )
    completed_checks = tuple(
        check
        for check in _PHASE4_EV_CLOSEOUT_REQUIRED_CHECKS
        if not (
            (check == "regression_fixture_coverage" and not regression_fixture_coverage_complete)
            or (check == "operator_closeout_consistency" and operator_issues)
            or (check == "generated_artifact_snapshot" and (generated_cycle_count <= 0 or generated_issues))
            or (
                check == "forbidden_readiness_wording_guardrail"
                and forbidden_readiness_wording_present
            )
            or (check == "authorization_flags_false" and (unsafe_authorization_seen or operator_authorization_issues))
        )
    )
    return {
        "version": 1,
        "status": status,
        "next_action": next_action,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "roadmap_position": "phase4_ev_compare_only_promotion_diagnostics_closeout",
        "closeout_complete": closeout_complete,
        "required_checks": list(_PHASE4_EV_CLOSEOUT_REQUIRED_CHECKS),
        "completed_checks": list(completed_checks),
        "remaining_blocker_counts": _sorted_counter(blocker_counts),
        "forbidden_readiness_wording_present": forbidden_readiness_wording_present,
        "runtime_policy_changed": False,
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
        "observe_only_collection_allowed": closeout_complete,
        "observe_only_collection_safety_contract": "paper_dry_run_force_block_kill_switch_no_live_submit",
        "future_live_or_canary_requires_separate_review": True,
    }


def _build_phase4_ev_promotion_summary(
    cycles: Iterable[CycleArtifact | Mapping[str, Any]],
    *,
    generated_artifact_cycles: Sequence[Mapping[str, Any]] = (),
    rendered_guardrail_payloads: Sequence[Mapping[str, object]] = (),
) -> dict[str, object]:
    normalized_cycles = _normalize_cycles(cycles, latest_n=None)
    totals = Counter[str]()
    blocker_counts = Counter[str]()
    positive_family_counts = Counter[str]()
    unsafe_authorization_seen = False
    status_values: list[str] = []
    regression_status_values: list[str] = []
    production_like_cycle_count = 0
    reviewer_examples: list[dict[str, object]] = []
    for payload in normalized_cycles:
        totals["trusted_ev_row_count"] += _safe_int(payload.get("phase4_ev_trusted_ev_row_count"))
        totals["untrusted_or_missing_row_count"] += _safe_int(
            payload.get("phase4_ev_untrusted_or_missing_row_count")
        )
        totals["current_promotes"] += _safe_int(payload.get("phase4_ev_current_promotes"))
        totals["positive_candidates"] += _safe_int(payload.get("phase4_ev_positive_candidates"))
        totals["overlap_count"] += _safe_int(payload.get("phase4_ev_overlap_count"))
        totals["current_promoted_ev_negative_count"] += _safe_int(
            payload.get("phase4_ev_current_promoted_ev_negative_count")
        )
        totals["positive_not_promoted_count"] += _safe_int(
            payload.get("phase4_ev_positive_not_promoted_count")
        )
        totals["mismatch_count"] += _safe_int(payload.get("phase4_ev_mismatch_count"))
        for gate in _PHASE5_REQUIRED_COVERAGE_GATES:
            totals[f"phase5_{gate}"] += _safe_int(payload.get(f"phase5_{gate}"))
            totals[f"phase4_ev_{gate}"] += _safe_int(payload.get(f"phase4_ev_{gate}"))
        totals["phase5_distinct_market_session_or_event_cycle_count"] += _safe_int(
            payload.get("phase5_distinct_market_session_or_event_cycle_count")
        )
        for key, value in _mapping(payload.get("phase4_ev_blocker_counts")).items():
            count = _safe_int(value)
            if count > 0:
                blocker_counts[str(key)] += count
        for key, value in _mapping(payload.get("phase4_ev_positive_family_counts")).items():
            count = _safe_int(value)
            if count > 0:
                positive_family_counts[str(key)] += count
        status = str(payload.get("phase4_ev_status", "")).strip()
        if status:
            status_values.append(status)
        payload_blockers = _sorted_counter(
            Counter(
                {
                    str(key): _safe_int(value)
                    for key, value in _mapping(payload.get("phase4_ev_blocker_counts")).items()
                    if _safe_int(value) > 0
                }
            )
        )
        payload_positive_families = _sorted_counter(
            Counter(
                {
                    str(key): _safe_int(value)
                    for key, value in _mapping(payload.get("phase4_ev_positive_family_counts")).items()
                    if _safe_int(value) > 0
                }
            )
        )
        payload_current_promoted_ev_negative = _safe_int(
            payload.get("phase4_ev_current_promoted_ev_negative_count")
        )
        payload_positive_not_promoted = _safe_int(payload.get("phase4_ev_positive_not_promoted_count"))
        payload_mismatch = _safe_int(payload.get("phase4_ev_mismatch_count"))
        payload_untrusted = _safe_int(payload.get("phase4_ev_untrusted_or_missing_row_count"))
        authorization_keys = (
            "phase4_ev_promotion_policy_changed",
            "phase4_ev_live_execution_authorized",
            "phase4_ev_clob_submission_authorized",
            "phase4_ev_clob_cancellation_authorized",
        )
        phase4_diagnostics_present = any(str(key).startswith("phase4_ev_") for key in payload)
        payload_authorization_unsafe = False
        if phase4_diagnostics_present:
            source_scope_safe = (
                payload.get("phase4_ev_compare_only_advisory_only") is True
                and payload.get("phase4_ev_not_for_runtime_policy") is True
            )
            payload_authorization_unsafe = not source_scope_safe or any(
                payload.get(key) is not False for key in authorization_keys
            )
            unsafe_authorization_seen = unsafe_authorization_seen or payload_authorization_unsafe
        example_blockers = dict(payload_blockers)
        if payload_untrusted > 0 and not example_blockers:
            example_blockers["untrusted_or_missing_ev_rows_present"] = payload_untrusted
        if payload_authorization_unsafe:
            example_blockers["phase4_ev_authorization_flags_unsafe"] = 1
        payload_trusted = _safe_int(payload.get("phase4_ev_trusted_ev_row_count"))
        if example_blockers or payload_untrusted > 0:
            classified_status = "phase4_compare_only_evidence_blocked"
        elif payload_trusted <= 0:
            classified_status = "phase4_compare_only_no_trusted_ev_evidence"
        elif payload_mismatch > 0 or payload_current_promoted_ev_negative > 0 or payload_positive_not_promoted > 0:
            classified_status = "phase4_compare_only_policy_ev_mismatch_detected"
        else:
            classified_status = "phase4_compare_only_policy_ev_aligned_for_review"
        example_status = status or classified_status
        if phase4_diagnostics_present:
            production_like_cycle_count += 1
            regression_status_values.append(classified_status)
        if (
            example_status
            and (
                example_blockers
                or payload_current_promoted_ev_negative > 0
                or payload_positive_not_promoted > 0
            )
            and len(reviewer_examples) < 5
        ):
            if example_blockers or payload_untrusted > 0:
                review_focus = "repair_ev_evidence"
                example_next_action = "repair_expected_value_evidence_before_alignment_review"
            else:
                review_focus = "policy_ev_mismatch"
                example_next_action = "review_ev_policy_alignment_without_changing_runtime_policy"
            reviewer_examples.append(
                {
                    "cycle_id": _safe_int(payload.get("cycle_id")),
                    "status": example_status,
                    "review_focus": review_focus,
                    "current_promoted_ev_negative_count": payload_current_promoted_ev_negative,
                    "positive_not_promoted_count": payload_positive_not_promoted,
                    "untrusted_or_missing_row_count": payload_untrusted,
                    "blockers": example_blockers,
                    "positive_families": payload_positive_families,
                    "next_action": example_next_action,
                }
            )

    if totals["untrusted_or_missing_row_count"] > 0 and not blocker_counts:
        blocker_counts["untrusted_or_missing_ev_rows_present"] += totals[
            "untrusted_or_missing_row_count"
        ]

    regression_status_counts = Counter(regression_status_values)
    observed_regression_cases = tuple(
        case for case in _PHASE4_EV_REGRESSION_REQUIRED_CASES if regression_status_counts.get(case, 0) > 0
    )
    missing_regression_cases = tuple(
        case for case in _PHASE4_EV_REGRESSION_REQUIRED_CASES if regression_status_counts.get(case, 0) <= 0
    )

    regression_fixture_coverage_complete = not missing_regression_cases
    regression_fixture_coverage_status = (
        "phase4_ev_regression_fixture_coverage_complete"
        if regression_fixture_coverage_complete
        else "phase4_ev_regression_fixture_coverage_incomplete"
    )
    regression_fixture_next_action = (
        "continue_phase4_cli_snapshot_regression"
        if regression_fixture_coverage_complete
        else "add_missing_phase4_regression_fixture_cases"
    )
    operator_closeout_consistency_summary = _build_phase4_ev_operator_closeout_consistency_summary(
        normalized_cycles
    )
    generated_artifact_snapshot_summary = _build_phase4_ev_generated_artifact_snapshot_summary(
        generated_artifact_cycles
    )
    forbidden_readiness_wording_present = _contains_phase4_ev_forbidden_readiness_wording(
        {
            "status_values": status_values,
            "blocker_counts": blocker_counts,
            "positive_family_counts": positive_family_counts,
            "reviewer_examples": reviewer_examples,
            "operator_closeout_consistency_summary": operator_closeout_consistency_summary,
            "generated_artifact_snapshot_summary": generated_artifact_snapshot_summary,
            "rendered_guardrail_payloads": rendered_guardrail_payloads,
        }
    )
    operator_closeout_inconsistent = bool(
        operator_closeout_consistency_summary.get("issue_counts")
    )

    if totals["trusted_ev_row_count"] <= 0:
        status = "phase4_compare_only_no_trusted_ev_evidence"
        next_action = "repair_expected_value_evidence_before_alignment_review"
    elif blocker_counts:
        status = "phase4_compare_only_evidence_blocked"
        next_action = "repair_expected_value_evidence_before_alignment_review"
    elif totals["mismatch_count"] > 0:
        status = "phase4_compare_only_policy_ev_mismatch_detected"
        next_action = "review_ev_policy_alignment_without_changing_runtime_policy"
    else:
        status = "phase4_compare_only_policy_ev_aligned_for_review"
        next_action = "continue_phase4_compare_only_observation"
    if unsafe_authorization_seen:
        blocker_counts["phase4_ev_authorization_flags_unsafe"] += 1
        status = "phase4_compare_only_evidence_blocked"
        next_action = "repair_expected_value_evidence_before_alignment_review"
    if operator_closeout_inconsistent:
        issue_total = sum(_safe_int(value) for value in _mapping(operator_closeout_consistency_summary.get("issue_counts")).values())
        blocker_counts["phase4_ev_operator_closeout_inconsistent"] += max(issue_total, 1)
        status = "phase4_compare_only_evidence_blocked"
        next_action = "repair_phase4_operator_closeout_emission_before_report_review"

    phase_closeout_audit_summary = _build_phase4_ev_phase_closeout_audit_summary(
        regression_fixture_coverage_complete=_phase4_ev_regression_fixture_coverage_complete(
            tuple(
                _classify_phase4_ev_regression_status(_payload(cycle))
                for cycle in generated_artifact_cycles
                if _phase4_ev_payload_present(_payload(cycle))
            )
        ),
        operator_closeout_consistency_summary=operator_closeout_consistency_summary,
        generated_artifact_snapshot_summary=generated_artifact_snapshot_summary,
        unsafe_authorization_seen=unsafe_authorization_seen,
        forbidden_readiness_wording_present=forbidden_readiness_wording_present,
    )

    return {
        "phase4_ev_promotion_summary_version": 1,
        "phase4_ev_status": status,
        "phase4_ev_next_action": next_action,
        "phase4_ev_advisory_only": True,
        "phase4_ev_compare_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        "phase4_ev_trusted_ev_row_count": totals["trusted_ev_row_count"],
        "phase4_ev_untrusted_or_missing_row_count": totals["untrusted_or_missing_row_count"],
        "phase4_ev_current_promotes": totals["current_promotes"],
        "phase4_ev_positive_candidates": totals["positive_candidates"],
        "phase4_ev_overlap_count": totals["overlap_count"],
        "phase4_ev_current_promoted_ev_negative_count": totals["current_promoted_ev_negative_count"],
        "phase4_ev_positive_not_promoted_count": totals["positive_not_promoted_count"],
        "phase4_ev_mismatch_count": totals["mismatch_count"],
        **{f"phase5_{gate}": totals[f"phase5_{gate}"] + totals[f"phase4_ev_{gate}"] for gate in _PHASE5_REQUIRED_COVERAGE_GATES},
        "phase5_distinct_market_session_or_event_cycle_count": totals["phase5_distinct_market_session_or_event_cycle_count"],
        "phase4_ev_blocker_counts": _sorted_counter(blocker_counts),
        "phase4_ev_positive_family_counts": _sorted_counter(positive_family_counts),
        "phase4_ev_source_status_counts": _sorted_counter(Counter(status_values)),
        "phase4_ev_reviewer_examples": reviewer_examples,
        "phase4_ev_generated_artifact_snapshot_summary": generated_artifact_snapshot_summary,
        "phase4_ev_phase_closeout_audit_summary": phase_closeout_audit_summary,
        "phase4_ev_regression_fixture_summary": {
            "version": 1,
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "coverage_complete": regression_fixture_coverage_complete,
            "coverage_status": regression_fixture_coverage_status,
            "next_action": regression_fixture_next_action,
            "production_like_cycle_count": production_like_cycle_count,
            "required_cases": list(_PHASE4_EV_REGRESSION_REQUIRED_CASES),
            "observed_cases": list(observed_regression_cases),
            "missing_cases": list(missing_regression_cases),
            "status_counts": _sorted_counter(regression_status_counts),
            "runtime_policy_changed": False,
            "promotion_authorized": False,
            "live_execution_authorized": False,
            "clob_submission_authorized": False,
            "clob_cancellation_authorized": False,
        },
        "phase4_ev_roadmap_position": "phase4_ev_compare_only_promotion_diagnostics",
        "phase4_ev_promotion_summary": {
            "version": 1,
            "status": status,
            "next_action": next_action,
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "promotion_policy_changed": False,
            "live_execution_authorized": False,
            "clob_submission_authorized": False,
            "clob_cancellation_authorized": False,
            "trusted_ev_row_count": totals["trusted_ev_row_count"],
            "untrusted_or_missing_row_count": totals["untrusted_or_missing_row_count"],
            "current_promotes": totals["current_promotes"],
            "positive_candidates": totals["positive_candidates"],
            "overlap_count": totals["overlap_count"],
            "current_promoted_ev_negative_count": totals["current_promoted_ev_negative_count"],
            "positive_not_promoted_count": totals["positive_not_promoted_count"],
            "mismatch_count": totals["mismatch_count"],
            **{f"phase5_{gate}": totals[f"phase5_{gate}"] + totals[f"phase4_ev_{gate}"] for gate in _PHASE5_REQUIRED_COVERAGE_GATES},
            "phase5_distinct_market_session_or_event_cycle_count": totals["phase5_distinct_market_session_or_event_cycle_count"],
            "blocker_counts": _sorted_counter(blocker_counts),
            "positive_family_counts": _sorted_counter(positive_family_counts),
            "reviewer_examples": reviewer_examples,
            "operator_closeout_consistency_summary": operator_closeout_consistency_summary,
            "generated_artifact_snapshot_summary": generated_artifact_snapshot_summary,
            "phase_closeout_audit_summary": phase_closeout_audit_summary,
            "regression_fixture_summary": {
                "version": 1,
                "advisory_only": True,
                "compare_only": True,
                "not_for_runtime_policy": True,
                "coverage_complete": regression_fixture_coverage_complete,
                "coverage_status": regression_fixture_coverage_status,
                "next_action": regression_fixture_next_action,
                "production_like_cycle_count": production_like_cycle_count,
                "required_cases": list(_PHASE4_EV_REGRESSION_REQUIRED_CASES),
                "observed_cases": list(observed_regression_cases),
                "missing_cases": list(missing_regression_cases),
                "status_counts": _sorted_counter(regression_status_counts),
                "runtime_policy_changed": False,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
        },
    }

def _build_phase3_governance_summaries(
    *,
    cycles: Iterable[CycleArtifact | Mapping[str, Any]],
    execution_replay_rollup_payload: Mapping[str, object] | None,
) -> tuple[dict[str, object], dict[str, object]]:
    normalized_cycles = _normalize_cycles(cycles, latest_n=None)
    family_payload_map: dict[str, tuple[int, dict[str, object]]] = {}
    category_payload_map: dict[tuple[str, str], tuple[int, dict[str, object]]] = {}
    profitability_advisory_only = True
    profitability_not_for_runtime_policy = True

    for index, payload in enumerate(normalized_cycles):
        raw_segments = payload.get("monetization_candidate_segments")
        if not isinstance(raw_segments, Sequence) or isinstance(raw_segments, (str, bytes, bytearray)):
            continue

        cycle_live_readiness_blockers = _string_list(payload.get("monetization_live_readiness_blockers"))
        cycle_advisory_only = payload.get("monetization_advisory_only")
        if cycle_advisory_only is not True:
            profitability_advisory_only = False
        cycle_not_for_runtime_policy = payload.get("monetization_not_for_runtime_policy")
        if cycle_not_for_runtime_policy is not True:
            profitability_not_for_runtime_policy = False

        raw_category_rollups = payload.get("category_rollups")
        if isinstance(raw_category_rollups, Sequence) and not isinstance(raw_category_rollups, (str, bytes, bytearray)):
            for raw_category in raw_category_rollups:
                if not isinstance(raw_category, Mapping):
                    continue
                category = str(raw_category.get("market_category", "")).strip()
                if not category:
                    continue
                source = str(raw_category.get("market_category_source", "missing")).strip() or "missing"
                category_payload_map[(category, source)] = (index, dict(raw_category))

        for raw_row in raw_segments:
            if not isinstance(raw_row, Mapping):
                continue
            family = str(raw_row.get("segment_id", "")).strip()
            if not family:
                continue
            row_advisory_only = raw_row.get("advisory_only")
            if not isinstance(row_advisory_only, bool):
                row_advisory_only = cycle_advisory_only is True
            row_not_for_runtime_policy = raw_row.get("not_for_runtime_policy")
            if not isinstance(row_not_for_runtime_policy, bool):
                row_not_for_runtime_policy = cycle_not_for_runtime_policy is True

            row_live_readiness_blockers = _string_list(raw_row.get("live_readiness_blockers"))
            if not row_live_readiness_blockers:
                row_live_readiness_blockers = cycle_live_readiness_blockers

            family_payload_map[family] = (index, {
                "family": family,
                "profitability_label": str(raw_row.get("profitability_label", "insufficient_evidence")).strip()
                or "insufficient_evidence",
                "market_category": str(raw_row.get("market_category", "")).strip(),
                "market_category_source": str(raw_row.get("market_category_source", "missing")).strip() or "missing",
                "gate_failures": _string_list(raw_row.get("gate_failures")),
                "live_readiness_blockers": row_live_readiness_blockers,
                "advisory_only": row_advisory_only,
                "not_for_runtime_policy": row_not_for_runtime_policy,
            })

    family_payload_rows = tuple(
        payload
        for _, payload in sorted(family_payload_map.values(), key=lambda item: str(item[1].get("family", "")))
    )
    category_payload_rows = tuple(
        payload
        for _, payload in sorted(
            category_payload_map.values(),
            key=lambda item: (
                str(item[1].get("market_category", "")),
                str(item[1].get("market_category_source", "")),
            ),
        )
    )

    profitability_artifacts: dict[str, object] = {
        "profitability_advisory_only": profitability_advisory_only,
        "profitability_not_for_runtime_policy": profitability_not_for_runtime_policy,
        "family_profitability_scorecards": family_payload_rows,
        "category_rollups": category_payload_rows,
    }

    replay_oos_payload: Mapping[str, object] | None = execution_replay_rollup_payload

    try:
        phase3_governance_summary = build_phase3_governance_artifacts(
            profitability_artifacts,
            replay_oos_payload,
        )
    except Exception:
        phase3_governance_summary = _empty_phase3_governance_summary()

    try:
        phase3_ev_governance_input = dict(phase3_governance_summary)
        contract_rows = _strategy_family_contract_rows(normalized_cycles)
        if contract_rows:
            phase3_ev_governance_input["phase3_strategy_family_contract_rows"] = contract_rows
        phase3_ev_governance_summary = build_phase3_ev_governance_artifacts(
            normalized_cycles,
            phase3_ev_governance_input,
        )
    except Exception:
        phase3_ev_governance_summary = _empty_phase3_ev_governance_summary()

    return phase3_governance_summary, phase3_ev_governance_summary



_PHASE5_REQUIRED_COVERAGE_GATES = (
    "exact_equivalence_count",
    "probability_provenance_ready_count",
    "fee_provenance_ready_count",
    "fresh_quote_count",
    "capacity_ready_count",
    "fill_qualified_replay_count",
    "after_cost_ev_ready_count",
)

_PHASE5_OBSERVE_THRESHOLDS = {
    "min_observe_cycle_count": 7,
    "min_distinct_market_session_or_event_cycle_count": 3,
    "min_complete_ev_rows": 1,
    "min_fill_qualified_replay_rows": 1,
}
_PHASE5_REGIME_DIMENSIONS = (
    "liquidity",
    "volatility",
    "time_to_resolution",
    "event_context",
    "spread",
    "freshness_risk",
    "venue_overlap",
)
_PHASE5_LEADERBOARD_CONTROL_GATES = (
    "pre_registered_segment_definitions",
    "train_observe_holdout_separation",
    "frozen_metrics_before_evaluation",
    "no_losing_row_removal_after_inspection",
    "all_tested_segments_reported",
    "multiple_hypothesis_warning",
    "minimum_sample_size_per_segment",
    "uncertainty_interval_reported",
    "oos_expiry_or_refresh_policy",
    "excluded_row_notes_complete",
    "holdout_positive_after_cost_complete_evidence",
)


def _phase5_blocker_count(blockers: Mapping[str, object], tokens: Sequence[str]) -> int:
    total = 0
    for key, value in blockers.items():
        lowered = str(key).lower()
        if any(token in lowered for token in tokens):
            total += _safe_int(value)
    return total


def _phase5_regime_rows(cycles: Sequence[Mapping[str, object]]) -> tuple[dict[str, object], ...]:
    rows: list[dict[str, object]] = []
    for payload in cycles:
        cycle_id = _safe_int(payload.get("cycle_id"))
        for key in ("phase5_market_regime_segments", "phase5_regime_segments"):
            raw_rows = payload.get(key)
            if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
                continue
            for raw_row in raw_rows:
                if not isinstance(raw_row, Mapping):
                    continue
                row = dict(raw_row)
                row.setdefault("cycle_id", cycle_id)
                rows.append(row)
    return tuple(rows)


def _phase5_row_bool(row: Mapping[str, object], *keys: str) -> bool:
    return any(row.get(key) is True for key in keys)


def _phase5_market_regime_summary(cycles: Sequence[Mapping[str, object]]) -> dict[str, object]:
    rows = _phase5_regime_rows(cycles)
    dimension_values: dict[str, set[str]] = {dimension: set() for dimension in _PHASE5_REGIME_DIMENSIONS}
    blocker_counts: Counter[str] = Counter()
    complete_positive_rows = 0
    for row in rows:
        for dimension in _PHASE5_REGIME_DIMENSIONS:
            raw_value = row.get(dimension)
            if raw_value is None and dimension == "time_to_resolution":
                raw_value = row.get("resolution_distance")
            value = str(raw_value or "").strip()
            if value:
                dimension_values[dimension].add(value)
        complete_evidence = _phase5_row_bool(row, "complete_evidence", "evidence_complete")
        positive_after_cost = _phase5_row_bool(row, "positive_after_cost", "holdout_positive_after_cost") or _safe_float(
            row.get("net_after_cost_ev_bps")
        ) is not None and (_safe_float(row.get("net_after_cost_ev_bps")) or 0.0) > 0.0
        fee_ready = _phase5_row_bool(row, "fee_provenance_ready", "fee_ready")
        fresh_ready = _phase5_row_bool(row, "quote_freshness_ready", "fresh_quote_ready")
        capacity_ready = _phase5_row_bool(row, "capacity_ready")
        fill_count = _safe_int(row.get("fill_qualified_replay_count"))
        after_cost_count = _safe_int(row.get("after_cost_ev_ready_count"))
        if positive_after_cost and complete_evidence and fee_ready and fresh_ready and capacity_ready and fill_count > 0 and after_cost_count > 0:
            complete_positive_rows += 1
        elif positive_after_cost:
            if not complete_evidence:
                blocker_counts["positive_regime_incomplete_evidence"] += 1
            if not fee_ready:
                blocker_counts["positive_regime_fee_provenance_incomplete"] += 1
            if not fresh_ready:
                blocker_counts["positive_regime_quote_freshness_incomplete"] += 1
            if not capacity_ready:
                blocker_counts["positive_regime_capacity_incomplete"] += 1
            if fill_count <= 0:
                blocker_counts["positive_regime_fill_replay_unqualified"] += 1
            if after_cost_count <= 0:
                blocker_counts["positive_regime_after_cost_ev_incomplete"] += 1
    missing_dimensions = tuple(
        dimension for dimension, values in dimension_values.items() if not values
    )
    if not rows:
        blocker_counts["phase5_market_regime_segments_missing"] += 1
    for dimension in missing_dimensions:
        blocker_counts[f"phase5_market_regime_dimension_missing:{dimension}"] += 1
    if rows and complete_positive_rows <= 0:
        blocker_counts["phase5_market_regime_no_complete_positive_after_cost_row"] += 1
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "row_count": len(rows),
        "required_dimensions": list(_PHASE5_REGIME_DIMENSIONS),
        "dimension_value_counts": {dimension: len(values) for dimension, values in dimension_values.items()},
        "missing_dimensions": list(missing_dimensions),
        "complete_positive_after_cost_row_count": complete_positive_rows,
        "blockers": list(_sorted_counter(blocker_counts).keys()),
        "blocker_counts": _sorted_counter(blocker_counts),
    }


def _phase5_leaderboard_control_summary(cycles: Sequence[Mapping[str, object]]) -> dict[str, object]:
    latest: Mapping[str, object] = {}
    for payload in cycles:
        raw = payload.get("phase5_alpha_leaderboard_controls") or payload.get("phase5_alpha_leaderboard_control")
        if isinstance(raw, Mapping):
            latest = raw
    missing_or_failed = [gate for gate in _PHASE5_LEADERBOARD_CONTROL_GATES if latest.get(gate) is not True]
    blockers = [f"phase5_leaderboard_control_missing_or_failed:{gate}" for gate in missing_or_failed]
    if not latest:
        blockers.insert(0, "phase5_alpha_leaderboard_controls_missing")
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "required_gates": list(_PHASE5_LEADERBOARD_CONTROL_GATES),
        "gate_status": {gate: latest.get(gate) is True for gate in _PHASE5_LEADERBOARD_CONTROL_GATES},
        "missing_or_failed_gates": missing_or_failed,
        "blockers": blockers,
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "next_action": "complete_alpha_leaderboard_governance_before_paper_canary_discussion" if blockers else "human_review_top_two_paper_segments_only",
    }


def _build_phase5_paper_monetization_summary(
    *,
    cycle_ids: Sequence[int],
    cycles: Sequence[Mapping[str, object]],
    phase4_ev_promotion_summary: Mapping[str, object],
    execution_replay_oos_summary: Mapping[str, object],
) -> dict[str, object]:
    phase4_outer = _mapping(phase4_ev_promotion_summary)
    phase4 = _mapping(phase4_outer.get("phase4_ev_promotion_summary")) or phase4_outer
    replay = _mapping(execution_replay_oos_summary)
    blocker_counts = _mapping(phase4.get("blocker_counts")) or _mapping(phase4_outer.get("phase4_ev_blocker_counts"))
    trusted_ev_rows = _safe_int(phase4.get("trusted_ev_row_count"))
    fill_qualified_rows = _safe_int(_mapping(replay.get("execution_replay_oos_survival_funnel_counts")).get("book_walk_fill_qualified"))
    lifecycle_monetizable_count = _safe_int(
        replay.get("execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count")
    )
    positive_closeout_count = _safe_int(
        _mapping(replay.get("execution_replay_oos_survival_funnel_counts")).get("positive_closeout_after_markout")
    )

    missing_exact = _phase5_blocker_count(blocker_counts, ("non_exact", "exact", "equivalence"))
    missing_probability = _phase5_blocker_count(blocker_counts, ("probability",))
    missing_fee = _phase5_blocker_count(blocker_counts, ("fee",))
    missing_freshness = _phase5_blocker_count(blocker_counts, ("fresh", "stale", "future", "quote"))
    missing_capacity = _phase5_blocker_count(blocker_counts, ("capacity", "depth"))

    explicit_coverage_counts = {
        gate: _safe_int(phase4.get(f"phase5_{gate}")) or _safe_int(phase4_outer.get(f"phase5_{gate}"))
        for gate in _PHASE5_REQUIRED_COVERAGE_GATES
    }
    coverage_counts = {
        "exact_equivalence_count": explicit_coverage_counts["exact_equivalence_count"] if missing_exact <= 0 else 0,
        "probability_provenance_ready_count": explicit_coverage_counts["probability_provenance_ready_count"] if missing_probability <= 0 else 0,
        "fee_provenance_ready_count": explicit_coverage_counts["fee_provenance_ready_count"] if missing_fee <= 0 else 0,
        "fresh_quote_count": explicit_coverage_counts["fresh_quote_count"] if missing_freshness <= 0 else 0,
        "capacity_ready_count": explicit_coverage_counts["capacity_ready_count"] if missing_capacity <= 0 else 0,
        "fill_qualified_replay_count": explicit_coverage_counts["fill_qualified_replay_count"],
        "after_cost_ev_ready_count": explicit_coverage_counts["after_cost_ev_ready_count"],
    }
    zero_coverage_gates = tuple(gate for gate in _PHASE5_REQUIRED_COVERAGE_GATES if coverage_counts.get(gate, 0) <= 0)

    observe_cycle_count = max(len(set(int(cycle_id) for cycle_id in cycle_ids)), _safe_int(replay.get("execution_replay_oos_cycle_count")))
    distinct_market_session_or_event_cycle_count = max(
        _safe_int(replay.get("execution_replay_oos_distinct_market_session_or_event_cycle_count")),
        _safe_int(phase4.get("phase5_distinct_market_session_or_event_cycle_count")),
        _safe_int(phase4_outer.get("phase5_distinct_market_session_or_event_cycle_count")),
    )
    artifact_integrity_blockers: list[str] = []
    if _safe_int(replay.get("execution_replay_oos_artifact_skipped_row_count")) > 0:
        artifact_integrity_blockers.append("execution_replay_artifact_skipped_rows_present")
    if replay.get("execution_replay_oos_artifact_row_counter_mismatch") is True:
        artifact_integrity_blockers.append("execution_replay_artifact_row_counter_mismatch")
    if _safe_int(phase4.get("untrusted_or_missing_row_count")) > 0:
        artifact_integrity_blockers.append("phase4_untrusted_or_missing_ev_rows_present")

    observe_blockers: list[str] = []
    thresholds = dict(_PHASE5_OBSERVE_THRESHOLDS)
    if observe_cycle_count < int(thresholds["min_observe_cycle_count"]):
        observe_blockers.append("min_observe_cycle_count")
    if distinct_market_session_or_event_cycle_count < int(thresholds["min_distinct_market_session_or_event_cycle_count"]):
        observe_blockers.append("min_distinct_market_session_or_event_cycle_count")
    if trusted_ev_rows < int(thresholds["min_complete_ev_rows"]):
        observe_blockers.append("min_complete_ev_rows")
    if fill_qualified_rows < int(thresholds["min_fill_qualified_replay_rows"]):
        observe_blockers.append("min_fill_qualified_replay_rows")
    observe_blockers.extend(artifact_integrity_blockers)

    regime_summary = _phase5_market_regime_summary(cycles)
    leaderboard_control_summary = _phase5_leaderboard_control_summary(cycles)
    regime_blockers = tuple(_string_list(regime_summary.get("blockers")))
    leaderboard_blockers = tuple(_string_list(leaderboard_control_summary.get("blockers")))

    if zero_coverage_gates:
        status = "blocked_no_coverage"
        next_action = "repair_phase5_upstream_evidence_coverage_before_drilldown"
    elif observe_blockers:
        status = "insufficient_observe_window"
        next_action = "continue_paper_observe_window_before_monetization_drilldown"
    elif lifecycle_monetizable_count <= 0:
        status = "blocked_no_positive_closeout_or_resolution_pnl"
        next_action = "collect_lifecycle_closeout_or_resolution_pnl_before_monetization_claim"
    elif regime_blockers or leaderboard_blockers:
        status = "blocked_phase5_segment_governance"
        next_action = "complete_market_regime_and_alpha_leaderboard_controls_before_paper_canary_discussion"
    else:
        status = "focused_paper_monetization_review_only"
        next_action = "rank_at_most_two_focused_paper_segments_for_human_review"

    blocker_ladder: list[dict[str, object]] = []
    for gate in _PHASE5_REQUIRED_COVERAGE_GATES:
        count = coverage_counts.get(gate, 0)
        blocker_ladder.append({
            "gate": gate,
            "count": count,
            "status": "pass" if count > 0 else "blocked_no_coverage",
            "advisory_only": True,
            "not_for_runtime_policy": True,
        })
    for blocker in observe_blockers:
        blocker_ladder.append({
            "gate": blocker,
            "count": 0,
            "status": "insufficient_observe_window",
            "advisory_only": True,
            "not_for_runtime_policy": True,
        })
    if lifecycle_monetizable_count <= 0:
        blocker_ladder.append({
            "gate": "positive_closeout_or_resolution_pnl",
            "count": 0,
            "status": "blocked_no_positive_closeout_or_resolution_pnl",
            "advisory_only": True,
            "not_for_runtime_policy": True,
        })
    for blocker in regime_blockers:
        blocker_ladder.append({
            "gate": blocker,
            "count": 0,
            "status": "blocked_phase5_segment_governance",
            "advisory_only": True,
            "not_for_runtime_policy": True,
        })
    for blocker in leaderboard_blockers:
        blocker_ladder.append({
            "gate": blocker,
            "count": 0,
            "status": "blocked_phase5_segment_governance",
            "advisory_only": True,
            "not_for_runtime_policy": True,
        })

    return {
        "phase5_version": 1,
        "phase5_status": status,
        "phase5_next_action": next_action,
        "phase5_advisory_only": True,
        "phase5_paper_only": True,
        "phase5_not_for_runtime_policy": True,
        "phase5_live_canary_allowed": False,
        "phase5_live_execution_authorized": False,
        "phase5_promotion_authorized": False,
        "phase5_clob_submission_authorized": False,
        "phase5_max_focused_segments": 2,
        "phase5_required_coverage_gates": list(_PHASE5_REQUIRED_COVERAGE_GATES),
        "phase5_coverage_counts": coverage_counts,
        "phase5_zero_coverage_gates": list(zero_coverage_gates),
        "phase5_observe_window_thresholds": thresholds,
        "phase5_observe_cycle_count": observe_cycle_count,
        "phase5_distinct_market_session_or_event_cycle_count": distinct_market_session_or_event_cycle_count,
        "phase5_observe_window_blockers": sorted(dict.fromkeys(observe_blockers)),
        "phase5_artifact_integrity_blockers": sorted(dict.fromkeys(artifact_integrity_blockers)),
        "phase5_positive_closeout_after_markout_count": positive_closeout_count,
        "phase5_monetizable_after_closeout_or_resolution_count": lifecycle_monetizable_count,
        "phase5_market_regime_summary": regime_summary,
        "phase5_market_regime_blockers": list(regime_blockers),
        "phase5_alpha_leaderboard_control_summary": leaderboard_control_summary,
        "phase5_alpha_leaderboard_control_blockers": list(leaderboard_blockers),
        "phase5_blocker_ladder": blocker_ladder,
        "phase5_acceptance_rule": "positive_watch_or_paper_canary_requires_complete_evidence_positive_after_cost_closeout_or_resolution_pnl_market_regime_segmentation_and_leaderboard_governance",
    }


def build_monetization_operator_report(
    cycles: Iterable[CycleArtifact | Mapping[str, Any]],
    *,
    latest_n: int | None = None,
    canary_evidence_manifests: Iterable[CanaryEvidenceManifest | Mapping[str, Any]] = (),
    execution_replay_oos_summary: Mapping[str, object] | None = None,
    phase3_governance_summary: Mapping[str, object] | None = None,
    phase3_ev_governance_summary: Mapping[str, object] | None = None,
) -> MonetizationOperatorReport:
    source_cycles = tuple(cycles)
    normalized_cycles = _normalize_cycles(source_cycles, latest_n=latest_n)
    cycle_ids = tuple(_cycle_id(payload, index) for index, payload in enumerate(normalized_cycles))
    safety = _build_safety(normalized_cycles)
    segments = _build_segment_rollups(normalized_cycles)
    candidate_live_canary_segments = _segments_with_label(segments, "candidate_live_canary")
    positive_watch_segments = _segments_with_label(segments, "positive_watch")
    negative_edge_segments = _segments_with_label(segments, "negative_edge_kill")
    noisy_monitor_segments = _segments_with_label(segments, "noisy_monitor")
    insufficient_evidence_segments = _segments_with_label(segments, "insufficient_evidence")
    horizon_drilldowns = _build_horizon_drilldowns(segments)
    best_horizon_watch_segments = _segment_ids_with_horizon_labels(
        horizon_drilldowns,
        {"positive_horizon_watch", "short_horizon_watch"},
    )
    kill_or_deprioritize_segments = _segment_ids_with_horizon_labels(
        horizon_drilldowns,
        {"deprioritize_or_kill"},
    )
    all_subsegment_drilldowns = _build_subsegment_drilldowns(normalized_cycles, limit=None)
    subsegment_drilldowns = all_subsegment_drilldowns[:_SUBSEGMENT_DRILLDOWN_LIMIT]
    best_segments = _horizon_segment_summaries_with_labels(horizon_drilldowns, {"positive_horizon_watch"})
    watch_segments = _horizon_segment_summaries_with_labels(
        horizon_drilldowns,
        {"positive_horizon_watch", "short_horizon_watch"},
    )
    kill_segments = _horizon_segment_summaries_with_labels(horizon_drilldowns, {"deprioritize_or_kill"})
    readiness_blocker_diagnostics = _build_readiness_blocker_diagnostics(normalized_cycles)
    readiness_blocker_resolution_queue = _build_readiness_blocker_resolution_queue(
        readiness_blocker_diagnostics
    )
    target_runtime_gate_diagnostics = _build_target_runtime_gate_diagnostics(normalized_cycles)
    canary_evidence_manifest_diagnostics = _build_canary_evidence_manifest_diagnostics(
        tuple(canary_evidence_manifests),
        cycle_ids=cycle_ids,
    )
    action_plan = _build_action_plan(
        candidate_live_canary_segments=candidate_live_canary_segments,
        positive_watch_segments=positive_watch_segments,
        negative_edge_segments=negative_edge_segments,
        safety=safety,
        readiness_blocker_diagnostics=readiness_blocker_diagnostics,
    )
    canary_blockers = _report_canary_blockers(action_plan, horizon_drilldowns)
    monetization_priority_matrix = _build_monetization_priority_matrix(horizon_drilldowns)
    low_priority_sink_segments = _build_low_priority_sink_segments(horizon_drilldowns)
    focused_subsegment_rankings = _build_focused_subsegment_rankings(
        all_subsegment_drilldowns,
        monetization_priority_matrix,
    )
    focused_subsegment_gaps = _build_focused_subsegment_gaps(
        all_subsegment_drilldowns,
        monetization_priority_matrix,
    )
    focused_subsegment_evidence_plan = _build_focused_subsegment_evidence_plan(
        focused_subsegment_rankings
    )
    probability_feature_collection_queue = _build_probability_feature_collection_queue(
        normalized_cycles,
        focused_subsegment_rankings,
    )
    out_of_sample_stability = _build_out_of_sample_stability(normalized_cycles, horizon_drilldowns)
    fill_capacity_diagnostics = _build_fill_capacity_diagnostics(focused_subsegment_rankings)
    selected_cycle_ids = set(cycle_ids)
    generated_artifact_cycles = tuple(
        _payload(cycle)
        for cycle in source_cycles
        if isinstance(cycle, CycleArtifact) and cycle.cycle_id in selected_cycle_ids
    )
    phase4_ev_promotion_summary = _build_phase4_ev_promotion_summary(
        normalized_cycles,
        generated_artifact_cycles=generated_artifact_cycles,
        rendered_guardrail_payloads=(
            action_plan,
            {"canary_blockers": canary_blockers},
            safety.to_dict(),
            tuple(row.to_dict() for row in segments),
            horizon_drilldowns,
            subsegment_drilldowns,
            monetization_priority_matrix,
            low_priority_sink_segments,
            focused_subsegment_rankings,
            focused_subsegment_gaps,
            focused_subsegment_evidence_plan,
            probability_feature_collection_queue,
            out_of_sample_stability,
            fill_capacity_diagnostics,
            best_segments,
            watch_segments,
            kill_segments,
            canary_evidence_manifest_diagnostics,
            readiness_blocker_diagnostics,
            target_runtime_gate_diagnostics,
            _mapping(execution_replay_oos_summary),
            _mapping(phase3_governance_summary),
            _mapping(phase3_ev_governance_summary),
        ),
    )
    phase5_paper_monetization_summary = _build_phase5_paper_monetization_summary(
        cycle_ids=cycle_ids,
        cycles=normalized_cycles,
        phase4_ev_promotion_summary=phase4_ev_promotion_summary,
        execution_replay_oos_summary=_mapping(execution_replay_oos_summary),
    )
    development_status = _build_development_status(
        action_plan=action_plan,
        monetization_priority_matrix=monetization_priority_matrix,
        low_priority_sink_segments=low_priority_sink_segments,
        focused_subsegment_rankings=focused_subsegment_rankings,
        safety=safety,
        readiness_blocker_diagnostics=readiness_blocker_diagnostics,
        readiness_blocker_resolution_queue=readiness_blocker_resolution_queue,
        target_runtime_gate_diagnostics=target_runtime_gate_diagnostics,
        canary_evidence_manifest_diagnostics=canary_evidence_manifest_diagnostics,
    )
    execution_replay_oos_summary = dict(execution_replay_oos_summary or _empty_execution_replay_oos_summary())
    phase3_governance_summary = dict(phase3_governance_summary or _empty_phase3_governance_summary())
    phase3_ev_governance_summary = dict(
        phase3_ev_governance_summary or _empty_phase3_ev_governance_summary()
    )
    target_adapter_runtime_gate = target_runtime_gate_diagnostics.get(
        "latest_target_adapter_runtime_gate_status", "missing"
    )
    canary_manifest_gap = _safe_int(canary_evidence_manifest_diagnostics.get("manifest_count")) > 0 and bool(
        _int_list(
            canary_evidence_manifest_diagnostics.get("cycle_ids_without_canary_evidence_manifest")
        )
        or _int_list(
            canary_evidence_manifest_diagnostics.get(
                "manifest_cycle_ids_without_loaded_cycle_artifact"
            )
        )
    )
    phase4_blockers: list[str] = []
    review_scope = _mapping(phase3_ev_governance_summary.get("phase3_ev_review_scope"))
    scope_safe = (
        phase3_ev_governance_summary.get("phase3_ev_governance_advisory_only") is True
        and phase3_ev_governance_summary.get("phase3_ev_governance_not_for_runtime_policy") is True
        and review_scope.get("advisory_only") is True
        and review_scope.get("not_for_runtime_policy") is True
        and review_scope.get("human_review_required_before_policy_change") is True
        and review_scope.get("promotion_authorized") is False
        and review_scope.get("live_execution_authorized") is False
        and review_scope.get("clob_submission_authorized") is False
        and review_scope.get("clob_cancellation_authorized") is False
    )
    if not scope_safe:
        phase4_blockers.append("phase3_ev_scope_flags_unsafe")
    required_reviewer_diagnostics = (
        "phase3_ev_reviewer_evidence_gap_counts",
        "phase3_ev_reviewer_blocked_family_count",
        "phase3_ev_reviewer_status_counts",
        "phase3_ev_reviewer_decision_rows",
        "phase3_ev_reviewer_evidence_gap_matrix",
    )
    if any(key not in phase3_ev_governance_summary for key in required_reviewer_diagnostics):
        phase4_blockers.append("phase3_ev_reviewer_diagnostics_missing")
    if _safe_int(phase3_ev_governance_summary.get("phase3_ev_reviewer_ready_family_count")) <= 0:
        phase4_blockers.append("no_ready_phase3_ev_review_family")
    if _positive_count_tokens(
        _mapping(phase3_ev_governance_summary.get("phase3_ev_reviewer_evidence_gap_counts"))
    ) != "none":
        phase4_blockers.append("phase3_ev_evidence_gaps_present")
    if _safe_int(phase3_ev_governance_summary.get("phase3_ev_reviewer_blocked_family_count")) > 0:
        phase4_blockers.append("phase3_ev_blocked_families_present")
    if _diagnostic_readiness_blocker_families(readiness_blocker_diagnostics) or _diagnostic_readiness_blockers(
        readiness_blocker_diagnostics
    ):
        phase4_blockers.append("monetization_readiness_blockers_present")
    if str(target_adapter_runtime_gate) not in {"disabled", "missing"}:
        phase4_blockers.append("target_runtime_gate_not_disabled")
    if canary_manifest_gap:
        phase4_blockers.append("canary_evidence_manifest_coverage_gap")
    phase4_status = (
        "ready_for_phase4_planning_review_only"
        if not phase4_blockers
        else "blocked_before_phase4_planning"
    )
    phase4_next_action = (
        "open_phase4_execution_readiness_planning_review"
        if not phase4_blockers
        else "repair_phase3_ev_evidence_before_phase4_planning"
    )
    phase3_ev_governance_summary["phase3_ev_pre_phase4_readiness_summary"] = {
        "status": phase4_status,
        "blockers": phase4_blockers,
        "next_action": phase4_next_action,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "phase4_execution_authorized": False,
        "live_execution_authorized": False,
        "promotion_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
        "requires_human_review": True,
        "ready_phase3_ev_review_family_count": _safe_int(
            phase3_ev_governance_summary.get("phase3_ev_reviewer_ready_family_count")
        ),
        "blocked_phase3_ev_family_count": _safe_int(
            phase3_ev_governance_summary.get("phase3_ev_reviewer_blocked_family_count")
        ),
        "roadmap_position": "phase3_to_phase4_readiness_audit",
    }

    return MonetizationOperatorReport(
        version=1,
        advisory_only=True,
        not_for_runtime_policy=True,
        cycle_ids=cycle_ids,
        safety=safety,
        segments=segments,
        candidate_live_canary_segments=candidate_live_canary_segments,
        positive_watch_segments=positive_watch_segments,
        negative_edge_segments=negative_edge_segments,
        noisy_monitor_segments=noisy_monitor_segments,
        insufficient_evidence_segments=insufficient_evidence_segments,
        action_plan=action_plan,
        horizon_drilldowns=horizon_drilldowns,
        best_horizon_watch_segments=best_horizon_watch_segments,
        kill_or_deprioritize_segments=kill_or_deprioritize_segments,
        best_segments=best_segments,
        watch_segments=watch_segments,
        kill_segments=kill_segments,
        canary_blockers=canary_blockers,
        subsegment_drilldowns=subsegment_drilldowns,
        monetization_priority_matrix=monetization_priority_matrix,
        low_priority_sink_segments=low_priority_sink_segments,
        focused_subsegment_rankings=focused_subsegment_rankings,
        focused_subsegment_gaps=focused_subsegment_gaps,
        focused_subsegment_evidence_plan=focused_subsegment_evidence_plan,
        probability_feature_collection_queue=probability_feature_collection_queue,
        out_of_sample_stability=out_of_sample_stability,
        fill_capacity_diagnostics=fill_capacity_diagnostics,
        readiness_blocker_diagnostics=readiness_blocker_diagnostics,
        readiness_blocker_resolution_queue=readiness_blocker_resolution_queue,
        target_runtime_gate_diagnostics=target_runtime_gate_diagnostics,
        canary_evidence_manifest_diagnostics=canary_evidence_manifest_diagnostics,
        development_status=development_status,
        execution_replay_oos_summary=execution_replay_oos_summary,
        phase3_governance_summary=phase3_governance_summary,
        phase3_ev_governance_summary=phase3_ev_governance_summary,
        phase4_ev_promotion_summary=phase4_ev_promotion_summary,
        phase5_paper_monetization_summary=phase5_paper_monetization_summary,
    )


def _fmt_float(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f}{suffix}"


def render_monetization_operator_report_markdown(report: MonetizationOperatorReport, *, top_n: int = 8) -> str:
    payload = report.to_dict()
    lines = [
        "## Monetization operator report",
        f"cycles: {', '.join(str(cycle_id) for cycle_id in report.cycle_ids) or 'none'}",
        f"candidate_live_canary: {len(report.candidate_live_canary_segments)}",
        f"positive_watch: {len(report.positive_watch_segments)}",
        f"negative_edge: {len(report.negative_edge_segments)}",
        f"noisy_monitor: {len(report.noisy_monitor_segments)}",
        f"insufficient_evidence: {len(report.insufficient_evidence_segments)}",
        "",
        "Safety:",
        f"- live_submit_attempts_in_cycle: {report.safety.live_submit_attempts_in_cycle}",
        f"- executions_submitted: {report.safety.executions_submitted}",
        f"- live_allowed: {report.safety.live_allowed}",
        "",
        "Action plan:",
        f"- live_canary_allowed: {str(payload['action_plan']['live_canary_allowed']).lower()}",
        f"- next_action: {payload['action_plan']['next_action']}",
        f"- blockers: {', '.join(payload['action_plan']['blockers'])}",
        "",
        "Readiness blocker diagnostics:",
        "- profitability blocked families: "
        f"{payload['readiness_blocker_diagnostics']['profitability_live_readiness_blocked_family_count']}",
        "- profitability blockers: "
        f"{', '.join(payload['readiness_blocker_diagnostics']['profitability_live_readiness_blockers']) or 'none'}",
        "- window-stability blocked families: "
        f"{payload['readiness_blocker_diagnostics']['window_stability_live_readiness_blocked_family_count']}",
        "- window-stability blockers: "
        f"{', '.join(payload['readiness_blocker_diagnostics']['window_stability_live_readiness_blockers']) or 'none'}",
        "",
        "Readiness blocker resolution queue:",
    ]
    if payload["readiness_blocker_resolution_queue"]:
        for row in payload["readiness_blocker_resolution_queue"][:top_n]:
            lines.append(
                "- "
                f"{row['blocker']}: "
                f"total_families={row['total_blocked_family_count']}; "
                f"sources={','.join(row['source_sections'])}; "
                f"action={row['resolution_action']}; "
                "advisory-only; not runtime policy"
            )
    else:
        lines.append("- none")
    lines.extend(
        [
            "",
            "Target runtime gate diagnostics:",
            "- latest_target_adapter_runtime_gate_status: "
            f"{payload['target_runtime_gate_diagnostics']['latest_target_adapter_runtime_gate_status']}",
            "- enabled_cycles: "
            f"{payload['target_runtime_gate_diagnostics']['cycles_with_target_adapter_runtime_enabled']}",
            "- disabled_cycles: "
            f"{payload['target_runtime_gate_diagnostics']['cycles_with_target_adapter_runtime_disabled']}",
            "- missing_gate_cycles: "
            f"{payload['target_runtime_gate_diagnostics']['cycles_missing_target_adapter_runtime_gate']}",
            "- advisory-only; not runtime policy",
            "",
            "Phase 3 EV governance:",
            f"- candidate_ev_governance_families: {', '.join(payload['phase3_ev_candidate_ev_governance_families']) or 'none'}",
            f"- positive_ev_watch_families: {', '.join(payload['phase3_ev_positive_ev_watch_families']) or 'none'}",
            f"- ev_negative_or_decaying_families: {', '.join(payload['phase3_ev_ev_negative_or_decaying_families']) or 'none'}",
            f"- insufficient_ev_evidence_families: {', '.join(payload['phase3_ev_insufficient_ev_evidence_families']) or 'none'}",
            f"- advisory_only: {str(payload['phase3_ev_governance_advisory_only']).lower()}",
            f"- not_for_runtime_policy: {str(payload['phase3_ev_governance_not_for_runtime_policy']).lower()}",
            "",
            "Phase 3 leaderboard caution notes:",
        ]
    )
    phase3_rows = payload.get("phase3_family_governance_rows", [])
    caution_rows = []
    if isinstance(phase3_rows, Sequence) and not isinstance(phase3_rows, (str, bytes)):
        caution_rows = [
            _mapping(row)
            for row in phase3_rows
            if _string_list(_mapping(row).get("operator_caution_notes"))
        ]
    if caution_rows:
        for row in caution_rows[:top_n]:
            lines.append(
                "- "
                f"{row.get('family', 'unknown')}: "
                f"taxonomy={row.get('strategy_taxonomy_label', 'uncategorized_insufficient_evidence')}; "
                f"notes={','.join(_string_list(row.get('operator_caution_notes')))}; "
                "advisory-only; not runtime policy"
            )
    else:
        lines.append("- none")
    lines.extend(
        [
            "",
            "Phase 3 EV reviewer queue:",
            "- status_counts: "
            f"{_positive_count_tokens(_mapping(payload.get('phase3_ev_reviewer_status_counts')))}",
            "- blocker_group_counts: "
            f"{_positive_count_tokens(_mapping(payload.get('phase3_ev_reviewer_blocker_group_counts')))}",
            "- next_action_counts: "
            f"{_positive_count_tokens(_mapping(payload.get('phase3_ev_reviewer_next_action_counts')))}",
            "- top_blockers: "
            f"{_phase3_ev_top_blocker_tokens(payload.get('phase3_ev_reviewer_top_blockers'))}",
            "- scope: "
            f"{_phase3_ev_review_scope_tokens(payload.get('phase3_ev_review_scope'))}",
            "- evidence_gap_counts: "
            f"{_positive_count_tokens(_mapping(payload.get('phase3_ev_reviewer_evidence_gap_counts')))}",
            "- evidence_gap_matrix: "
            f"{_phase3_ev_evidence_gap_matrix_tokens(payload.get('phase3_ev_reviewer_evidence_gap_matrix'), limit=top_n)}",
            "- wording_guardrail: "
            f"{_phase3_ev_wording_guardrail_tokens()}",
            "- ready_family_count: "
            f"{payload.get('phase3_ev_reviewer_ready_family_count', 0)}",
            "- blocked_family_count: "
            f"{payload.get('phase3_ev_reviewer_blocked_family_count', 0)}",
            "- human_review_required_family_count: "
            f"{payload.get('phase3_ev_reviewer_human_review_required_family_count', 0)}",
        ]
    )
    reviewer_rows = payload.get("phase3_ev_reviewer_decision_rows", [])
    if isinstance(reviewer_rows, Sequence) and not isinstance(reviewer_rows, (str, bytes)) and reviewer_rows:
        for row in reviewer_rows[:top_n]:
            if not isinstance(row, Mapping):
                continue
            blocker_groups = _mapping(row.get("blocker_groups"))
            grouped_tokens = []
            for group_name in (
                "ev",
                "forecast_quality",
                "oos_leakage",
                "semantic_resolution",
                "phase3_readiness",
                "safety_flags",
                "other",
            ):
                blockers = _string_list(blocker_groups.get(group_name))
                if blockers:
                    grouped_tokens.append(f"{group_name}={','.join(blockers)}")
            lines.append(
                "- "
                f"{row.get('family', 'unknown')}: {row.get('reviewer_status', 'blocked_before_review')}; "
                f"label={row.get('ev_governance_label', 'insufficient_ev_evidence')}; "
                f"next={row.get('reviewer_next_action', 'repair_blockers_before_ev_review')}; "
                f"blockers={';'.join(grouped_tokens) or 'none'}; "
                "advisory-only; not runtime policy"
            )
    else:
        lines.append("- none")
    pre_phase4 = _mapping(payload.get("phase3_ev_pre_phase4_readiness_summary"))
    lines.extend(
        [
            "",
            "Pre-Phase 4 readiness audit:",
            f"- status: {pre_phase4.get('status', 'blocked_before_phase4_planning')}",
            "- blockers: "
            f"{', '.join(_string_list(pre_phase4.get('blockers'))) or 'none'}",
            f"- next_action: {pre_phase4.get('next_action', 'repair_phase3_ev_evidence_before_phase4_planning')}",
            "- scope: advisory-only; not runtime policy; no live/promotion/CLOB authorization",
            "- authorizations: "
            f"phase4_execution_authorized={str(pre_phase4.get('phase4_execution_authorized', False)).lower()}; "
            f"live_execution_authorized={str(pre_phase4.get('live_execution_authorized', False)).lower()}; "
            f"promotion_authorized={str(pre_phase4.get('promotion_authorized', False)).lower()}; "
            f"clob_submission_authorized={str(pre_phase4.get('clob_submission_authorized', False)).lower()}; "
            f"clob_cancellation_authorized={str(pre_phase4.get('clob_cancellation_authorized', False)).lower()}",
        ]
    )

    phase4_ev = _mapping(payload.get("phase4_ev_promotion_summary"))
    lines.extend(
        [
            "",
            "Phase 4 EV promotion diagnostics:",
            f"- status: {phase4_ev.get('status', 'phase4_compare_only_no_trusted_ev_evidence')}",
            f"- next_action: {phase4_ev.get('next_action', 'repair_expected_value_evidence_before_alignment_review')}",
            "- counts: "
            f"trusted_ev_rows={_safe_int(phase4_ev.get('trusted_ev_row_count'))}; "
            f"untrusted_or_missing_rows={_safe_int(phase4_ev.get('untrusted_or_missing_row_count'))}; "
            f"current_promotes={_safe_int(phase4_ev.get('current_promotes'))}; "
            f"ev_positive_candidates={_safe_int(phase4_ev.get('positive_candidates'))}; "
            f"overlap={_safe_int(phase4_ev.get('overlap_count'))}; "
            f"mismatches={_safe_int(phase4_ev.get('mismatch_count'))}; "
            f"current_promoted_ev_negative={_safe_int(phase4_ev.get('current_promoted_ev_negative_count'))}; "
            f"ev_positive_not_promoted={_safe_int(phase4_ev.get('positive_not_promoted_count'))}",
            "- blockers: "
            f"{_positive_count_tokens(_mapping(phase4_ev.get('blocker_counts')))}",
            "- positive_family_counts: "
            f"{_positive_count_tokens(_mapping(phase4_ev.get('positive_family_counts')))}",
            "- reviewer_examples: "
            + (
                "; ".join(
                    "cycle={cycle_id} status={status} focus={review_focus} "
                    "current_promoted_ev_negative={current_promoted_ev_negative_count} "
                    "ev_positive_not_promoted={positive_not_promoted_count} "
                    "untrusted_or_missing={untrusted_or_missing_row_count} "
                    "blockers={blockers} positive_families={positive_families}".format(
                        cycle_id=_safe_int(_mapping(example).get("cycle_id")),
                        status=_mapping(example).get("status", "missing"),
                        review_focus=_mapping(example).get("review_focus", "missing"),
                        current_promoted_ev_negative_count=_safe_int(
                            _mapping(example).get("current_promoted_ev_negative_count")
                        ),
                        positive_not_promoted_count=_safe_int(
                            _mapping(example).get("positive_not_promoted_count")
                        ),
                        untrusted_or_missing_row_count=_safe_int(
                            _mapping(example).get("untrusted_or_missing_row_count")
                        ),
                        blockers=_positive_count_tokens(_mapping(_mapping(example).get("blockers"))),
                        positive_families=_positive_count_tokens(
                            _mapping(_mapping(example).get("positive_families"))
                        ),
                    )
                    for example in phase4_ev.get("reviewer_examples", [])
                    if isinstance(example, Mapping)
                )
                or "none"
            ),
            "- regression_fixture_coverage: "
            f"complete={str(_mapping(phase4_ev.get('regression_fixture_summary')).get('coverage_complete', False)).lower()} "
            f"status={_mapping(phase4_ev.get('regression_fixture_summary')).get('coverage_status', 'phase4_ev_regression_fixture_coverage_incomplete')} "
            f"next={_mapping(phase4_ev.get('regression_fixture_summary')).get('next_action', 'add_missing_phase4_regression_fixture_cases')} "
            f"production_like_cycles={_safe_int(_mapping(phase4_ev.get('regression_fixture_summary')).get('production_like_cycle_count'))} "
            f"missing={_list_tokens(_mapping(phase4_ev.get('regression_fixture_summary')).get('missing_cases'))} "
            f"observed={_list_tokens(_mapping(phase4_ev.get('regression_fixture_summary')).get('observed_cases'))}",
            "- operator_closeout_consistency: "
            f"status={_mapping(phase4_ev.get('operator_closeout_consistency_summary')).get('status', 'phase4_ev_operator_closeout_consistent')} "
            f"checked={_safe_int(_mapping(phase4_ev.get('operator_closeout_consistency_summary')).get('checked_cycle_count'))} "
            f"issues={_positive_count_tokens(_mapping(_mapping(phase4_ev.get('operator_closeout_consistency_summary')).get('issue_counts')))} "
            "examples="
            + (
                "; ".join(
                    "cycle={cycle_id} phase4_status={phase4_ev_status} closeout={operator_closeout_status} "
                    "expected={expected_operator_closeout_status} issues={issues}".format(
                        cycle_id=_safe_int(_mapping(example).get("cycle_id")),
                        phase4_ev_status=_mapping(example).get("phase4_ev_status", "missing"),
                        operator_closeout_status=_mapping(example).get(
                            "operator_closeout_status", "missing"
                        ),
                        expected_operator_closeout_status=_mapping(example).get(
                            "expected_operator_closeout_status", "missing"
                        ),
                        issues=_list_tokens(_mapping(example).get("issues")),
                    )
                    for example in _mapping(phase4_ev.get("operator_closeout_consistency_summary")).get(
                        "reviewer_examples", []
                    )
                    if isinstance(example, Mapping)
                )
                or "none"
            ),
            "- generated_artifact_snapshot: "
            f"status={_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('status', 'phase4_ev_generated_artifact_snapshot_consistent')} "
            f"generated={_safe_int(_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('generated_cycle_count'))} "
            f"consistent={_safe_int(_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('consistent_generated_cycle_count'))} "
            f"inconsistent={_safe_int(_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('inconsistent_generated_cycle_count'))} "
            f"latest={_safe_int(_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('latest_cycle_id'))} "
            f"phase4={_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('latest_phase4_ev_status', 'missing')} "
            f"operator={_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('latest_operator_closeout_status', 'missing')} "
            f"issues={_positive_count_tokens(_mapping(_mapping(phase4_ev.get('generated_artifact_snapshot_summary')).get('issue_counts')))}",
            "- phase4_closeout_audit: "
            f"status={_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('status', 'phase4_ev_phase_closeout_blocked')} "
            f"complete={str(_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('closeout_complete', False)).lower()} "
            f"next={_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('next_action', 'repair_phase4_closeout_artifacts_before_collection_claims')} "
            f"blockers={_positive_count_tokens(_mapping(_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('remaining_blocker_counts')))} "
            f"checks={_list_tokens(_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('completed_checks'))}",
            "- phase4_closeout_guardrail: "
            f"forbidden_readiness_wording_present={str(_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('forbidden_readiness_wording_present', False)).lower()}; "
            f"observe_only_collection_allowed={str(_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('observe_only_collection_allowed', False)).lower()}; "
            f"future_live_or_canary_requires_separate_review={str(_mapping(phase4_ev.get('phase_closeout_audit_summary')).get('future_live_or_canary_requires_separate_review', True)).lower()}",
            "- scope: compare-only; advisory-only; not runtime policy; no promotion/live/CLOB authorization",
            "- authorizations: "
            f"phase4_ev_promotion_policy_changed={str(phase4_ev.get('promotion_policy_changed', False)).lower()}; "
            f"phase4_ev_live_execution_authorized={str(phase4_ev.get('live_execution_authorized', False)).lower()}; "
            f"phase4_ev_clob_submission_authorized={str(phase4_ev.get('clob_submission_authorized', False)).lower()}; "
            f"phase4_ev_clob_cancellation_authorized={str(phase4_ev.get('clob_cancellation_authorized', False)).lower()}",
        ]
    )
    lines.extend(
        [
            "",
            "Canary evidence manifest diagnostics:",
            "- manifest_count: "
            f"{payload['canary_evidence_manifest_diagnostics']['manifest_count']}",
            "- latest_manifest_cycle_id: "
            f"{payload['canary_evidence_manifest_diagnostics']['latest_manifest_cycle_id']}",
            "- latest_preflight_operationally_ready: "
            f"{str(payload['canary_evidence_manifest_diagnostics']['latest_preflight_operationally_ready']).lower()}",
            "- latest_target_adapter_runtime_enabled: "
            f"{str(payload['canary_evidence_manifest_diagnostics']['latest_target_adapter_runtime_enabled']).lower()}",
            "- latest_preflight_blockers: "
            f"{', '.join(payload['canary_evidence_manifest_diagnostics']['latest_preflight_blockers']) or 'none'}",
            "- cycles_missing_manifest: "
            f"{', '.join(str(cycle_id) for cycle_id in payload['canary_evidence_manifest_diagnostics']['cycle_ids_without_canary_evidence_manifest']) or 'none'}",
            "- manifests_without_cycle: "
            f"{', '.join(str(cycle_id) for cycle_id in payload['canary_evidence_manifest_diagnostics']['manifest_cycle_ids_without_loaded_cycle_artifact']) or 'none'}",
            "- latest_manifest_matches_latest_cycle: "
            f"{str(payload['canary_evidence_manifest_diagnostics']['latest_manifest_matches_latest_cycle']).lower()}",
            "- advisory-only; not runtime policy",
        ]
    )
    survival_funnel_counts = _mapping(payload.get("execution_replay_oos_survival_funnel_counts"))
    survival_stage_skip_blockers = _mapping(
        payload.get("execution_replay_oos_survival_stage_skip_blocker_counts")
    )
    lines.extend(["", "Execution replay OOS survival funnel:"])
    if survival_funnel_counts:
        for key in (
            "raw_candidate_rows",
            "observed_quote_or_replay_evidence",
            "quote_checked",
            "book_walk_fill_qualified",
            "markout_observed",
            "positive_markout_after_cost",
            "closeout_resolved_after_markout",
            "positive_closeout_after_markout",
        ):
            lines.append(f"- {key}: {_safe_int(survival_funnel_counts.get(key))}")
    else:
        lines.append("- none")
    lines.extend(
        [
            f"- survival_blockers: {_positive_count_tokens(_mapping(payload.get('execution_replay_oos_survival_blocker_counts')))}",
            f"- stage_skip_blockers: {_positive_count_tokens(survival_stage_skip_blockers)}",
            "- scope: advisory-only; not runtime policy; no canary/live authorization",
        ]
    )
    lines.extend(
        [
            "",
            "Development status:",
        f"- stage: {payload['development_status']['stage']}",
        f"- next_engineering_slice: {payload['development_status']['next_engineering_slice']}",
        f"- primary_focus_segments: {', '.join(payload['development_status']['primary_focus_segments']) or 'none'}",
        f"- primary_bottlenecks: {', '.join(payload['development_status']['primary_bottlenecks']) or 'none'}",
        f"- top_readiness_blocker: {payload['development_status'].get('top_readiness_blocker') or 'none'}",
        f"- top_readiness_blocker_action: {payload['development_status'].get('top_readiness_blocker_resolution_action') or 'none'}",
        "- latest_target_adapter_runtime_gate_status: "
        f"{payload['development_status'].get('latest_target_adapter_runtime_gate_status') or 'missing'}",
        f"- operator_todos: {', '.join(payload['development_status'].get('operator_todos', ())) or 'none'}",
        "",
        "Horizon lists:",
        f"- best_segments: {', '.join(row['segment_id'] for row in payload['best_segments']) or 'none'}",
        f"- watch_segments: {', '.join(row['segment_id'] for row in payload['watch_segments']) or 'none'}",
        f"- kill_segments: {', '.join(row['segment_id'] for row in payload['kill_segments']) or 'none'}",
        f"- canary_blockers: {', '.join(payload['canary_blockers'])}",
        "",
            "Top segments:",
        ]
    )
    if not report.segments:
        lines.append("- none")
    for row in report.segments[:top_n]:
        markout_30m = row.latest_markout_mean_bps_by_horizon.get("30m")
        markout_2h = row.latest_markout_mean_bps_by_horizon.get("2h")
        flags = ",".join(row.trend_flags) or "none"
        lines.append(
            "- "
            f"{row.segment_id}: {row.latest_label}; "
            f"samples={row.latest_sample_count}; "
            f"evidence={row.latest_resolved_or_markout_sample_count}; "
            f"30m={_fmt_float(markout_30m, 'bps')}; "
            f"2h={_fmt_float(markout_2h, 'bps')}; "
            f"flags={flags}; "
            f"action={row.recommended_action or 'n/a'}"
        )
    lines.extend(["", "Horizon drilldown:"])
    if not report.horizon_drilldowns:
        lines.append("- none")
    for row in report.horizon_drilldowns[:top_n]:
        blockers = ",".join(row.get("canary_blockers", ())) or "none"
        flags = ",".join(row.get("horizon_drilldown_flags", ())) or "none"
        lines.append(
            "- "
            f"{row['segment_id']}: {row['horizon_edge_label']}; "
            f"best={row['best_exit_horizon'] or 'n/a'}; "
            f"net={_fmt_float(_safe_float(row.get('best_net_markout_mean_bps')), 'bps')}; "
            f"n={row['best_horizon_observed_count']}; "
            f"flags={flags}; "
            f"blockers={blockers}"
        )
    lines.extend(["", "Monetization priority matrix:"])
    if not report.monetization_priority_matrix:
        lines.append("- none")
    for row in report.monetization_priority_matrix[:top_n]:
        flags = ",".join(row.get("rationale_flags", ())) or "none"
        lines.append(
            "- "
            f"{row['priority_tier']} {row['segment_id']}: {row['priority_label']}; "
            f"best={row['best_exit_horizon'] or 'n/a'}; "
            f"net={_fmt_float(_safe_float(row.get('best_net_markout_mean_bps')), 'bps')}; "
            f"n={row['evidence_count']}; "
            f"flags={flags}; "
            f"next={row['operator_next_step']}"
        )
    lines.extend(["", "Out-of-sample stability:"])
    if not report.out_of_sample_stability:
        lines.append("- none")
    for row in report.out_of_sample_stability[:top_n]:
        blockers = ",".join(_string_list(row.get("stability_blockers"))) or "none"
        lines.append(
            "- "
            f"{row['segment_id']}: {row['stability_label']}; "
            f"horizon={row['best_exit_horizon'] or 'n/a'}; "
            f"windows={row['material_window_count']}/{row['min_material_windows']}; "
            f"positive={row['positive_window_count']}; "
            f"not_decaying={str(row['windows_not_decaying']).lower()}; "
            f"blockers={blockers}"
        )
    lines.extend(["", "Fill/capacity diagnostics:"])
    if not report.fill_capacity_diagnostics:
        lines.append("- none")
    for row in report.fill_capacity_diagnostics[:top_n]:
        blockers = ",".join(_string_list(row.get("fill_capacity_blockers"))) or "none"
        lines.append(
            "- "
            f"{row['segment_id']}: {row['fill_capacity_label']}; "
            f"subsegment={row['subsegment_id']}; "
            f"available={row['fill_input_available_count']}; "
            f"weak={row['weak_liquidity_count']}; "
            f"fill_ratio={_fmt_float(_safe_float(row.get('executable_fill_ratio_mean')))}; "
            f"depth_util={_fmt_float(_safe_float(row.get('depth_utilization_mean')))}; "
            f"spread={_fmt_float(_safe_float(row.get('spread_bps_mean')), 'bps')}; "
            f"blockers={blockers}"
        )
    lines.extend(["", "Low-priority sink:"])
    if not report.low_priority_sink_segments:
        lines.append("- none")
    for row in report.low_priority_sink_segments[:top_n]:
        flags = ",".join(row.get("rationale_flags", ())) or "none"
        lines.append(
            "- "
            f"{row['priority_tier']} {row['segment_id']}: {row['sink_label']}; "
            f"collection={row['collection_policy']}; "
            f"best={row['best_exit_horizon'] or 'n/a'}; "
            f"net={_fmt_float(_safe_float(row.get('best_net_markout_mean_bps')), 'bps')}; "
            f"n={row['evidence_count']}; "
            f"flags={flags}; "
            f"next={row['operator_next_step']}"
        )
    lines.extend(["", "Focused subsegment ranking:"])
    if not report.focused_subsegment_rankings:
        lines.append("- none")
    for row in report.focused_subsegment_rankings[:top_n]:
        shadow_best = row.get("best_shadow_outcome_horizon") or "n/a"
        shadow_net = _fmt_float(_safe_float(row.get("best_shadow_outcome_net_markout_bps")), "bps")
        lines.append(
            "- "
            f"{row['parent_priority_tier']} {row['subsegment_id']}: "
            f"candidates={row['candidate_count']}; "
            f"probability_available={row['probability_available_count']}; "
            f"positive_ev={row['positive_ev_count']}; "
            f"shadow_best={shadow_best}; "
            f"shadow_net={shadow_net}; "
            f"intent={row['ranking_intent']}; "
            f"granularity={row['monetization_granularity']}"
        )
    lines.extend(["", "Focused evidence plan:"])
    if not report.focused_subsegment_evidence_plan:
        lines.append("- none")
    for row in report.focused_subsegment_evidence_plan[:top_n]:
        feature_coverage = _mapping(row.get("probability_feature_input_coverage"))
        feature_ready = str(feature_coverage.get("readiness_label", "missing"))
        feature_missing = ",".join(_string_list(row.get("probability_feature_missing_requirements"))) or "none"
        lines.append(
            "- "
            f"{row['parent_priority_tier']} {row['subsegment_id']}: "
            f"action={row['evidence_action']}; "
            f"probability_gap={row['probability_gap_count']}; "
            f"positive_ev={row['positive_ev_count']}; "
            f"shadow_best={row['best_shadow_outcome_horizon'] or 'n/a'}; "
            f"shadow_n={row['best_shadow_outcome_observed_count']}; "
            f"feature_ready={feature_ready}; "
            f"feature_missing={feature_missing}; "
            f"poly_data={_POLYMARKET_FOCUSED_MARKET_DATA_MARKDOWN}"
        )
    lines.extend(["", "Probability feature collection queue:"])
    if not report.probability_feature_collection_queue:
        lines.append("- none")
    for row in report.probability_feature_collection_queue[:top_n]:
        lines.append(
            "- "
            f"{row['parent_priority_tier']} {row['subsegment_id']}: "
            f"action={row['collection_action']}; "
            f"token={row['token_id_asset_id']}; "
            f"condition={row['condition_id']}; "
            f"shadow_best={row['best_shadow_outcome_horizon'] or 'n/a'}; "
            f"shadow_net={_fmt_float(_safe_float(row.get('best_shadow_outcome_net_markout_bps')), 'bps')}; "
            f"probability_gap={row['probability_gap_count']}; "
            f"poly_data={_POLYMARKET_FOCUSED_MARKET_DATA_MARKDOWN}"
        )
    lines.extend(["", "Focused subsegment gaps:"])
    if not report.focused_subsegment_gaps:
        lines.append("- none")
    for row in report.focused_subsegment_gaps[:top_n]:
        lines.append(
            "- "
            f"{row['priority_tier']} {row['segment_id']}: "
            f"gap={row['gap_label']}; "
            f"next={row['operator_next_step']}"
        )
    lines.extend(["", "Subsegment drilldown:"])
    if not report.subsegment_drilldowns:
        lines.append("- none")
    for row in report.subsegment_drilldowns[:top_n]:
        lines.append(
            "- "
            f"{row['subsegment_id']}: "
            f"candidates={row['candidate_count']}; "
            f"probability_available={row['probability_available_count']}; "
            f"positive_ev={row['positive_ev_count']}; "
            f"granularity={row['monetization_granularity']}"
        )
    return "\n".join(lines)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an advisory monetization report from cycle artifacts.")
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--latest-n", type=int, default=6, dest="latest_n")
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    artifacts = load_cycle_artifacts(args.artifacts_dir, latest_n=args.latest_n)
    canary_evidence_manifests = load_canary_evidence_manifests(args.artifacts_dir, latest_n=args.latest_n)
    execution_replay_oos_payload = _build_execution_replay_oos_rollup_payload(
        artifacts_dir=args.artifacts_dir,
        latest_n=args.latest_n,
    )
    execution_replay_oos_summary = _build_execution_replay_oos_summary_from_payload(
        execution_replay_oos_payload
    )
    phase3_governance_summary, phase3_ev_governance_summary = _build_phase3_governance_summaries(
        cycles=artifacts,
        execution_replay_rollup_payload=execution_replay_oos_payload,
    )
    report = build_monetization_operator_report(
        artifacts,
        canary_evidence_manifests=canary_evidence_manifests,
        execution_replay_oos_summary=execution_replay_oos_summary,
        phase3_governance_summary=phase3_governance_summary,
        phase3_ev_governance_summary=phase3_ev_governance_summary,
    )
    if args.format == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(render_monetization_operator_report_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
