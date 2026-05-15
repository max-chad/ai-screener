from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.validation.expected_value import (
    summarize_expected_value_diagnostics,
    summarize_expected_value_input_diagnostics,
)


_CYCLE_FILE_RE = re.compile(r"^cycle-(\d+)\.json$")
_CYCLE_COMPLETION_MARKER_RE = re.compile(r"^cycle-(\d+)\.complete\.json$")
_CANARY_EVIDENCE_FILE_RE = re.compile(r"^canary-evidence-(\d+)\.json$")
_CANARY_EVIDENCE_REQUIRED_FIELDS = (
    "schema_version",
    "advisory_only",
    "not_for_runtime_policy",
    "cycle_id",
    "execution_mode",
    "executor_dry_run",
    "target_adapter_runtime_enabled",
    "preflight_operationally_ready",
    "preflight_blockers",
    "preflight_artifact_path",
    "cycle_artifact_path",
    "cycle_artifact_validated",
    "preflight_artifact_validated",
)

_NUMERIC_TOTAL_FIELDS = (
    "scanned_hypotheses",
    "promoted",
    "monitored",
    "rejected",
    "discovery_markets_primary_count",
    "discovery_markets_event_count",
    "discovery_discovered_total",
    "discovery_usable_bundle_target",
    "discovery_usable_bundle_total",
    "discovery_candidate_budget",
    "discovery_candidate_rows_seen",
    "discovery_duplicate_market_count",
    "discovery_book_probe_attempts",
    "discovery_usable_bundle_shortfall",
    "shadow_counterfactual_current_promotes",
    "shadow_counterfactual_no_global_gate_promotes",
    "shadow_counterfactual_recovered_promotions",
)
_OPTIONAL_NUMERIC_TOTAL_FIELDS = (
    "hyperliquid_observe_row_count",
    "observe_sample_quality_hyperliquid_rows",
    "observe_sample_quality_cross_venue_ev_rows",
    "observe_sample_quality_cross_venue_ev_available",
    "cross_venue_ev_row_count",
    "cross_venue_ev_available_count",
    "cross_venue_ev_unavailable_count",
    "cross_venue_ev_positive_after_cost_count",
    "cross_venue_ev_blocked_count",
    "cross_venue_ev_source_pair_count",
    "cross_venue_ev_source_exact_pair_count",
    "cross_venue_ev_source_opportunity_count",
    "ev_counterfactual_current_promotes",
    "ev_counterfactual_ev_positive_candidates",
    "ev_counterfactual_overlap_count",
    "ev_counterfactual_current_promoted_ev_negative_count",
    "ev_counterfactual_ev_positive_not_promoted_count",
    "phase4_ev_trusted_ev_row_count",
    "phase4_ev_untrusted_or_missing_row_count",
    "phase4_ev_current_promotes",
    "phase4_ev_positive_candidates",
    "phase4_ev_overlap_count",
    "phase4_ev_current_promoted_ev_negative_count",
    "phase4_ev_positive_not_promoted_count",
    "phase4_ev_mismatch_count",
)

_COUNT_MAP_FIELDS = (
    "discovery_drop_reason_counts",
    "discovery_exhaustion_reason_counts",
    "scan_family_counts",
    "scan_source_counts",
    "runtime_shadow_promotion_block_reason_counts",
    "shadow_counterfactual_recovered_family_counts",
    "shadow_counterfactual_still_blocked_reason_counts",
)
_OPTIONAL_COUNT_MAP_FIELDS = (
    "cross_venue_ev_blocked_reason_counts",
    "cross_venue_ev_source_blocked_reason_counts",
    "cross_venue_ev_coverage_reason_counts",
    "observe_sample_quality_cross_venue_coverage_reason_counts",
    "observe_sample_quality_blocker_counts",
    "observe_profitability_calibration_blocker_counts",
    "ev_counterfactual_family_counts",
    "phase4_ev_blocker_counts",
    "phase4_ev_positive_family_counts",
    "endpoint_error_counts",
    "schema_miss_counts",
)
_ALL_NUMERIC_TOTAL_FIELDS = (*_NUMERIC_TOTAL_FIELDS, *_OPTIONAL_NUMERIC_TOTAL_FIELDS)
_ALL_COUNT_MAP_FIELDS = (*_COUNT_MAP_FIELDS, *_OPTIONAL_COUNT_MAP_FIELDS)

_BOOL_FIELDS = ("discovery_budget_exhausted",)
_REQUIRED_SLICE_FIELDS = tuple(sorted({*_NUMERIC_TOTAL_FIELDS, *_BOOL_FIELDS, *_COUNT_MAP_FIELDS}))
_ZERO_EV_TAXONOMY_PRECEDENCE = (
    "artifact_invalid",
    "market_data_missing",
    "schema_invalid",
    "settlement_not_exact",
    "side_polarity_unknown",
    "probability_unavailable",
    "fee_missing_or_fallback",
    "spread_missing_or_invalid",
    "adverse_selection_missing_or_invalid",
    "capacity_missing_or_nonpositive",
    "quote_stale_or_future",
    "fill_replay_unqualified",
    "closeout_pnl_unavailable",
    "after_cost_ev_nonpositive",
    "true_no_edge_after_complete_evidence",
)
_ZERO_EV_BLOCKER_REASON_MAP = {
    "cycle_rollup_evidence_incomplete": "artifact_invalid",
    "no_hyperliquid_rows": "market_data_missing",
    "no_source_pairs": "market_data_missing",
    "no_cross_venue_opportunities": "market_data_missing",
    "no_cross_venue_ev_rows": "market_data_missing",
    "insufficient_cross_venue_ev_rows": "market_data_missing",
    "no_ev_available_evidence": "probability_unavailable",
    "schema_invalid": "schema_invalid",
    "schema_miss": "schema_invalid",
    "non_exact_equivalence": "settlement_not_exact",
    "no_exact_equivalence": "settlement_not_exact",
    "missing_underlying": "settlement_not_exact",
    "missing_target_price": "settlement_not_exact",
    "side_polarity_unknown": "side_polarity_unknown",
    "missing_probability": "probability_unavailable",
    "probability_unavailable": "probability_unavailable",
    "invalid_spot_price": "probability_unavailable",
    "invalid_annualized_volatility": "probability_unavailable",
    "missing_fee": "fee_missing_or_fallback",
    "fee_missing": "fee_missing_or_fallback",
    "fallback_fee": "fee_missing_or_fallback",
    "spread_missing": "spread_missing_or_invalid",
    "invalid_spread": "spread_missing_or_invalid",
    "one_sided_book": "spread_missing_or_invalid",
    "too_wide_spread": "spread_missing_or_invalid",
    "missing_capacity": "capacity_missing_or_nonpositive",
    "capacity_missing": "capacity_missing_or_nonpositive",
    "capacity_nonpositive": "capacity_missing_or_nonpositive",
    "stale_quote": "quote_stale_or_future",
    "future_quote": "quote_stale_or_future",
    "stale_quote_book_timestamp": "quote_stale_or_future",
    "fill_replay_unqualified": "fill_replay_unqualified",
    "closeout_pnl_unavailable": "closeout_pnl_unavailable",
    "negative_after_cost_edge": "after_cost_ev_nonpositive",
    "after_cost_ev_nonpositive": "after_cost_ev_nonpositive",
    "no_positive_after_cost_evidence": "after_cost_ev_nonpositive",
}


_CANDIDATE_COUNT_FIELDS = (
    "discovery_candidate_rows_seen",
    "discovery_usable_bundle_total",
    "scanned_hypotheses",
    "proposed",
    "decisions",
    "decision_traces",
    "journal_entries",
    "promoted",
    "monitored",
    "rejected",
)

_CANDIDATE_IDENTITY_REASON = (
    "cycle artifacts expose decision_traces and journal_entries as counts, not candidate objects"
)

_DRIFT_THROTTLE_RE = re.compile(r"(?:^|[;\s])drift_throttle\s*=\s*([^;\s]+)")


@dataclass(slots=True, frozen=True)
class CycleArtifact:
    cycle_id: int
    path: Path
    payload: Mapping[str, Any]


@dataclass(slots=True, frozen=True)
class CanaryEvidenceManifest:
    cycle_id: int
    path: Path
    payload: Mapping[str, Any]
    target_adapter_runtime_enabled: bool
    preflight_operationally_ready: bool
    cycle_artifact_validated: bool
    preflight_artifact_validated: bool


@dataclass(slots=True, frozen=True)
class CycleArtifactRollup:
    cycle_ids: tuple[int, ...]
    cycle_count: int
    evidence_complete: bool
    missing_fields_by_cycle: Mapping[int, tuple[str, ...]]
    invalid_fields_by_cycle: Mapping[int, tuple[str, ...]]
    duplicate_cycle_ids: tuple[int, ...]
    skipped_artifact_files: tuple[str, ...]
    incomplete_cycle_artifact_skipped_count: int
    scanned_hypotheses: int
    promoted: int
    monitored: int
    rejected: int
    discovery_markets_primary_count: int
    discovery_markets_event_count: int
    discovery_discovered_total: int
    discovery_usable_bundle_target: int
    discovery_usable_bundle_total: int
    discovery_candidate_budget: int
    discovery_candidate_rows_seen: int
    discovery_duplicate_market_count: int
    discovery_book_probe_attempts: int
    discovery_usable_bundle_shortfall: int
    budget_exhausted_cycle_count: int
    usable_shortfall_cycle_count: int
    shadow_counterfactual_current_promotes: int
    shadow_counterfactual_no_global_gate_promotes: int
    shadow_counterfactual_recovered_promotions: int
    hyperliquid_observe_row_count: int
    observe_sample_quality_hyperliquid_rows: int
    observe_sample_quality_cross_venue_ev_rows: int
    observe_sample_quality_cross_venue_ev_available: int
    cross_venue_ev_row_count: int
    cross_venue_ev_available_count: int
    cross_venue_ev_unavailable_count: int
    cross_venue_ev_positive_after_cost_count: int
    cross_venue_ev_blocked_count: int
    cross_venue_ev_source_pair_count: int
    cross_venue_ev_source_exact_pair_count: int
    cross_venue_ev_source_opportunity_count: int
    ev_counterfactual_current_promotes: int
    ev_counterfactual_ev_positive_candidates: int
    ev_counterfactual_overlap_count: int
    ev_counterfactual_current_promoted_ev_negative_count: int
    ev_counterfactual_ev_positive_not_promoted_count: int
    phase4_ev_trusted_ev_row_count: int
    phase4_ev_untrusted_or_missing_row_count: int
    phase4_ev_current_promotes: int
    phase4_ev_positive_candidates: int
    phase4_ev_overlap_count: int
    phase4_ev_current_promoted_ev_negative_count: int
    phase4_ev_positive_not_promoted_count: int
    phase4_ev_mismatch_count: int
    discovery_drop_reason_counts: Mapping[str, int]
    discovery_exhaustion_reason_counts: Mapping[str, int]
    scan_family_counts: Mapping[str, int]
    scan_source_counts: Mapping[str, int]
    runtime_shadow_promotion_block_reason_counts: Mapping[str, int]
    shadow_counterfactual_recovered_family_counts: Mapping[str, int]
    shadow_counterfactual_still_blocked_reason_counts: Mapping[str, int]
    cross_venue_ev_blocked_reason_counts: Mapping[str, int]
    cross_venue_ev_source_blocked_reason_counts: Mapping[str, int]
    cross_venue_ev_coverage_reason_counts: Mapping[str, int]
    observe_sample_quality_cross_venue_coverage_reason_counts: Mapping[str, int]
    observe_sample_quality_blocker_counts: Mapping[str, int]
    observe_profitability_calibration_blocker_counts: Mapping[str, int]
    ev_counterfactual_family_counts: Mapping[str, int]
    phase4_ev_blocker_counts: Mapping[str, int]
    phase4_ev_positive_family_counts: Mapping[str, int]
    endpoint_error_counts: Mapping[str, int]
    schema_miss_counts: Mapping[str, int]
    degradation_trigger_counts: Mapping[str, int]
    quiet_cycle_driver_counts: Mapping[str, int]
    candidate_degradation_drilldown: Mapping[str, object]
    phase4_ev_artifact_rollup_summary: Mapping[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "cycle_ids": list(self.cycle_ids),
            "cycle_count": self.cycle_count,
            "evidence_complete": self.evidence_complete,
            "missing_fields_by_cycle": {
                str(cycle_id): list(fields) for cycle_id, fields in sorted(self.missing_fields_by_cycle.items())
            },
            "invalid_fields_by_cycle": {
                str(cycle_id): list(fields) for cycle_id, fields in sorted(self.invalid_fields_by_cycle.items())
            },
            "duplicate_cycle_ids": list(self.duplicate_cycle_ids),
            "skipped_artifact_files": list(self.skipped_artifact_files),
            "incomplete_cycle_artifact_skipped_count": self.incomplete_cycle_artifact_skipped_count,
            "scanned_hypotheses": self.scanned_hypotheses,
            "promoted": self.promoted,
            "monitored": self.monitored,
            "rejected": self.rejected,
            "discovery_markets_primary_count": self.discovery_markets_primary_count,
            "discovery_markets_event_count": self.discovery_markets_event_count,
            "discovery_discovered_total": self.discovery_discovered_total,
            "discovery_usable_bundle_target": self.discovery_usable_bundle_target,
            "discovery_usable_bundle_total": self.discovery_usable_bundle_total,
            "discovery_candidate_budget": self.discovery_candidate_budget,
            "discovery_candidate_rows_seen": self.discovery_candidate_rows_seen,
            "discovery_duplicate_market_count": self.discovery_duplicate_market_count,
            "discovery_book_probe_attempts": self.discovery_book_probe_attempts,
            "discovery_usable_bundle_shortfall": self.discovery_usable_bundle_shortfall,
            "budget_exhausted_cycle_count": self.budget_exhausted_cycle_count,
            "usable_shortfall_cycle_count": self.usable_shortfall_cycle_count,
            "shadow_counterfactual_current_promotes": self.shadow_counterfactual_current_promotes,
            "shadow_counterfactual_no_global_gate_promotes": self.shadow_counterfactual_no_global_gate_promotes,
            "shadow_counterfactual_recovered_promotions": self.shadow_counterfactual_recovered_promotions,
            "hyperliquid_observe_row_count": self.hyperliquid_observe_row_count,
            "observe_sample_quality_hyperliquid_rows": self.observe_sample_quality_hyperliquid_rows,
            "observe_sample_quality_cross_venue_ev_rows": self.observe_sample_quality_cross_venue_ev_rows,
            "observe_sample_quality_cross_venue_ev_available": (
                self.observe_sample_quality_cross_venue_ev_available
            ),
            "cross_venue_ev_row_count": self.cross_venue_ev_row_count,
            "cross_venue_ev_available_count": self.cross_venue_ev_available_count,
            "cross_venue_ev_unavailable_count": self.cross_venue_ev_unavailable_count,
            "cross_venue_ev_positive_after_cost_count": self.cross_venue_ev_positive_after_cost_count,
            "cross_venue_ev_blocked_count": self.cross_venue_ev_blocked_count,
            "cross_venue_ev_source_pair_count": self.cross_venue_ev_source_pair_count,
            "cross_venue_ev_source_exact_pair_count": self.cross_venue_ev_source_exact_pair_count,
            "cross_venue_ev_source_opportunity_count": self.cross_venue_ev_source_opportunity_count,
            "ev_counterfactual_current_promotes": self.ev_counterfactual_current_promotes,
            "ev_counterfactual_ev_positive_candidates": self.ev_counterfactual_ev_positive_candidates,
            "ev_counterfactual_overlap_count": self.ev_counterfactual_overlap_count,
            "ev_counterfactual_current_promoted_ev_negative_count": (
                self.ev_counterfactual_current_promoted_ev_negative_count
            ),
            "ev_counterfactual_ev_positive_not_promoted_count": (
                self.ev_counterfactual_ev_positive_not_promoted_count
            ),
            "phase4_ev_trusted_ev_row_count": self.phase4_ev_trusted_ev_row_count,
            "phase4_ev_untrusted_or_missing_row_count": self.phase4_ev_untrusted_or_missing_row_count,
            "phase4_ev_current_promotes": self.phase4_ev_current_promotes,
            "phase4_ev_positive_candidates": self.phase4_ev_positive_candidates,
            "phase4_ev_overlap_count": self.phase4_ev_overlap_count,
            "phase4_ev_current_promoted_ev_negative_count": self.phase4_ev_current_promoted_ev_negative_count,
            "phase4_ev_positive_not_promoted_count": self.phase4_ev_positive_not_promoted_count,
            "phase4_ev_mismatch_count": self.phase4_ev_mismatch_count,
            "discovery_drop_reason_counts": dict(self.discovery_drop_reason_counts),
            "discovery_exhaustion_reason_counts": dict(self.discovery_exhaustion_reason_counts),
            "scan_family_counts": dict(self.scan_family_counts),
            "scan_source_counts": dict(self.scan_source_counts),
            "runtime_shadow_promotion_block_reason_counts": dict(self.runtime_shadow_promotion_block_reason_counts),
            "shadow_counterfactual_recovered_family_counts": dict(
                self.shadow_counterfactual_recovered_family_counts
            ),
            "shadow_counterfactual_still_blocked_reason_counts": dict(
                self.shadow_counterfactual_still_blocked_reason_counts
            ),
            "cross_venue_ev_blocked_reason_counts": dict(self.cross_venue_ev_blocked_reason_counts),
            "cross_venue_ev_source_blocked_reason_counts": dict(
                self.cross_venue_ev_source_blocked_reason_counts
            ),
            "cross_venue_ev_coverage_reason_counts": dict(self.cross_venue_ev_coverage_reason_counts),
            "observe_sample_quality_cross_venue_coverage_reason_counts": dict(
                self.observe_sample_quality_cross_venue_coverage_reason_counts
            ),
            "observe_sample_quality_blocker_counts": dict(self.observe_sample_quality_blocker_counts),
            "observe_profitability_calibration_blocker_counts": dict(
                self.observe_profitability_calibration_blocker_counts
            ),
            "ev_counterfactual_family_counts": dict(self.ev_counterfactual_family_counts),
            "phase4_ev_blocker_counts": dict(self.phase4_ev_blocker_counts),
            "phase4_ev_positive_family_counts": dict(self.phase4_ev_positive_family_counts),
            "endpoint_error_counts": dict(self.endpoint_error_counts),
            "schema_miss_counts": dict(self.schema_miss_counts),
            "degradation_trigger_counts": dict(self.degradation_trigger_counts),
            "quiet_cycle_driver_counts": dict(self.quiet_cycle_driver_counts),
            "candidate_degradation_drilldown": dict(self.candidate_degradation_drilldown),
            "phase4_ev_artifact_rollup_summary": dict(self.phase4_ev_artifact_rollup_summary),
            "profitability_gate_dashboard": _build_profitability_gate_dashboard(self),
        }


def _rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def _zero_ev_reason_for_blocker(blocker: str) -> str:
    return _ZERO_EV_BLOCKER_REASON_MAP.get(str(blocker), "schema_invalid")


def _zero_ev_summary(rollup: CycleArtifactRollup, gate_blockers: Sequence[str], blocker_counts: Counter[str]) -> dict[str, object]:
    reason_counts: Counter[str] = Counter()
    for blocker, count in blocker_counts.items():
        reason_counts[_zero_ev_reason_for_blocker(str(blocker))] += int(count)
    if not blocker_counts:
        for blocker in gate_blockers:
            reason = _zero_ev_reason_for_blocker(str(blocker))
            if reason not in reason_counts:
                reason_counts[reason] += 1

    if (
        rollup.evidence_complete
        and rollup.cross_venue_ev_available_count > 0
        and rollup.cross_venue_ev_positive_after_cost_count <= 0
        and not blocker_counts
    ):
        reason_counts.clear()
        reason_counts["true_no_edge_after_complete_evidence"] = rollup.cross_venue_ev_available_count

    if not reason_counts:
        if rollup.cross_venue_ev_row_count <= 0:
            reason_counts["market_data_missing"] = 1
        elif rollup.cross_venue_ev_available_count <= 0:
            reason_counts["probability_unavailable"] = 1
        else:
            reason_counts["after_cost_ev_nonpositive"] = max(1, rollup.cross_venue_ev_available_count)

    primary_reason = next(
        reason for reason in _ZERO_EV_TAXONOMY_PRECEDENCE if reason_counts.get(reason, 0) > 0
    )
    return {
        "primary_reason": primary_reason,
        "secondary_blockers": sorted(str(blocker) for blocker, count in blocker_counts.items() if int(count) > 0),
        "reason_counts": _sorted_positive_counts(reason_counts),
        "taxonomy_precedence": list(_ZERO_EV_TAXONOMY_PRECEDENCE),
        "true_no_edge_after_complete_evidence": primary_reason == "true_no_edge_after_complete_evidence",
    }


def _build_production_quality_requirements(rollup: CycleArtifactRollup, *, hyperliquid_rows: int) -> dict[str, dict[str, object]]:
    independent_day_count = _independent_utc_day_count(rollup.cycle_ids)
    return {
        "hyperliquid_rows": {
            "observed": hyperliquid_rows,
            "required": 500,
            "ready": hyperliquid_rows >= 500,
        },
        "exact_equivalence_candidates": {
            "observed": rollup.cross_venue_ev_source_exact_pair_count,
            "required": 100,
            "ready": rollup.cross_venue_ev_source_exact_pair_count >= 100,
        },
        "ev_complete_opportunities": {
            "observed": rollup.cross_venue_ev_available_count,
            "required": 20,
            "ready": rollup.cross_venue_ev_available_count >= 20,
        },
        "independent_days": {
            "observed": independent_day_count,
            "required": 3,
            "ready": independent_day_count >= 3,
        },
    }


def _independent_utc_day_count(cycle_ids: Iterable[int]) -> int:
    days: set[str] = set()
    for cycle_id in cycle_ids:
        try:
            timestamp = int(cycle_id)
            day = datetime.fromtimestamp(timestamp, tz=timezone.utc).date().isoformat()
        except (OSError, OverflowError, ValueError):
            continue
        days.add(day)
    return len(days)


def _build_profitability_gate_dashboard(rollup: CycleArtifactRollup) -> dict[str, object]:
    hyperliquid_rows = max(rollup.hyperliquid_observe_row_count, rollup.observe_sample_quality_hyperliquid_rows)
    production_quality_requirements = _build_production_quality_requirements(
        rollup,
        hyperliquid_rows=hyperliquid_rows,
    )
    minimum_coverage_gate = {
        "hyperliquid_rows_nonzero": hyperliquid_rows > 0,
        "exact_equivalence_nonzero": rollup.cross_venue_ev_source_exact_pair_count > 0,
        "cross_venue_opportunities_nonzero": rollup.cross_venue_ev_source_opportunity_count > 0,
        "cross_venue_ev_rows_nonzero": rollup.cross_venue_ev_row_count > 0,
        "positive_after_cost_nonzero": rollup.cross_venue_ev_positive_after_cost_count > 0,
    }
    production_quality_targets = {
        "hyperliquid_rows_gte_500": bool(production_quality_requirements["hyperliquid_rows"]["ready"]),
        "exact_equivalence_candidates_gte_100": bool(
            production_quality_requirements["exact_equivalence_candidates"]["ready"]
        ),
        "ev_complete_opportunities_gte_20": bool(production_quality_requirements["ev_complete_opportunities"]["ready"]),
        "independent_days_gte_3": bool(production_quality_requirements["independent_days"]["ready"]),
    }

    blocker_counts: Counter[str] = Counter()
    for reason_counts in (
        rollup.cross_venue_ev_blocked_reason_counts,
        rollup.cross_venue_ev_source_blocked_reason_counts,
        rollup.cross_venue_ev_coverage_reason_counts,
        rollup.observe_sample_quality_cross_venue_coverage_reason_counts,
        rollup.observe_sample_quality_blocker_counts,
        rollup.observe_profitability_calibration_blocker_counts,
    ):
        blocker_counts.update({str(reason): int(count) for reason, count in reason_counts.items() if int(count) > 0})

    gate_blockers: list[str] = []
    if not rollup.evidence_complete:
        gate_blockers.append("cycle_rollup_evidence_incomplete")
    if not minimum_coverage_gate["hyperliquid_rows_nonzero"]:
        gate_blockers.append("no_hyperliquid_rows")
    if rollup.cross_venue_ev_source_pair_count <= 0:
        gate_blockers.append("no_source_pairs")
    if not minimum_coverage_gate["exact_equivalence_nonzero"]:
        gate_blockers.append("no_exact_equivalence")
    if not minimum_coverage_gate["cross_venue_opportunities_nonzero"]:
        gate_blockers.append("no_cross_venue_opportunities")
    if not minimum_coverage_gate["cross_venue_ev_rows_nonzero"]:
        gate_blockers.append("no_cross_venue_ev_rows")
    if rollup.cross_venue_ev_available_count <= 0:
        gate_blockers.append("no_ev_available_evidence")
    if not minimum_coverage_gate["positive_after_cost_nonzero"]:
        gate_blockers.append("no_positive_after_cost_evidence")

    if not gate_blockers and not all(production_quality_targets.values()):
        if not production_quality_targets["hyperliquid_rows_gte_500"]:
            gate_blockers.append("production_hyperliquid_rows_below_target")
        if not production_quality_targets["exact_equivalence_candidates_gte_100"]:
            gate_blockers.append("production_exact_equivalence_below_target")
        if not production_quality_targets["ev_complete_opportunities_gte_20"]:
            gate_blockers.append("production_ev_complete_below_target")
        if not production_quality_targets["independent_days_gte_3"]:
            gate_blockers.append("production_independent_days_below_target")

    if "cycle_rollup_evidence_incomplete" in gate_blockers:
        status = "blocked_cycle_rollup_evidence_incomplete"
        next_action = "repair_cycle_artifact_evidence_before_profitability_interpretation"
    elif "no_hyperliquid_rows" in gate_blockers:
        status = "blocked_no_hyperliquid_rows"
        next_action = "repair_hyperliquid_observe_coverage_before_ev_interpretation"
    elif "no_exact_equivalence" in gate_blockers:
        status = "blocked_no_exact_equivalence"
        next_action = "repair_exact_equivalence_matching_before_ev_interpretation"
    elif "no_cross_venue_ev_rows" in gate_blockers:
        status = "blocked_no_cross_venue_ev_rows"
        next_action = "repair_cross_venue_ev_generation_before_profitability_interpretation"
    elif "no_ev_available_evidence" in gate_blockers:
        status = "blocked_no_ev_available_evidence"
        next_action = "repair_economics_or_coverage_blockers_before_positive_ev_review"
    elif "no_positive_after_cost_evidence" in gate_blockers:
        status = "blocked_no_positive_after_cost_evidence"
        next_action = "collect_or_repair_positive_after_cost_evidence_before_canary_discussion"
    elif any(blocker.startswith("production_") for blocker in gate_blockers):
        status = "blocked_production_quality_targets"
        next_action = "collect_statistically_useful_observe_window_before_oos_or_canary_discussion"
    else:
        status = "advisory_positive_after_cost_evidence_present"
        next_action = "continue_oos_repeatability_and_survival_gates_before_canary_discussion"

    return {
        "version": 1,
        "stage": "stage_0_observe_research",
        "readiness_label": "not_ready_for_canary",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_execution_authorized": False,
        "canary_authorized": False,
        "status": status,
        "next_action": next_action,
        "gate_blockers": gate_blockers,
        "minimum_coverage_gate": minimum_coverage_gate,
        "production_quality_targets": production_quality_targets,
        "production_quality_requirements": production_quality_requirements,
        "funnel": {
            "cycles": rollup.cycle_count,
            "hyperliquid_rows": hyperliquid_rows,
            "source_pairs": rollup.cross_venue_ev_source_pair_count,
            "source_exact_pairs": rollup.cross_venue_ev_source_exact_pair_count,
            "source_opportunities": rollup.cross_venue_ev_source_opportunity_count,
            "cross_venue_ev_rows": rollup.cross_venue_ev_row_count,
            "cross_venue_ev_available": rollup.cross_venue_ev_available_count,
            "cross_venue_ev_positive_after_cost": rollup.cross_venue_ev_positive_after_cost_count,
        },
        "funnel_rates": {
            "exact_pair_rate": _rate(
                rollup.cross_venue_ev_source_exact_pair_count,
                rollup.cross_venue_ev_source_pair_count,
            ),
            "ev_available_rate": _rate(rollup.cross_venue_ev_available_count, rollup.cross_venue_ev_row_count),
            "positive_after_cost_rate": _rate(
                rollup.cross_venue_ev_positive_after_cost_count,
                rollup.cross_venue_ev_available_count,
            ),
        },
        "top_blockers": _sorted_positive_counts(blocker_counts),
        "zero_ev_summary": _zero_ev_summary(rollup, gate_blockers, blocker_counts),
    }


@dataclass(slots=True, frozen=True)
class _CycleArtifactLoadResult:
    artifacts: tuple[CycleArtifact, ...]
    skipped_artifact_files: tuple[str, ...]
    incomplete_cycle_artifact_skipped_count: int = 0


@dataclass(slots=True, frozen=True)
class _JsonObjectLoadResult:
    payload: dict[str, Any] | None
    error_reason: str | None = None


def load_cycle_artifacts(artifacts_dir: str | Path, *, latest_n: int | None = None) -> tuple[CycleArtifact, ...]:
    return _load_cycle_artifacts_with_skips(artifacts_dir, latest_n=latest_n).artifacts


def load_canary_evidence_manifests(
    artifacts_dir: str | Path,
    *,
    latest_n: int | None = None,
) -> tuple[CanaryEvidenceManifest, ...]:
    if latest_n is not None and latest_n <= 0:
        return ()

    manifests: list[CanaryEvidenceManifest] = []
    for manifest_path in Path(artifacts_dir).glob("canary-evidence-*.json"):
        filename_cycle_id = _filename_canary_evidence_cycle_id(manifest_path)
        if filename_cycle_id is None:
            continue

        payload = _load_json_object(manifest_path)
        if payload is None:
            continue

        manifest = _normalize_canary_evidence_manifest(
            manifest_path,
            filename_cycle_id=filename_cycle_id,
            payload=payload,
        )
        if manifest is not None:
            manifests.append(manifest)

    manifests.sort(key=lambda manifest: (manifest.cycle_id, manifest.path.name))
    if latest_n is not None:
        selected_cycle_ids = {manifest.cycle_id for manifest in manifests}
        selected_cycle_ids = set(sorted(selected_cycle_ids)[-latest_n:])
        manifests = [manifest for manifest in manifests if manifest.cycle_id in selected_cycle_ids]
    return tuple(manifests)


def build_cycle_artifact_rollup(
    cycles: Iterable[CycleArtifact | Mapping[str, Any]],
    *,
    skipped_artifact_files: Iterable[str] = (),
) -> CycleArtifactRollup:
    normalized = tuple(_normalize_artifact(cycle, index) for index, cycle in enumerate(cycles))
    artifacts, duplicate_cycle_ids = _dedupe_artifacts(normalized)
    skipped_files = tuple(sorted(str(name) for name in skipped_artifact_files))
    incomplete_cycle_artifact_skipped_count = sum(
        1 for name in skipped_files if str(name).startswith("incomplete_cycle_artifact:")
    )

    missing_fields_by_cycle: dict[int, tuple[str, ...]] = {}
    invalid_fields_by_cycle: dict[int, tuple[str, ...]] = {}
    totals = {field: 0 for field in _ALL_NUMERIC_TOTAL_FIELDS}
    count_maps: dict[str, Counter[str]] = {field: Counter() for field in _ALL_COUNT_MAP_FIELDS}
    degradation_trigger_counts: Counter[str] = Counter()
    budget_exhausted_cycle_count = 0
    usable_shortfall_cycle_count = 0
    quiet_cycle_driver_counts: Counter[str] = Counter()

    for artifact in artifacts:
        payload = artifact.payload
        missing_fields, invalid_fields = _field_evidence_gaps(payload)
        if missing_fields:
            missing_fields_by_cycle[artifact.cycle_id] = missing_fields
        if invalid_fields:
            invalid_fields_by_cycle[artifact.cycle_id] = invalid_fields

        for field in _ALL_NUMERIC_TOTAL_FIELDS:
            totals[field] += _coerce_count(payload.get(field, 0))

        usable_shortfall = _coerce_count(payload.get("discovery_usable_bundle_shortfall", 0))
        if usable_shortfall > 0:
            usable_shortfall_cycle_count += 1

        budget_exhausted = _coerce_bool(payload.get("discovery_budget_exhausted", False))
        if budget_exhausted:
            budget_exhausted_cycle_count += 1

        for field in _ALL_COUNT_MAP_FIELDS:
            count_maps[field].update(_coerce_count_mapping(payload.get(field, {})))
        degradation_trigger_counts.update(_coerce_degradation_trigger_counts(payload.get("degradation_triggers", ())))

        _classify_quiet_cycle(
            payload,
            has_evidence_gap=bool(missing_fields or invalid_fields),
            quiet_cycle_driver_counts=quiet_cycle_driver_counts,
        )

    merged_maps = {field: _sorted_positive_counts(counter) for field, counter in count_maps.items()}
    candidate_drilldown = _build_candidate_degradation_drilldown(artifacts)
    candidate_invalid = (
        candidate_drilldown.get("per_candidate_evidence", {}).get("invalid_candidate_evidence_by_cycle", {})
        if isinstance(candidate_drilldown.get("per_candidate_evidence"), Mapping)
        else {}
    )
    if isinstance(candidate_invalid, Mapping):
        for cycle_id_text, errors in candidate_invalid.items():
            try:
                cycle_id = int(cycle_id_text)
            except (TypeError, ValueError):
                continue
            existing = list(invalid_fields_by_cycle.get(cycle_id, ()))
            if isinstance(errors, Sequence) and not isinstance(errors, (str, bytes, bytearray)):
                existing.extend(f"candidate_evidence:{str(error)}" for error in errors)
            else:
                existing.append(f"candidate_evidence:{str(errors)}")
            invalid_fields_by_cycle[cycle_id] = tuple(sorted(set(existing)))

    phase4_ev_artifact_rollup_summary = _build_phase4_ev_artifact_rollup_summary(artifacts)
    for cycle_id_text, errors in _mapping(
        phase4_ev_artifact_rollup_summary.get("invalid_fields_by_cycle")
    ).items():
        try:
            cycle_id = int(cycle_id_text)
        except (TypeError, ValueError):
            continue
        existing = list(invalid_fields_by_cycle.get(cycle_id, ()))
        if isinstance(errors, Sequence) and not isinstance(errors, (str, bytes, bytearray)):
            existing.extend(str(error) for error in errors)
        else:
            existing.append(str(errors))
        invalid_fields_by_cycle[cycle_id] = tuple(sorted(set(existing)))

    evidence_complete = bool(artifacts) and not (
        missing_fields_by_cycle or invalid_fields_by_cycle or duplicate_cycle_ids or skipped_files
    )
    return CycleArtifactRollup(
        cycle_ids=tuple(artifact.cycle_id for artifact in artifacts),
        cycle_count=len(artifacts),
        evidence_complete=evidence_complete,
        missing_fields_by_cycle=missing_fields_by_cycle,
        invalid_fields_by_cycle=invalid_fields_by_cycle,
        duplicate_cycle_ids=duplicate_cycle_ids,
        skipped_artifact_files=skipped_files,
        incomplete_cycle_artifact_skipped_count=incomplete_cycle_artifact_skipped_count,
        scanned_hypotheses=totals["scanned_hypotheses"],
        promoted=totals["promoted"],
        monitored=totals["monitored"],
        rejected=totals["rejected"],
        discovery_markets_primary_count=totals["discovery_markets_primary_count"],
        discovery_markets_event_count=totals["discovery_markets_event_count"],
        discovery_discovered_total=totals["discovery_discovered_total"],
        discovery_usable_bundle_target=totals["discovery_usable_bundle_target"],
        discovery_usable_bundle_total=totals["discovery_usable_bundle_total"],
        discovery_candidate_budget=totals["discovery_candidate_budget"],
        discovery_candidate_rows_seen=totals["discovery_candidate_rows_seen"],
        discovery_duplicate_market_count=totals["discovery_duplicate_market_count"],
        discovery_book_probe_attempts=totals["discovery_book_probe_attempts"],
        discovery_usable_bundle_shortfall=totals["discovery_usable_bundle_shortfall"],
        budget_exhausted_cycle_count=budget_exhausted_cycle_count,
        usable_shortfall_cycle_count=usable_shortfall_cycle_count,
        shadow_counterfactual_current_promotes=totals["shadow_counterfactual_current_promotes"],
        shadow_counterfactual_no_global_gate_promotes=totals["shadow_counterfactual_no_global_gate_promotes"],
        shadow_counterfactual_recovered_promotions=totals["shadow_counterfactual_recovered_promotions"],
        hyperliquid_observe_row_count=totals["hyperliquid_observe_row_count"],
        observe_sample_quality_hyperliquid_rows=totals["observe_sample_quality_hyperliquid_rows"],
        observe_sample_quality_cross_venue_ev_rows=totals["observe_sample_quality_cross_venue_ev_rows"],
        observe_sample_quality_cross_venue_ev_available=totals[
            "observe_sample_quality_cross_venue_ev_available"
        ],
        cross_venue_ev_row_count=totals["cross_venue_ev_row_count"],
        cross_venue_ev_available_count=totals["cross_venue_ev_available_count"],
        cross_venue_ev_unavailable_count=totals["cross_venue_ev_unavailable_count"],
        cross_venue_ev_positive_after_cost_count=totals["cross_venue_ev_positive_after_cost_count"],
        cross_venue_ev_blocked_count=totals["cross_venue_ev_blocked_count"],
        cross_venue_ev_source_pair_count=totals["cross_venue_ev_source_pair_count"],
        cross_venue_ev_source_exact_pair_count=totals["cross_venue_ev_source_exact_pair_count"],
        cross_venue_ev_source_opportunity_count=totals["cross_venue_ev_source_opportunity_count"],
        ev_counterfactual_current_promotes=totals["ev_counterfactual_current_promotes"],
        ev_counterfactual_ev_positive_candidates=totals["ev_counterfactual_ev_positive_candidates"],
        ev_counterfactual_overlap_count=totals["ev_counterfactual_overlap_count"],
        ev_counterfactual_current_promoted_ev_negative_count=totals[
            "ev_counterfactual_current_promoted_ev_negative_count"
        ],
        ev_counterfactual_ev_positive_not_promoted_count=totals[
            "ev_counterfactual_ev_positive_not_promoted_count"
        ],
        phase4_ev_trusted_ev_row_count=totals["phase4_ev_trusted_ev_row_count"],
        phase4_ev_untrusted_or_missing_row_count=totals["phase4_ev_untrusted_or_missing_row_count"],
        phase4_ev_current_promotes=totals["phase4_ev_current_promotes"],
        phase4_ev_positive_candidates=totals["phase4_ev_positive_candidates"],
        phase4_ev_overlap_count=totals["phase4_ev_overlap_count"],
        phase4_ev_current_promoted_ev_negative_count=totals["phase4_ev_current_promoted_ev_negative_count"],
        phase4_ev_positive_not_promoted_count=totals["phase4_ev_positive_not_promoted_count"],
        phase4_ev_mismatch_count=totals["phase4_ev_mismatch_count"],
        discovery_drop_reason_counts=merged_maps["discovery_drop_reason_counts"],
        discovery_exhaustion_reason_counts=merged_maps["discovery_exhaustion_reason_counts"],
        scan_family_counts=merged_maps["scan_family_counts"],
        scan_source_counts=merged_maps["scan_source_counts"],
        runtime_shadow_promotion_block_reason_counts=merged_maps["runtime_shadow_promotion_block_reason_counts"],
        shadow_counterfactual_recovered_family_counts=merged_maps[
            "shadow_counterfactual_recovered_family_counts"
        ],
        shadow_counterfactual_still_blocked_reason_counts=merged_maps[
            "shadow_counterfactual_still_blocked_reason_counts"
        ],
        cross_venue_ev_blocked_reason_counts=merged_maps["cross_venue_ev_blocked_reason_counts"],
        cross_venue_ev_source_blocked_reason_counts=merged_maps[
            "cross_venue_ev_source_blocked_reason_counts"
        ],
        cross_venue_ev_coverage_reason_counts=merged_maps["cross_venue_ev_coverage_reason_counts"],
        observe_sample_quality_cross_venue_coverage_reason_counts=merged_maps[
            "observe_sample_quality_cross_venue_coverage_reason_counts"
        ],
        observe_sample_quality_blocker_counts=merged_maps["observe_sample_quality_blocker_counts"],
        observe_profitability_calibration_blocker_counts=merged_maps[
            "observe_profitability_calibration_blocker_counts"
        ],
        ev_counterfactual_family_counts=merged_maps["ev_counterfactual_family_counts"],
        phase4_ev_blocker_counts=merged_maps["phase4_ev_blocker_counts"],
        phase4_ev_positive_family_counts=merged_maps["phase4_ev_positive_family_counts"],
        endpoint_error_counts=merged_maps["endpoint_error_counts"],
        schema_miss_counts=merged_maps["schema_miss_counts"],
        degradation_trigger_counts=_sorted_positive_counts(degradation_trigger_counts),
        quiet_cycle_driver_counts=_sorted_positive_counts(quiet_cycle_driver_counts),
        candidate_degradation_drilldown=candidate_drilldown,
        phase4_ev_artifact_rollup_summary=phase4_ev_artifact_rollup_summary,
    )


def rollup_cycle_artifacts(artifacts_dir: str | Path, *, latest_n: int | None = None) -> CycleArtifactRollup:
    loaded = _load_cycle_artifacts_with_skips(artifacts_dir, latest_n=latest_n)
    return build_cycle_artifact_rollup(
        loaded.artifacts,
        skipped_artifact_files=loaded.skipped_artifact_files,
    )


def _load_cycle_artifacts_with_skips(artifacts_dir: str | Path, *, latest_n: int | None = None) -> _CycleArtifactLoadResult:
    if latest_n is not None and latest_n <= 0:
        return _CycleArtifactLoadResult(artifacts=(), skipped_artifact_files=())

    path = Path(artifacts_dir)
    artifacts: list[CycleArtifact] = []
    skipped_files: list[str] = []
    for artifact_path in path.glob("cycle-*.json"):
        if _CYCLE_COMPLETION_MARKER_RE.match(artifact_path.name):
            continue
        filename_cycle_id = _filename_cycle_id(artifact_path)
        if filename_cycle_id is None:
            skipped_files.append(artifact_path.name)
            continue

        payload_result = _load_json_object_with_reason(artifact_path)
        payload = payload_result.payload
        if payload is None:
            skipped_files.append(f"invalid_cycle_artifact:{payload_result.error_reason or 'invalid_json'}:{artifact_path.name}")
            continue

        payload_cycle_id = _coerce_optional_int(payload.get("cycle_id"))
        if payload_cycle_id is not None and payload_cycle_id != filename_cycle_id:
            skipped_files.append(f"cycle_id_mismatch_artifact:{artifact_path.name}")
            continue
        if _cycle_artifact_incomplete(artifact_path, filename_cycle_id, payload):
            skipped_files.append(f"incomplete_cycle_artifact:{artifact_path.name}")
            continue

        artifacts.append(CycleArtifact(cycle_id=filename_cycle_id, path=artifact_path, payload=payload))

    artifacts.sort(key=lambda artifact: (artifact.cycle_id, artifact.path.name))
    if latest_n is not None:
        selected_cycle_ids = {artifact.cycle_id for artifact in artifacts}
        selected_cycle_ids = set(sorted(selected_cycle_ids)[-latest_n:])
        artifacts = [artifact for artifact in artifacts if artifact.cycle_id in selected_cycle_ids]
    return _CycleArtifactLoadResult(artifacts=tuple(artifacts), skipped_artifact_files=tuple(sorted(skipped_files)))


def _cycle_artifact_incomplete(artifact_path: Path, cycle_id: int, payload: Mapping[str, Any]) -> bool:
    if payload.get("cycle_complete") is False:
        return True
    marker_name = payload.get("cycle_completion_marker_path")
    if isinstance(marker_name, str) and marker_name.strip():
        marker_name = marker_name.strip()
        expected_marker_name = f"cycle-{cycle_id}.complete.json"
        if marker_name != expected_marker_name:
            return True
        marker_path = artifact_path.parent / marker_name
        marker_payload = _load_json_object(marker_path)
        if marker_payload is None:
            return True
        if marker_payload.get("schema_version") != 1:
            return True
        if marker_payload.get("marker_schema") != "cycle_completion_marker_v1":
            return True
        if marker_payload.get("cycle_complete") is not True:
            return True
        if _coerce_optional_int(marker_payload.get("cycle_id")) != cycle_id:
            return True
        if marker_payload.get("cycle_artifact_path") != artifact_path.name:
            return True
        try:
            artifact_bytes = artifact_path.read_bytes()
        except OSError:
            return True
        if marker_payload.get("cycle_artifact_sha256") != hashlib.sha256(artifact_bytes).hexdigest():
            return True
        if _coerce_optional_int(marker_payload.get("cycle_artifact_bytes")) != len(artifact_bytes):
            return True
    return False


def _load_json_object(path: Path) -> dict[str, Any] | None:
    return _load_json_object_with_reason(path).payload


def _load_json_object_with_reason(path: Path) -> _JsonObjectLoadResult:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError:
        return _JsonObjectLoadResult(payload=None, error_reason="read_error")
    except UnicodeDecodeError:
        return _JsonObjectLoadResult(payload=None, error_reason="unicode_decode_error")
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError:
        return _JsonObjectLoadResult(payload=None, error_reason="malformed_json")
    if not isinstance(payload, dict):
        return _JsonObjectLoadResult(payload=None, error_reason="non_object_json")
    return _JsonObjectLoadResult(payload=payload)


def _filename_cycle_id(path: Path) -> int | None:
    match = _CYCLE_FILE_RE.match(path.name)
    if match is None:
        return None
    return int(match.group(1))


def _filename_canary_evidence_cycle_id(path: Path) -> int | None:
    match = _CANARY_EVIDENCE_FILE_RE.match(path.name)
    if match is None:
        return None
    return int(match.group(1))


def _normalize_canary_evidence_manifest(
    path: Path,
    *,
    filename_cycle_id: int,
    payload: Mapping[str, Any],
) -> CanaryEvidenceManifest | None:
    if any(field not in payload for field in _CANARY_EVIDENCE_REQUIRED_FIELDS):
        return None
    if _coerce_optional_int(payload.get("schema_version")) != 1:
        return None
    payload_cycle_id = _coerce_optional_int(payload.get("cycle_id"))
    if payload_cycle_id != filename_cycle_id:
        return None
    if payload.get("advisory_only") is not True or payload.get("not_for_runtime_policy") is not True:
        return None
    if not _is_bool_value(payload.get("executor_dry_run")):
        return None
    if not _is_bool_value(payload.get("target_adapter_runtime_enabled")):
        return None
    if not _is_bool_value(payload.get("preflight_operationally_ready")):
        return None
    if payload.get("cycle_artifact_validated") is not True:
        return None
    if payload.get("preflight_artifact_validated") is not True:
        return None
    if not isinstance(payload.get("preflight_blockers"), list):
        return None
    if not isinstance(payload.get("execution_mode"), str) or not payload.get("execution_mode"):
        return None
    if not isinstance(payload.get("preflight_artifact_path"), str) or not payload.get(
        "preflight_artifact_path"
    ):
        return None
    if not isinstance(payload.get("cycle_artifact_path"), str) or not payload.get("cycle_artifact_path"):
        return None

    return CanaryEvidenceManifest(
        cycle_id=filename_cycle_id,
        path=path,
        payload=payload,
        target_adapter_runtime_enabled=payload["target_adapter_runtime_enabled"],
        preflight_operationally_ready=payload["preflight_operationally_ready"],
        cycle_artifact_validated=payload["cycle_artifact_validated"],
        preflight_artifact_validated=payload["preflight_artifact_validated"],
    )


def _normalize_artifact(cycle: CycleArtifact | Mapping[str, Any], index: int) -> CycleArtifact:
    if isinstance(cycle, CycleArtifact):
        return cycle

    cycle_id = _coerce_optional_int(cycle.get("cycle_id"))
    if cycle_id is None:
        cycle_id = index
    return CycleArtifact(cycle_id=cycle_id, path=Path(f"<memory:{index}>"), payload=cycle)


def _dedupe_artifacts(artifacts: Iterable[CycleArtifact]) -> tuple[tuple[CycleArtifact, ...], tuple[int, ...]]:
    selected: list[CycleArtifact] = []
    seen: set[int] = set()
    duplicate_cycle_ids: set[int] = set()
    for artifact in sorted(artifacts, key=lambda item: (item.cycle_id, item.path.name)):
        if artifact.cycle_id in seen:
            duplicate_cycle_ids.add(artifact.cycle_id)
            continue
        seen.add(artifact.cycle_id)
        selected.append(artifact)
    return tuple(selected), tuple(sorted(duplicate_cycle_ids))


_PHASE4_EV_REGRESSION_REQUIRED_CASES = (
    "phase4_compare_only_evidence_blocked",
    "phase4_compare_only_no_trusted_ev_evidence",
    "phase4_compare_only_policy_ev_aligned_for_review",
    "phase4_compare_only_policy_ev_mismatch_detected",
)


_PHASE4_EV_ARTIFACT_NUMERIC_FIELDS = tuple(
    field for field in _OPTIONAL_NUMERIC_TOTAL_FIELDS if field.startswith("phase4_ev_")
)
_PHASE4_EV_ARTIFACT_COUNT_MAP_FIELDS = tuple(
    field for field in _OPTIONAL_COUNT_MAP_FIELDS if field.startswith("phase4_ev_")
)
_PHASE4_EV_ARTIFACT_BOOL_FIELDS = (
    "phase4_ev_compare_only_advisory_only",
    "phase4_ev_not_for_runtime_policy",
    "phase4_ev_promotion_policy_changed",
    "phase4_ev_live_execution_authorized",
    "phase4_ev_clob_submission_authorized",
    "phase4_ev_clob_cancellation_authorized",
)
_PHASE4_EV_ARTIFACT_STATUS_FIELD = "phase4_ev_status"
_PHASE4_EV_ARTIFACT_TEXT_FIELDS = ("phase4_ev_next_action",)


def _build_phase4_ev_artifact_rollup_summary(artifacts: Sequence[CycleArtifact]) -> dict[str, object]:
    status_counts: Counter[str] = Counter()
    blocker_counts: Counter[str] = Counter()
    invalid_fields_by_cycle: dict[str, list[str]] = {}
    stale_status_by_cycle: dict[str, dict[str, str]] = {}
    unsafe_scope_cycle_ids: list[int] = []
    missing_status_cycle_ids: list[int] = []
    production_like_cycle_count = 0
    legacy_cycle_count = 0

    for artifact in artifacts:
        payload = artifact.payload
        if not _phase4_ev_diagnostics_present(payload):
            legacy_cycle_count += 1
            continue

        production_like_cycle_count += 1
        cycle_invalid: list[str] = list(_phase4_ev_malformed_fields(payload))
        source_status = str(payload.get("phase4_ev_status", "")).strip()
        classified_status = _classify_phase4_ev_artifact_status(payload)
        scope_flags_safe = _phase4_ev_scope_flags_safe(payload)

        if not source_status:
            missing_status_cycle_ids.append(artifact.cycle_id)
            blocker_counts["phase4_ev_source_status_missing"] += 1
            cycle_invalid.append("phase4_ev_source_status_missing")
        elif source_status != classified_status and scope_flags_safe:
            stale_status_by_cycle[str(artifact.cycle_id)] = {
                "source_status": source_status,
                "classified_status": classified_status,
            }
            blocker_counts["phase4_ev_source_status_stale"] += 1
            cycle_invalid.append("phase4_ev_source_status_stale")

        if not scope_flags_safe:
            unsafe_scope_cycle_ids.append(artifact.cycle_id)
            blocker_counts["phase4_ev_source_scope_flags_unsafe"] += 1
            cycle_invalid.append("phase4_ev_source_scope_flags_unsafe")

        for key, value in _coerce_count_mapping(payload.get("phase4_ev_blocker_counts", {})).items():
            blocker_counts[key] += value

        if cycle_invalid:
            invalid_fields_by_cycle[str(artifact.cycle_id)] = sorted(set(cycle_invalid))
        status_counts[classified_status] += 1

    observed_cases = tuple(case for case in _PHASE4_EV_REGRESSION_REQUIRED_CASES if status_counts.get(case, 0) > 0)
    missing_cases = tuple(case for case in _PHASE4_EV_REGRESSION_REQUIRED_CASES if status_counts.get(case, 0) <= 0)
    coverage_complete = production_like_cycle_count > 0 and not missing_cases

    if invalid_fields_by_cycle:
        status = "phase4_compare_only_evidence_blocked"
        next_action = "repair_phase4_artifact_rollup_evidence_before_policy_discussion"
    elif production_like_cycle_count <= 0:
        status = "phase4_compare_only_no_phase4_artifact_evidence"
        next_action = "collect_phase4_compare_only_artifacts_before_review"
    elif status_counts.get("phase4_compare_only_evidence_blocked", 0) > 0:
        status = "phase4_compare_only_evidence_blocked"
        next_action = "repair_phase4_artifact_rollup_evidence_before_policy_discussion"
    elif status_counts.get("phase4_compare_only_policy_ev_mismatch_detected", 0) > 0:
        status = "phase4_compare_only_policy_ev_mismatch_detected"
        next_action = "review_ev_policy_alignment_without_changing_runtime_policy"
    elif status_counts.get("phase4_compare_only_no_trusted_ev_evidence", 0) > 0:
        status = "phase4_compare_only_no_trusted_ev_evidence"
        next_action = "repair_expected_value_evidence_before_alignment_review"
    else:
        status = "phase4_compare_only_policy_ev_aligned_for_review"
        next_action = "continue_phase4_artifact_snapshot_regression"

    return {
        "version": 1,
        "status": status,
        "next_action": next_action,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
        "production_like_cycle_count": production_like_cycle_count,
        "legacy_cycle_count": legacy_cycle_count,
        "coverage_complete": coverage_complete,
        "required_cases": list(_PHASE4_EV_REGRESSION_REQUIRED_CASES),
        "observed_cases": list(observed_cases),
        "missing_cases": list(missing_cases),
        "status_counts": _sorted_positive_counts(status_counts),
        "blocker_counts": _sorted_positive_counts(blocker_counts),
        "stale_status_by_cycle": stale_status_by_cycle,
        "unsafe_scope_cycle_ids": sorted(unsafe_scope_cycle_ids),
        "missing_status_cycle_ids": sorted(missing_status_cycle_ids),
        "invalid_fields_by_cycle": invalid_fields_by_cycle,
    }


def _phase4_ev_diagnostics_present(payload: Mapping[str, Any]) -> bool:
    if _phase4_ev_malformed_fields(payload):
        return True
    if _PHASE4_EV_ARTIFACT_STATUS_FIELD in payload:
        return True
    if any(field in payload for field in _PHASE4_EV_ARTIFACT_BOOL_FIELDS):
        return True
    if any(field in payload for field in _PHASE4_EV_ARTIFACT_TEXT_FIELDS):
        return True
    if any(_coerce_count(payload.get(field)) > 0 for field in _PHASE4_EV_ARTIFACT_NUMERIC_FIELDS):
        return True
    return any(
        _coerce_count_mapping(payload.get(field, {}))
        for field in _PHASE4_EV_ARTIFACT_COUNT_MAP_FIELDS
    )


def _phase4_ev_malformed_fields(payload: Mapping[str, Any]) -> tuple[str, ...]:
    malformed: list[str] = []
    for field in _PHASE4_EV_ARTIFACT_NUMERIC_FIELDS:
        if field in payload and not _is_count_value(payload[field]):
            malformed.append(field)
    for field in _PHASE4_EV_ARTIFACT_COUNT_MAP_FIELDS:
        if field in payload and not _is_count_mapping(payload[field]):
            malformed.append(field)
    for field in _PHASE4_EV_ARTIFACT_BOOL_FIELDS:
        if field in payload and not isinstance(payload[field], bool):
            malformed.append(field)
    status = payload.get(_PHASE4_EV_ARTIFACT_STATUS_FIELD)
    if _PHASE4_EV_ARTIFACT_STATUS_FIELD in payload and not isinstance(status, str):
        malformed.append(_PHASE4_EV_ARTIFACT_STATUS_FIELD)
    return tuple(sorted(malformed))


def _classify_phase4_ev_artifact_status(payload: Mapping[str, Any]) -> str:
    blockers = _coerce_count_mapping(payload.get("phase4_ev_blocker_counts", {}))
    untrusted = _coerce_count(payload.get("phase4_ev_untrusted_or_missing_row_count"))
    trusted = _coerce_count(payload.get("phase4_ev_trusted_ev_row_count"))
    mismatch = _coerce_count(payload.get("phase4_ev_mismatch_count"))
    current_promoted_ev_negative = _coerce_count(payload.get("phase4_ev_current_promoted_ev_negative_count"))
    positive_not_promoted = _coerce_count(payload.get("phase4_ev_positive_not_promoted_count"))

    if not _phase4_ev_scope_flags_safe(payload):
        return "phase4_compare_only_evidence_blocked"
    if trusted <= 0:
        return "phase4_compare_only_no_trusted_ev_evidence"
    if blockers or untrusted > 0:
        return "phase4_compare_only_evidence_blocked"
    if mismatch > 0 or current_promoted_ev_negative > 0 or positive_not_promoted > 0:
        return "phase4_compare_only_policy_ev_mismatch_detected"
    return "phase4_compare_only_policy_ev_aligned_for_review"


def _phase4_ev_scope_flags_safe(payload: Mapping[str, Any]) -> bool:
    authorization_keys = (
        "phase4_ev_promotion_policy_changed",
        "phase4_ev_live_execution_authorized",
        "phase4_ev_clob_submission_authorized",
        "phase4_ev_clob_cancellation_authorized",
    )
    return (
        payload.get("phase4_ev_compare_only_advisory_only") is True
        and payload.get("phase4_ev_not_for_runtime_policy") is True
        and all(payload.get(key) is False for key in authorization_keys)
    )


def _mapping(raw: Any) -> Mapping[str, Any]:
    return raw if isinstance(raw, Mapping) else {}


def _field_evidence_gaps(payload: Mapping[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    missing_fields = tuple(field for field in _REQUIRED_SLICE_FIELDS if field not in payload)
    invalid_fields: list[str] = []

    for field in _ALL_NUMERIC_TOTAL_FIELDS:
        if field in payload and not _is_count_value(payload[field]):
            invalid_fields.append(field)
    for field in _BOOL_FIELDS:
        if field in payload and not isinstance(payload[field], bool):
            invalid_fields.append(field)
    for field in _ALL_COUNT_MAP_FIELDS:
        if field in payload and not _is_count_mapping(payload[field]):
            invalid_fields.append(field)

    return missing_fields, tuple(sorted(invalid_fields))


def _coerce_optional_int(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if math.isfinite(raw) and raw.is_integer():
            return int(raw)
        return None
    if isinstance(raw, str):
        value = raw.strip()
        if value and value.lstrip("-").isdigit():
            return int(value)
    return None


def _is_count_value(raw: Any) -> bool:
    value = _coerce_optional_int(raw)
    return value is not None and value >= 0


def _coerce_count(raw: Any) -> int:
    value = _coerce_optional_int(raw)
    if value is None or value <= 0:
        return 0
    return value


def _is_bool_value(raw: Any) -> bool:
    if isinstance(raw, bool):
        return True
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "on", "0", "false", "no", "off"}
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return math.isfinite(float(raw)) and float(raw) in {0.0, 1.0}
    return False


def _coerce_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw) == 1.0
    return False


def _is_count_mapping(raw: Any) -> bool:
    if not isinstance(raw, Mapping):
        return False
    return all(str(key).strip() and _is_count_value(value) for key, value in raw.items())


def _coerce_count_mapping(raw: Any) -> dict[str, int]:
    if not isinstance(raw, Mapping):
        return {}

    counts: dict[str, int] = {}
    for key, value in raw.items():
        normalized_key = str(key).strip()
        if not normalized_key:
            continue
        count = _coerce_count(value)
        if count > 0:
            counts[normalized_key] = count
    return counts


def _coerce_degradation_trigger_counts(raw: Any) -> dict[str, int]:
    if isinstance(raw, Mapping):
        return _coerce_count_mapping(raw)
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return {}

    counts: Counter[str] = Counter()
    for item in raw:
        if isinstance(item, Mapping):
            reason = item.get("reason") or item.get("trigger") or item.get("label")
            count_raw = item.get("count", 1)
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)) and len(item) >= 2:
            reason = item[0]
            count_raw = item[1]
        else:
            continue

        reason_text = str(reason).strip() if reason is not None else ""
        count = _coerce_count(count_raw)
        if reason_text and count > 0:
            counts[reason_text] += count
    return _sorted_positive_counts(counts)


def _build_candidate_degradation_drilldown(artifacts: Sequence[CycleArtifact]) -> dict[str, object]:
    candidate_count_totals = {field: 0 for field in _CANDIDATE_COUNT_FIELDS}
    missing_fields_by_cycle: dict[str, list[str]] = {}
    invalid_fields_by_cycle: dict[str, list[str]] = {}
    cycles: list[dict[str, object]] = []
    field_present_cycle_ids: list[int] = []
    field_absent_cycle_ids: list[int] = []
    invalid_candidate_evidence_by_cycle: dict[str, list[str]] = {}
    duplicate_candidate_keys_by_cycle: dict[str, list[str]] = {}
    candidate_rows: list[dict[str, object]] = []

    for artifact in artifacts:
        payload = artifact.payload
        candidate_counts = _candidate_counts(payload)
        for field, count in candidate_counts.items():
            candidate_count_totals[field] += count

        missing_fields, invalid_fields = _candidate_count_evidence_gaps(payload)
        cycle_id_text = str(artifact.cycle_id)
        if missing_fields:
            missing_fields_by_cycle[cycle_id_text] = list(missing_fields)
        if invalid_fields:
            invalid_fields_by_cycle[cycle_id_text] = list(invalid_fields)

        if "candidate_evidence" in payload:
            field_present_cycle_ids.append(artifact.cycle_id)
            rows, row_errors = _coerce_candidate_evidence_rows(
                payload,
                cycle_id=artifact.cycle_id,
            )
            duplicate_candidate_keys = _duplicate_candidate_keys(rows)
            cycle_errors = list(row_errors)
            if duplicate_candidate_keys:
                duplicate_candidate_keys_by_cycle[cycle_id_text] = duplicate_candidate_keys
                cycle_errors.append("duplicate_candidate_key")
            if cycle_errors:
                invalid_candidate_evidence_by_cycle[cycle_id_text] = sorted(set(cycle_errors))
            candidate_rows.extend(rows)
        else:
            field_absent_cycle_ids.append(artifact.cycle_id)

        raw_degradation_triggers = payload.get("degradation_triggers", ())
        cycles.append(
            {
                "cycle_id": artifact.cycle_id,
                "candidate_counts": candidate_counts,
                "degradation_trigger_counts": _coerce_degradation_trigger_counts(raw_degradation_triggers),
                "degradation_trigger_drilldown": _build_degradation_trigger_drilldown(
                    (raw_degradation_triggers,)
                ),
            }
        )

    per_candidate = _build_per_candidate_evidence_rollup(
        candidate_rows,
        field_present_cycle_ids=field_present_cycle_ids,
        field_absent_cycle_ids=field_absent_cycle_ids,
        invalid_candidate_evidence_by_cycle=invalid_candidate_evidence_by_cycle,
        duplicate_candidate_keys_by_cycle=duplicate_candidate_keys_by_cycle,
    )
    candidate_identity_available = bool(field_present_cycle_ids) and not field_absent_cycle_ids and not invalid_candidate_evidence_by_cycle
    if candidate_identity_available:
        granularity = "per_candidate"
        candidate_identity_reason = "cycle artifacts expose stable candidate_evidence objects"
        candidate_identity_coverage = "complete"
    elif field_present_cycle_ids and invalid_candidate_evidence_by_cycle:
        granularity = "mixed_candidate_counts_and_per_candidate"
        if field_absent_cycle_ids:
            candidate_identity_reason = "some selected cycle artifacts are missing candidate_evidence and some expose invalid candidate_evidence"
            candidate_identity_coverage = "partial_invalid"
        else:
            candidate_identity_reason = "selected cycle artifacts expose candidate_evidence but some rows or schema sentinels are invalid"
            candidate_identity_coverage = "invalid"
    elif field_present_cycle_ids:
        granularity = "mixed_candidate_counts_and_per_candidate"
        candidate_identity_reason = "only some selected cycle artifacts expose stable candidate_evidence objects"
        candidate_identity_coverage = "partial"
    else:
        granularity = "candidate_counts_only"
        candidate_identity_reason = _CANDIDATE_IDENTITY_REASON
        candidate_identity_coverage = "absent"

    return {
        "source": "cycle_artifacts",
        "granularity": granularity,
        "candidate_identity_available": candidate_identity_available,
        "candidate_identity_coverage": candidate_identity_coverage,
        "candidate_identity_reason": candidate_identity_reason,
        "missing_candidate_count_fields_by_cycle": missing_fields_by_cycle,
        "invalid_candidate_count_fields_by_cycle": invalid_fields_by_cycle,
        "candidate_count_totals": candidate_count_totals,
        "degradation_trigger_drilldown": _build_degradation_trigger_drilldown(
            artifact.payload.get("degradation_triggers", ()) for artifact in artifacts
        ),
        "per_candidate_evidence": per_candidate,
        "cycles": cycles,
    }


def _candidate_evidence_text(raw: Any) -> str:
    return str(raw).strip() if raw is not None else ""


def _candidate_evidence_texts(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    sort_values = False
    if isinstance(raw, (str, bytes, bytearray)):
        values = (raw,)
    elif isinstance(raw, (set, frozenset)):
        values = tuple(raw)
        sort_values = True
    elif isinstance(raw, Sequence):
        values = tuple(raw)
    else:
        values = (raw,)

    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _candidate_evidence_text(value)
        if text and text not in seen:
            seen.add(text)
            normalized.append(text)
    if sort_values:
        normalized.sort()
    return tuple(normalized)


def _candidate_evidence_diagnostic(raw: Any) -> object:
    if not isinstance(raw, Mapping):
        return None
    return dict(raw)


def _coerce_candidate_evidence_rows(payload: Mapping[str, Any], *, cycle_id: int) -> tuple[list[dict[str, object]], list[str]]:
    raw = payload.get("candidate_evidence")
    errors: list[str] = []

    if _coerce_count(payload.get("candidate_evidence_version", 0)) != 1:
        errors.append("unsupported_candidate_evidence_version")
    if not _is_bool_value(payload.get("candidate_evidence_available")):
        errors.append("candidate_evidence_available_invalid")
    if not _is_bool_value(payload.get("candidate_evidence_truncated")):
        errors.append("candidate_evidence_truncated_invalid")
    elif _coerce_bool(payload.get("candidate_evidence_truncated")):
        errors.append("candidate_evidence_truncated")

    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return [], sorted(set((*errors, "candidate_evidence_not_list")))

    if not _is_count_value(payload.get("candidate_evidence_count")):
        errors.append("candidate_evidence_count_invalid")
    elif _coerce_count(payload.get("candidate_evidence_count")) != len(raw):
        errors.append("candidate_evidence_count_mismatch")
    if _is_bool_value(payload.get("candidate_evidence_available")) and _coerce_bool(
        payload.get("candidate_evidence_available")
    ) != bool(raw):
        errors.append("candidate_evidence_available_mismatch")

    rows: list[dict[str, object]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            errors.append(f"row_{index}_not_object")
            continue
        candidate_key = _candidate_evidence_text(item.get("candidate_key"))
        hypothesis_id = _candidate_evidence_text(item.get("hypothesis_id"))
        market_id = _candidate_evidence_text(item.get("market_id"))
        family = _candidate_evidence_text(item.get("family"))
        row_errors: list[str] = []
        if not candidate_key:
            row_errors.append(f"row_{index}_missing_candidate_key")
        if not _coerce_bool(item.get("candidate_key_stable", False)):
            row_errors.append(f"row_{index}_unstable_candidate_key")
        if not hypothesis_id:
            row_errors.append(f"row_{index}_missing_hypothesis_id")
        if not market_id:
            row_errors.append(f"row_{index}_missing_market_id")
        if not family:
            row_errors.append(f"row_{index}_missing_family")
        if row_errors:
            errors.extend(row_errors)
            continue
        rows.append(
            {
                "cycle_id": cycle_id,
                "candidate_key": candidate_key,
                "candidate_key_stable": True,
                "hypothesis_id": hypothesis_id,
                "market_id": market_id,
                "token_id": _candidate_evidence_text(item.get("token_id")),
                "family": family,
                "trade_side": _candidate_evidence_text(item.get("trade_side")),
                "source_type": _candidate_evidence_text(item.get("source_type")) or "missing",
                "decision": _candidate_evidence_text(
                    item.get("decision") or item.get("governance_decision") or item.get("validation_decision")
                ),
                "validation_decision": _candidate_evidence_text(item.get("validation_decision")),
                "governance_decision": _candidate_evidence_text(item.get("governance_decision")),
                "degradation_reasons": list(_candidate_evidence_texts(item.get("degradation_reasons"))),
                "promotion_block_reasons": list(_candidate_evidence_texts(item.get("promotion_block_reasons"))),
                "validation_overlay_reasons": list(_candidate_evidence_texts(item.get("validation_overlay_reasons"))),
                "shadow_promotion_eligible": _coerce_bool(item.get("shadow_promotion_eligible", False)),
                "expected_value_diagnostics": _candidate_evidence_diagnostic(
                    item.get("expected_value_diagnostics")
                ),
                "expected_value_input_diagnostics": _candidate_evidence_diagnostic(
                    item.get("expected_value_input_diagnostics")
                ),
            }
        )
    return rows, sorted(set(errors))


def _duplicate_candidate_keys(rows: Sequence[Mapping[str, object]]) -> list[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for row in rows:
        candidate_key = _candidate_evidence_text(row.get("candidate_key"))
        if not candidate_key:
            continue
        if candidate_key in seen:
            duplicates.add(candidate_key)
        else:
            seen.add(candidate_key)
    return sorted(duplicates)


def _build_per_candidate_evidence_rollup(
    rows: Sequence[Mapping[str, object]],
    *,
    field_present_cycle_ids: Sequence[int],
    field_absent_cycle_ids: Sequence[int],
    invalid_candidate_evidence_by_cycle: Mapping[str, Sequence[str]],
    duplicate_candidate_keys_by_cycle: Mapping[str, Sequence[str]],
) -> dict[str, object]:
    decision_counts: Counter[str] = Counter()
    family_counts: Counter[str] = Counter()
    source_type_counts: Counter[str] = Counter()
    candidate_counts_by_cycle: Counter[str] = Counter()
    decision_family_counts: dict[str, Counter[str]] = {}
    promotion_block_reason_counts: Counter[str] = Counter()
    validation_overlay_reason_counts: Counter[str] = Counter()
    trigger_kind_candidate_counts: Counter[str] = Counter()
    drift_throttle_candidate_counts: Counter[str] = Counter()
    degradation_entries: list[dict[str, object]] = []
    degraded_candidate_count = 0

    normalized_candidates = sorted(
        (dict(row) for row in rows),
        key=lambda row: (
            str(row.get("hypothesis_id", "")),
            str(row.get("candidate_key", "")),
            int(row.get("cycle_id", 0) or 0),
        ),
    )
    for row in normalized_candidates:
        cycle_id_text = str(row.get("cycle_id", ""))
        candidate_counts_by_cycle[cycle_id_text] += 1
        decision = _candidate_evidence_text(row.get("decision")) or "missing"
        family = _candidate_evidence_text(row.get("family")) or "missing"
        source_type = _candidate_evidence_text(row.get("source_type")) or "missing"
        decision_counts[decision] += 1
        family_counts[family] += 1
        source_type_counts[source_type] += 1
        decision_family_counts.setdefault(decision, Counter())[family] += 1

        for reason in _candidate_evidence_texts(row.get("promotion_block_reasons")):
            promotion_block_reason_counts[reason] += 1
        for reason in _candidate_evidence_texts(row.get("validation_overlay_reasons")):
            validation_overlay_reason_counts[reason] += 1

        degradation_reasons = _candidate_evidence_texts(row.get("degradation_reasons"))
        if degradation_reasons:
            degraded_candidate_count += 1
        candidate_trigger_kinds: set[str] = set()
        candidate_drift_throttles: set[str] = set()
        for reason in degradation_reasons:
            degradation_entries.append({"reason": reason, "count": 1})
            candidate_trigger_kinds.add(_classify_degradation_trigger_kind(reason))
            drift_throttle = _drift_throttle_bucket(reason)
            if drift_throttle:
                candidate_drift_throttles.add(drift_throttle)
        trigger_kind_candidate_counts.update(candidate_trigger_kinds)
        drift_throttle_candidate_counts.update(candidate_drift_throttles)

    return {
        "artifact_field": "candidate_evidence",
        "field_present_cycle_ids": list(sorted(field_present_cycle_ids)),
        "field_absent_cycle_ids": list(sorted(field_absent_cycle_ids)),
        "invalid_candidate_evidence_by_cycle": {
            str(cycle_id): list(errors)
            for cycle_id, errors in sorted(invalid_candidate_evidence_by_cycle.items())
        },
        "multi_cycle_degradation_analysis": _build_multi_cycle_degradation_analysis(
            normalized_candidates,
            field_present_cycle_ids=field_present_cycle_ids,
            field_absent_cycle_ids=field_absent_cycle_ids,
            invalid_candidate_evidence_by_cycle=invalid_candidate_evidence_by_cycle,
            duplicate_candidate_keys_by_cycle=duplicate_candidate_keys_by_cycle,
        ),
        "expected_value_diagnostics": summarize_expected_value_diagnostics(normalized_candidates),
        "expected_value_input_diagnostics": summarize_expected_value_input_diagnostics(
            normalized_candidates
        ),
        "candidate_count": len(normalized_candidates),
        "degraded_candidate_count": degraded_candidate_count,
        "degradation_reason_count": len(degradation_entries),
        "candidate_counts_by_cycle": _sorted_positive_counts(candidate_counts_by_cycle),
        "decision_counts": _sorted_positive_counts(decision_counts),
        "family_counts": _sorted_positive_counts(family_counts),
        "source_type_counts": _sorted_positive_counts(source_type_counts),
        "decision_family_counts": _sorted_nested_positive_counts(decision_family_counts),
        "promotion_block_reason_counts": _sorted_positive_counts(promotion_block_reason_counts),
        "validation_overlay_reason_counts": _sorted_positive_counts(validation_overlay_reason_counts),
        "degradation_trigger_drilldown": _build_degradation_trigger_drilldown((degradation_entries,)),
        "trigger_kind_candidate_counts": _sorted_positive_counts(trigger_kind_candidate_counts),
        "drift_throttle_candidate_counts": _sorted_positive_counts(drift_throttle_candidate_counts),
        "candidates": normalized_candidates,
    }


def _build_multi_cycle_degradation_analysis(
    rows: Sequence[Mapping[str, object]],
    *,
    field_present_cycle_ids: Sequence[int],
    field_absent_cycle_ids: Sequence[int],
    invalid_candidate_evidence_by_cycle: Mapping[str, Sequence[str]],
    duplicate_candidate_keys_by_cycle: Mapping[str, Sequence[str]],
) -> dict[str, object]:
    selected_cycle_ids = sorted({*field_present_cycle_ids, *field_absent_cycle_ids})
    invalid_cycle_ids = _cycle_id_map_keys(invalid_candidate_evidence_by_cycle)
    analyzed_cycle_ids = sorted(cycle_id for cycle_id in set(field_present_cycle_ids) if cycle_id not in invalid_cycle_ids)
    analyzed_cycle_id_set = set(analyzed_cycle_ids)
    analyzed_rows = [
        row
        for row in rows
        if (_coerce_optional_int(row.get("cycle_id")) or 0) in analyzed_cycle_id_set
    ]

    return {
        "source": "candidate_evidence",
        "coverage": _candidate_evidence_analysis_coverage(
            selected_cycle_ids=selected_cycle_ids,
            field_present_cycle_ids=field_present_cycle_ids,
            analyzed_cycle_ids=analyzed_cycle_ids,
            invalid_candidate_evidence_by_cycle=invalid_candidate_evidence_by_cycle,
        ),
        "comparison_available": len(analyzed_cycle_ids) >= 2,
        "selected_cycle_ids": selected_cycle_ids,
        "field_present_cycle_ids": list(sorted(field_present_cycle_ids)),
        "field_absent_cycle_ids": list(sorted(field_absent_cycle_ids)),
        "analyzed_cycle_ids": analyzed_cycle_ids,
        "invalid_candidate_evidence_by_cycle": _sorted_cycle_sequence_map(
            invalid_candidate_evidence_by_cycle
        ),
        "duplicate_candidate_keys_by_cycle": _sorted_cycle_sequence_map(
            duplicate_candidate_keys_by_cycle
        ),
        "candidate_recurrence_counts": _candidate_recurrence_counts(analyzed_rows),
        "candidate_key_recurrence": _candidate_key_recurrence(analyzed_rows),
        "family_degradation_reason_recurrence": _degradation_reason_recurrence(
            analyzed_rows,
            include_market=False,
        ),
        "market_degradation_reason_recurrence": _degradation_reason_recurrence(
            analyzed_rows,
            include_market=True,
        ),
    }


def _cycle_id_map_keys(raw: Mapping[str, Sequence[str]]) -> set[int]:
    cycle_ids: set[int] = set()
    for cycle_id_text in raw:
        cycle_id = _coerce_optional_int(cycle_id_text)
        if cycle_id is not None:
            cycle_ids.add(cycle_id)
    return cycle_ids


def _sorted_cycle_sequence_map(raw: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    return {
        str(cycle_id): sorted(str(value) for value in values)
        for cycle_id, values in sorted(raw.items(), key=lambda item: _coerce_optional_int(item[0]) or 0)
    }


def _candidate_evidence_analysis_coverage(
    *,
    selected_cycle_ids: Sequence[int],
    field_present_cycle_ids: Sequence[int],
    analyzed_cycle_ids: Sequence[int],
    invalid_candidate_evidence_by_cycle: Mapping[str, Sequence[str]],
) -> str:
    if not selected_cycle_ids or not field_present_cycle_ids:
        return "absent"
    if invalid_candidate_evidence_by_cycle:
        if analyzed_cycle_ids or len(field_present_cycle_ids) < len(selected_cycle_ids):
            return "partial_invalid"
        return "invalid"
    if len(field_present_cycle_ids) < len(selected_cycle_ids):
        return "partial"
    return "complete"


def _candidate_recurrence_counts(rows: Sequence[Mapping[str, object]]) -> dict[str, int]:
    candidate_cycle_ids: dict[str, set[int]] = {}
    degraded_candidate_observation_count = 0
    for row in rows:
        candidate_key = _candidate_evidence_text(row.get("candidate_key"))
        cycle_id = _coerce_optional_int(row.get("cycle_id"))
        if not candidate_key or cycle_id is None:
            continue
        candidate_cycle_ids.setdefault(candidate_key, set()).add(cycle_id)
        if _candidate_evidence_texts(row.get("degradation_reasons")):
            degraded_candidate_observation_count += 1

    recurring_candidate_count = sum(1 for cycle_ids in candidate_cycle_ids.values() if len(cycle_ids) >= 2)
    distinct_candidate_count = len(candidate_cycle_ids)
    return {
        "distinct_candidate_count": distinct_candidate_count,
        "recurring_candidate_count": recurring_candidate_count,
        "single_cycle_candidate_count": distinct_candidate_count - recurring_candidate_count,
        "candidate_observation_count": len(rows),
        "degraded_candidate_observation_count": degraded_candidate_observation_count,
    }


def _candidate_key_recurrence(rows: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    rows_by_candidate_key: dict[str, list[Mapping[str, object]]] = {}
    for row in rows:
        candidate_key = _candidate_evidence_text(row.get("candidate_key"))
        if candidate_key:
            rows_by_candidate_key.setdefault(candidate_key, []).append(row)

    recurrence_rows: list[dict[str, object]] = []
    for candidate_key in sorted(rows_by_candidate_key):
        candidate_rows = sorted(rows_by_candidate_key[candidate_key], key=_candidate_row_sort_key)
        cycle_ids = sorted(
            cycle_id
            for cycle_id in {
                _coerce_optional_int(row.get("cycle_id")) for row in candidate_rows
            }
            if cycle_id is not None
        )
        if len(cycle_ids) < 2:
            continue

        representative = candidate_rows[0]
        decision_counts: Counter[str] = Counter()
        degradation_reason_counts: Counter[str] = Counter()
        trigger_kind_counts: Counter[str] = Counter()
        drift_throttle_counts: Counter[str] = Counter()
        promotion_block_reason_counts: Counter[str] = Counter()
        validation_overlay_reason_counts: Counter[str] = Counter()
        shadow_promotion_eligible_counts: Counter[str] = Counter()
        degraded_cycle_ids: set[int] = set()

        for row in candidate_rows:
            cycle_id = _coerce_optional_int(row.get("cycle_id"))
            decision_counts[_candidate_evidence_text(row.get("decision")) or "missing"] += 1
            shadow_promotion_eligible_counts[
                "true" if _coerce_bool(row.get("shadow_promotion_eligible", False)) else "false"
            ] += 1
            for reason in _candidate_evidence_texts(row.get("promotion_block_reasons")):
                promotion_block_reason_counts[reason] += 1
            for reason in _candidate_evidence_texts(row.get("validation_overlay_reasons")):
                validation_overlay_reason_counts[reason] += 1

            degradation_reasons = _candidate_evidence_texts(row.get("degradation_reasons"))
            if degradation_reasons and cycle_id is not None:
                degraded_cycle_ids.add(cycle_id)
            for reason in degradation_reasons:
                degradation_reason_counts[reason] += 1
                trigger_kind_counts[_classify_degradation_trigger_kind(reason)] += 1
                drift_throttle = _drift_throttle_bucket(reason)
                if drift_throttle:
                    drift_throttle_counts[drift_throttle] += 1

        recurrence_rows.append(
            {
                "candidate_key": candidate_key,
                "cycle_ids": cycle_ids,
                "cycle_count": len(cycle_ids),
                "occurrence_count": len(candidate_rows),
                "degraded_cycle_ids": sorted(degraded_cycle_ids),
                "degraded_cycle_count": len(degraded_cycle_ids),
                "family": _candidate_evidence_text(representative.get("family")) or "missing",
                "market_id": _candidate_evidence_text(representative.get("market_id")) or "missing",
                "hypothesis_id": _candidate_evidence_text(representative.get("hypothesis_id")) or "missing",
                "decision_counts": _sorted_positive_counts(decision_counts),
                "degradation_reason_counts": _sorted_positive_counts(degradation_reason_counts),
                "trigger_kind_counts": _sorted_positive_counts(trigger_kind_counts),
                "drift_throttle_counts": _sorted_positive_counts(drift_throttle_counts),
                "promotion_block_reason_counts": _sorted_positive_counts(promotion_block_reason_counts),
                "validation_overlay_reason_counts": _sorted_positive_counts(validation_overlay_reason_counts),
                "shadow_promotion_eligible_counts": _sorted_positive_counts(shadow_promotion_eligible_counts),
            }
        )
    return recurrence_rows


def _degradation_reason_recurrence(
    rows: Sequence[Mapping[str, object]],
    *,
    include_market: bool,
) -> list[dict[str, object]]:
    groups: dict[tuple[str, ...], dict[str, object]] = {}
    for row in rows:
        cycle_id = _coerce_optional_int(row.get("cycle_id"))
        candidate_key = _candidate_evidence_text(row.get("candidate_key"))
        family = _candidate_evidence_text(row.get("family")) or "missing"
        market_id = _candidate_evidence_text(row.get("market_id")) or "missing"
        if cycle_id is None or not candidate_key:
            continue
        for reason in _candidate_evidence_texts(row.get("degradation_reasons")):
            group_key = (family, market_id, reason) if include_market else (family, reason)
            group = groups.setdefault(
                group_key,
                {
                    "cycle_ids": set(),
                    "candidate_keys": set(),
                    "occurrence_count": 0,
                },
            )
            group["cycle_ids"].add(cycle_id)  # type: ignore[union-attr]
            group["candidate_keys"].add(candidate_key)  # type: ignore[union-attr]
            group["occurrence_count"] = int(group["occurrence_count"]) + 1

    recurrence_rows: list[dict[str, object]] = []
    for group_key in sorted(groups):
        group = groups[group_key]
        cycle_ids = sorted(group["cycle_ids"])  # type: ignore[arg-type]
        if len(cycle_ids) < 2:
            continue

        if include_market:
            family, market_id, reason = group_key
            row: dict[str, object] = {
                "family": family,
                "market_id": market_id,
                "reason": reason,
            }
        else:
            family, reason = group_key
            row = {
                "family": family,
                "reason": reason,
            }

        row.update(
            {
                "cycle_ids": cycle_ids,
                "cycle_count": len(cycle_ids),
                "candidate_count": len(group["candidate_keys"]),  # type: ignore[arg-type]
                "occurrence_count": group["occurrence_count"],
                "trigger_kind": _classify_degradation_trigger_kind(reason),
                "drift_throttle": _degradation_reason_drift_throttle(reason),
            }
        )
        recurrence_rows.append(row)
    return recurrence_rows


def _candidate_row_sort_key(row: Mapping[str, object]) -> tuple[int, str, str, str]:
    return (
        _coerce_optional_int(row.get("cycle_id")) or 0,
        _candidate_evidence_text(row.get("candidate_key")),
        _candidate_evidence_text(row.get("hypothesis_id")),
        _candidate_evidence_text(row.get("market_id")),
    )


def _degradation_reason_drift_throttle(reason: str) -> str:
    drift_throttle = _drift_throttle_bucket(reason)
    if drift_throttle is None:
        return "missing"
    if drift_throttle == "":
        return "invalid"
    return drift_throttle


def _candidate_counts(payload: Mapping[str, Any]) -> dict[str, int]:
    return {field: _coerce_count(payload.get(field, 0)) for field in _CANDIDATE_COUNT_FIELDS}


def _candidate_count_evidence_gaps(payload: Mapping[str, Any]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    missing_fields = tuple(field for field in _CANDIDATE_COUNT_FIELDS if field not in payload)
    invalid_fields = tuple(
        field for field in _CANDIDATE_COUNT_FIELDS if field in payload and not _is_count_value(payload[field])
    )
    return missing_fields, invalid_fields


def _build_degradation_trigger_drilldown(raw_payloads: Iterable[Any]) -> dict[str, object]:
    total_count = 0
    trigger_kind_counts: Counter[str] = Counter()
    drift_throttle_counts: Counter[str] = Counter()
    trigger_kind_drift_throttle_counts: dict[str, Counter[str]] = {}
    malformed_trigger_counts: Counter[str] = Counter()

    for raw in raw_payloads:
        for reason, count_raw in _iter_degradation_trigger_entries(raw, malformed_trigger_counts):
            if not _is_count_value(count_raw):
                malformed_trigger_counts["invalid_count"] += 1
                continue

            count = _coerce_count(count_raw)
            if count <= 0:
                continue

            reason_text = str(reason).strip() if reason is not None else ""
            if not reason_text:
                malformed_trigger_counts["missing_reason"] += count
                continue

            trigger_kind = _classify_degradation_trigger_kind(reason_text)
            total_count += count
            trigger_kind_counts[trigger_kind] += count

            drift_throttle = _drift_throttle_bucket(reason_text)
            if drift_throttle == "":
                malformed_trigger_counts["invalid_drift_throttle"] += count
            elif drift_throttle is not None:
                drift_throttle_counts[drift_throttle] += count
                trigger_kind_drift_throttle_counts.setdefault(trigger_kind, Counter())[drift_throttle] += count

    return {
        "total_count": total_count,
        "trigger_kind_counts": _sorted_positive_counts(trigger_kind_counts),
        "drift_throttle_counts": _sorted_positive_counts(drift_throttle_counts),
        "trigger_kind_drift_throttle_counts": _sorted_nested_positive_counts(
            trigger_kind_drift_throttle_counts
        ),
        "malformed_trigger_counts": _sorted_positive_counts(malformed_trigger_counts),
    }


def _iter_degradation_trigger_entries(
    raw: Any,
    malformed_trigger_counts: Counter[str],
) -> Iterable[tuple[Any, Any]]:
    if isinstance(raw, Mapping):
        for reason, count in raw.items():
            yield reason, count
        return

    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        return

    for item in raw:
        if isinstance(item, Mapping):
            reason = item.get("reason") or item.get("trigger") or item.get("label")
            yield reason, item.get("count", 1)
        elif isinstance(item, Sequence) and not isinstance(item, (str, bytes, bytearray)) and len(item) >= 2:
            yield item[0], item[1]
        else:
            malformed_trigger_counts["invalid_entry"] += 1


def _classify_degradation_trigger_kind(reason: str) -> str:
    normalized = " ".join(reason.lower().split())
    if "monitor_only below monitor threshold" in normalized:
        return "monitor_only_below_monitor_threshold"
    if "monitor_only capped to monitor" in normalized:
        return "monitor_only_capped_to_monitor"
    if "score below monitor threshold" in normalized:
        return "score_below_monitor_threshold"
    if "score met monitor threshold" in normalized:
        return "score_met_monitor_threshold"
    if "score met promote threshold" in normalized:
        return "score_met_promote_threshold"
    return "unknown"


def _drift_throttle_bucket(reason: str) -> str | None:
    match = _DRIFT_THROTTLE_RE.search(reason)
    if match is None:
        return None

    try:
        value = float(match.group(1))
    except ValueError:
        return ""
    if not math.isfinite(value):
        return ""
    return f"{value:.2f}"


def _sorted_nested_positive_counts(counters: Mapping[str, Counter[str]]) -> dict[str, dict[str, int]]:
    return {
        key: _sorted_positive_counts(counter)
        for key, counter in sorted(counters.items())
        if any(count > 0 for count in counter.values())
    }


def _sorted_positive_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}


def _format_bool(value: object) -> str:
    return "true" if value is True else "false" if value is False else str(value)


def _render_profitability_gate_dashboard_markdown(payload: Mapping[str, object]) -> str:
    dashboard = _mapping(payload.get("profitability_gate_dashboard"))
    funnel = _mapping(dashboard.get("funnel"))
    top_blockers = _mapping(dashboard.get("top_blockers"))
    production_requirements = _mapping(dashboard.get("production_quality_requirements"))
    gate_blockers = dashboard.get("gate_blockers", [])
    if not isinstance(gate_blockers, Sequence) or isinstance(gate_blockers, (str, bytes, bytearray)):
        gate_blockers = []

    lines = [
        "## Profitability Gate Dashboard",
        f"Status: {dashboard.get('status', 'missing')}",
        f"Stage: {dashboard.get('stage', 'missing')}",
        f"Readiness label: {dashboard.get('readiness_label', 'missing')}",
        f"Live execution authorized: {_format_bool(dashboard.get('live_execution_authorized'))}",
        f"Canary authorized: {_format_bool(dashboard.get('canary_authorized'))}",
        f"Next action: {dashboard.get('next_action', 'missing')}",
        "",
        "### Funnel",
    ]
    for key in sorted(funnel):
        lines.append(f"- {key}: {funnel[key]}")
    lines.extend(["", "### Production quality requirements"])
    for key in sorted(production_requirements):
        requirement = _mapping(production_requirements.get(key))
        lines.append(
            f"- {key}: {requirement.get('observed', 'missing')}/{requirement.get('required', 'missing')} "
            f"ready={_format_bool(requirement.get('ready'))}"
        )
    if not production_requirements:
        lines.append("- none")
    lines.extend(["", "### Gate blockers"])
    for blocker in gate_blockers:
        lines.append(f"- {blocker}")
    if not gate_blockers:
        lines.append("- none")
    lines.extend(["", "### Top blockers"])
    for key in sorted(top_blockers):
        lines.append(f"- {key}: {top_blockers[key]}")
    if not top_blockers:
        lines.append("- none")
    return "\n".join(lines) + "\n"


def _classify_quiet_cycle(
    payload: Mapping[str, Any],
    *,
    has_evidence_gap: bool,
    quiet_cycle_driver_counts: Counter[str],
) -> None:
    promoted = _coerce_count(payload.get("promoted", 0))
    if promoted > 0:
        return

    drivers: set[str] = set()
    if has_evidence_gap:
        drivers.add("missing_evidence")
    if _coerce_count(payload.get("discovery_usable_bundle_shortfall", 0)) > 0:
        drivers.add("coverage_shortfall")
    if _coerce_bool(payload.get("discovery_budget_exhausted", False)):
        drivers.add("budget_exhausted")

    recovered_promotions = _coerce_count(payload.get("shadow_counterfactual_recovered_promotions", 0))
    if recovered_promotions > 0:
        drivers.add("global_shadow_gate_recoverable")
    if _coerce_count_mapping(payload.get("shadow_counterfactual_still_blocked_reason_counts", {})):
        drivers.add("family_or_other_shadow_blockers")

    degradation_counts = _coerce_degradation_trigger_counts(payload.get("degradation_triggers", ()))
    degradation_reasons = tuple(reason.lower() for reason in degradation_counts)
    if any("drift_throttle" in reason for reason in degradation_reasons):
        drivers.add("drift_throttle")
    if any("monitor_only" in reason for reason in degradation_reasons):
        drivers.add("monitor_only_gate")
    if any(
        "score below monitor threshold" in reason or "score met monitor threshold" in reason
        for reason in degradation_reasons
    ):
        drivers.add("score_below_promote_threshold")

    if not drivers:
        drivers.add("no_promotions_observed")

    quiet_cycle_driver_counts.update(drivers)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Roll up existing cycle artifact JSON files.")
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--latest-n", type=int, default=None, dest="latest_n")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        dest="output_format",
        help="Output format for stdout.",
    )
    parser.add_argument(
        "--strict-evidence",
        action="store_true",
        help="Return a non-zero exit code when selected artifact evidence is incomplete.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    rollup = rollup_cycle_artifacts(args.artifacts_dir, latest_n=args.latest_n)
    payload = rollup.to_dict()
    if args.output_format == "markdown":
        print(_render_profitability_gate_dashboard_markdown(payload), end="")
    else:
        print(json.dumps(payload, indent=args.indent, sort_keys=True))
    if args.strict_evidence and not rollup.evidence_complete:
        print("incomplete cycle artifact evidence", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
