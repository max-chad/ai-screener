#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _latest(root: Path, pattern: str) -> Path | None:
    candidates = [path for path in root.glob(pattern) if path.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name))


def _latest_cycle_artifact(root: Path) -> Path | None:
    candidates = [
        path
        for path in root.glob("cycle-*.json")
        if path.is_file() and not path.name.endswith(".complete.json")
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name))


def _read_json(path: Path | None) -> Mapping[str, Any]:
    if path is None:
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {"_read_error": str(path)}
    return payload if isinstance(payload, Mapping) else {}


def _as_int(payload: Mapping[str, Any], key: str) -> int:
    value = payload.get(key, 0)
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def _snapshot_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _as_float(payload: Mapping[str, Any], key: str) -> float:
    return _snapshot_finite_float(payload.get(key, 0.0)) or 0.0


def _as_dict(payload: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = payload.get(key, {})
    return dict(value) if isinstance(value, Mapping) else {}


def _polymarket_no_edge_reason_counts(payload: Mapping[str, Any]) -> dict[str, int]:
    explicit = _as_dict(payload, "polymarket_outcome_parity_no_edge_reason_counts")
    counts = {
        str(key): int(value)
        for key, value in explicit.items()
        if isinstance(value, int | float) and not isinstance(value, bool) and int(value) > 0
    }
    if counts:
        return dict(sorted(counts.items()))

    no_edge_rows = _as_int(payload, "polymarket_outcome_parity_no_edge_row_count")
    scanned_rows = max(
        _as_int(payload, "polymarket_outcome_parity_scanned_rows"),
        _as_int(payload, "polymarket_outcome_parity_scanned_row_count"),
    )
    if no_edge_rows <= 0 or scanned_rows <= 0:
        return {}
    if _as_float(payload, "polymarket_outcome_parity_scan_max_abs_gap_bps") <= 0.0:
        return {"legacy_zero_executable_parity_gap": no_edge_rows}
    return {"legacy_no_edge_reason_unavailable": no_edge_rows}


def _non_exact_reason_samples(payload: Mapping[str, Any]) -> dict[str, Any]:
    explicit = _as_dict(payload, "non_exact_reason_samples")
    if explicit:
        return explicit
    samples: dict[str, list[dict[str, Any]]] = {}
    rows = payload.get("rows")
    if not isinstance(rows, list):
        return {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        reasons = row.get("equivalence_reasons")
        if not isinstance(reasons, list | tuple):
            continue
        for reason in reasons:
            reason_text = str(reason)
            if len(samples.get(reason_text, [])) >= 3:
                continue
            samples.setdefault(reason_text, []).append(
                {
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "reason": reason_text,
                    "left": row.get("left") if isinstance(row.get("left"), Mapping) else {},
                    "right": row.get("right") if isinstance(row.get("right"), Mapping) else {},
                }
            )
    return {reason: rows for reason, rows in sorted(samples.items())}


def _build_edge_funnel(
    *,
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    hyperliquid_probability: Mapping[str, Any],
    single_venue_inefficiency: Mapping[str, Any],
    cycle_summary: Mapping[str, Any],
) -> dict[str, Any]:
    fee_blocked_rows = max(
        _as_int(cross_venue_outcome_arbitrage, "fee_provenance_blocked_count"),
        _as_int(cross_venue_ev, "fee_provenance_blocked_count"),
    )
    fee_ready_rows = 0
    if bool(cross_venue_outcome_arbitrage.get("fee_provenance_ready", False)) and fee_blocked_rows <= 0:
        fee_ready_rows = _as_int(cross_venue_outcome_arbitrage, "row_count")
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "scanned_hypotheses": _as_int(cycle_summary, "scanned_hypotheses"),
        "proposed_candidates": _as_int(cycle_summary, "proposed_candidates"),
        "rejected_candidates": _as_int(cycle_summary, "rejected_candidates"),
        "single_venue_candidate_rows": _as_int(single_venue_inefficiency, "candidate_rows"),
        "polymarket_outcome_parity_rows": _as_int(single_venue_inefficiency, "polymarket_outcome_parity_rows"),
        "hyperliquid_parity_opportunity_rows": _as_int(
            single_venue_inefficiency,
            "hyperliquid_parity_opportunity_count",
        ),
        "cross_venue_candidate_pairs": _as_int(cross_venue_outcome_arbitrage, "candidate_pair_count"),
        "cross_venue_pairs_after_prefilter": _as_int(cross_venue_outcome_arbitrage, "pair_count"),
        "cross_venue_prefiltered_pairs": _as_int(cross_venue_outcome_arbitrage, "prefiltered_pair_count"),
        "exact_cross_venue_pairs": _as_int(cross_venue_outcome_arbitrage, "exact_pair_count"),
        "probability_available_rows": _as_int(hyperliquid_probability, "available_count"),
        "probability_provenance_ready_rows": _as_int(hyperliquid_probability, "probability_provenance_ready_count"),
        "fee_ready_rows": fee_ready_rows,
        "fee_blocked_rows": fee_blocked_rows,
        "quote_book_freshness_ready": bool(cycle_summary.get("quote_book_freshness_ready", False)),
        "execution_replay_total_rows": _as_int(cycle_summary, "execution_replay_total_count"),
        "execution_replay_fill_qualified_rows": _as_int(cycle_summary, "execution_replay_fill_qualified_count"),
        "ev_available_rows": _as_int(cross_venue_ev, "ev_available_count"),
        "positive_after_cost_rows": _as_int(cross_venue_ev, "positive_after_cost_count"),
    }


def _build_single_venue_inefficiency(
    *,
    cycle_summary: Mapping[str, Any],
    polymarket_outcome_parity: Mapping[str, Any],
    hyperliquid_parity: Mapping[str, Any],
) -> dict[str, Any]:
    scan_family_counts = _as_dict(cycle_summary, "scan_family_counts")
    polymarket_outcome_parity_rows = _as_int(polymarket_outcome_parity, "row_count")
    if polymarket_outcome_parity_rows == 0:
        polymarket_outcome_parity_rows = int(scan_family_counts.get("outcome_parity_mispricing", 0) or 0)
    hyperliquid_parity_opportunity_count = _as_int(hyperliquid_parity, "opportunity_count")
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "polymarket_outcome_parity_artifact_present": bool(polymarket_outcome_parity),
        "polymarket_outcome_parity_rows": polymarket_outcome_parity_rows,
        "polymarket_outcome_parity_market_count": _as_int(polymarket_outcome_parity, "market_count"),
        "polymarket_outcome_parity_underround_count": _as_int(polymarket_outcome_parity, "underround_count"),
        "polymarket_outcome_parity_overround_count": _as_int(polymarket_outcome_parity, "overround_count"),
        "polymarket_outcome_parity_max_abs_gap_bps": _as_float(polymarket_outcome_parity, "max_abs_gap_bps"),
        "polymarket_outcome_parity_total_book_depth_notional": _as_float(
            polymarket_outcome_parity,
            "total_book_depth_notional",
        ),
        "polymarket_outcome_parity_max_book_depth_notional": _as_float(
            polymarket_outcome_parity,
            "max_book_depth_notional",
        ),
        "polymarket_outcome_parity_source_type_counts": _as_dict(
            polymarket_outcome_parity,
            "source_type_counts",
        ),
        "polymarket_outcome_parity_scanned_rows": _as_int(
            cycle_summary,
            "polymarket_outcome_parity_scanned_row_count",
        ),
        "polymarket_outcome_parity_scanned_market_count": _as_int(
            cycle_summary,
            "polymarket_outcome_parity_scanned_market_count",
        ),
        "polymarket_outcome_parity_no_edge_row_count": _as_int(
            cycle_summary,
            "polymarket_outcome_parity_no_edge_row_count",
        ),
        "polymarket_outcome_parity_no_edge_reason_counts": _polymarket_no_edge_reason_counts(
            cycle_summary
        ),
        "polymarket_outcome_parity_scan_max_abs_gap_bps": _as_float(
            cycle_summary,
            "polymarket_outcome_parity_scan_max_abs_gap_bps",
        ),
        "polymarket_outcome_parity_scan_total_book_depth_notional": _as_float(
            cycle_summary,
            "polymarket_outcome_parity_scan_total_book_depth_notional",
        ),
        "polymarket_outcome_parity_scan_source_type_counts": _as_dict(
            cycle_summary,
            "polymarket_outcome_parity_scan_source_type_counts",
        ),
        "polymarket_outcome_parity_evidence_quality_ready": bool(
            polymarket_outcome_parity.get("evidence_quality_ready", False)
        ),
        "polymarket_outcome_parity_evidence_quality_ready_count": _as_int(
            polymarket_outcome_parity,
            "evidence_quality_ready_count",
        ),
        "polymarket_outcome_parity_evidence_quality_blocked_count": _as_int(
            polymarket_outcome_parity,
            "evidence_quality_blocked_count",
        ),
        "polymarket_outcome_parity_evidence_issue_counts": _as_dict(
            polymarket_outcome_parity,
            "evidence_issue_counts",
        ),
        "hyperliquid_parity_pair_count": _as_int(hyperliquid_parity, "pair_count"),
        "hyperliquid_parity_row_count": _as_int(hyperliquid_parity, "row_count"),
        "hyperliquid_parity_opportunity_count": hyperliquid_parity_opportunity_count,
        "hyperliquid_parity_opportunity_type_counts": _as_dict(hyperliquid_parity, "opportunity_type_counts"),
        "hyperliquid_parity_max_after_cost_edge_bps": _as_float(hyperliquid_parity, "max_after_cost_edge_bps"),
        "hyperliquid_parity_total_opportunity_capacity_notional": _as_float(
            hyperliquid_parity,
            "total_opportunity_capacity_notional",
        ),
        "hyperliquid_parity_max_opportunity_capacity_notional": _as_float(
            hyperliquid_parity,
            "max_opportunity_capacity_notional",
        ),
        "hyperliquid_parity_blocked_count": _as_int(hyperliquid_parity, "blocked_count"),
        "hyperliquid_parity_blocked_reason_counts": _as_dict(hyperliquid_parity, "blocked_reason_counts"),
        "hyperliquid_parity_blocked_capacity_notional_min": _as_float(
            hyperliquid_parity,
            "blocked_capacity_notional_min",
        ),
        "hyperliquid_parity_blocked_capacity_notional_max": _as_float(
            hyperliquid_parity,
            "blocked_capacity_notional_max",
        ),
        "candidate_rows": polymarket_outcome_parity_rows + hyperliquid_parity_opportunity_count,
        "preferred_next_research_track": "single_venue_first",
        "cross_venue_still_required_for_locked_arbitrage": True,
    }


def _build_single_venue_evidence_quality(single_venue_inefficiency: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "polymarket_outcome_parity_artifact_present": bool(
            single_venue_inefficiency.get("polymarket_outcome_parity_artifact_present", False)
        ),
        "polymarket_outcome_parity_rows": _as_int(single_venue_inefficiency, "polymarket_outcome_parity_rows"),
        "polymarket_outcome_parity_market_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_market_count",
        ),
        "polymarket_outcome_parity_underround_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_underround_count",
        ),
        "polymarket_outcome_parity_overround_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_overround_count",
        ),
        "polymarket_outcome_parity_max_abs_gap_bps": _as_float(
            single_venue_inefficiency,
            "polymarket_outcome_parity_max_abs_gap_bps",
        ),
        "polymarket_outcome_parity_total_book_depth_notional": _as_float(
            single_venue_inefficiency,
            "polymarket_outcome_parity_total_book_depth_notional",
        ),
        "polymarket_outcome_parity_max_book_depth_notional": _as_float(
            single_venue_inefficiency,
            "polymarket_outcome_parity_max_book_depth_notional",
        ),
        "polymarket_outcome_parity_source_type_counts": _as_dict(
            single_venue_inefficiency,
            "polymarket_outcome_parity_source_type_counts",
        ),
        "polymarket_outcome_parity_scanned_rows": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_scanned_rows",
        ),
        "polymarket_outcome_parity_scanned_market_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_scanned_market_count",
        ),
        "polymarket_outcome_parity_no_edge_row_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_no_edge_row_count",
        ),
        "polymarket_outcome_parity_no_edge_reason_counts": _polymarket_no_edge_reason_counts(
            single_venue_inefficiency
        ),
        "polymarket_outcome_parity_scan_max_abs_gap_bps": _as_float(
            single_venue_inefficiency,
            "polymarket_outcome_parity_scan_max_abs_gap_bps",
        ),
        "polymarket_outcome_parity_scan_total_book_depth_notional": _as_float(
            single_venue_inefficiency,
            "polymarket_outcome_parity_scan_total_book_depth_notional",
        ),
        "polymarket_outcome_parity_scan_source_type_counts": _as_dict(
            single_venue_inefficiency,
            "polymarket_outcome_parity_scan_source_type_counts",
        ),
        "polymarket_outcome_parity_evidence_quality_ready": bool(
            single_venue_inefficiency.get("polymarket_outcome_parity_evidence_quality_ready", False)
        ),
        "polymarket_outcome_parity_evidence_quality_ready_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_evidence_quality_ready_count",
        ),
        "polymarket_outcome_parity_evidence_quality_blocked_count": _as_int(
            single_venue_inefficiency,
            "polymarket_outcome_parity_evidence_quality_blocked_count",
        ),
        "polymarket_outcome_parity_evidence_issue_counts": _as_dict(
            single_venue_inefficiency,
            "polymarket_outcome_parity_evidence_issue_counts",
        ),
        "hyperliquid_parity_opportunity_count": _as_int(
            single_venue_inefficiency,
            "hyperliquid_parity_opportunity_count",
        ),
        "hyperliquid_parity_opportunity_type_counts": _as_dict(
            single_venue_inefficiency,
            "hyperliquid_parity_opportunity_type_counts",
        ),
        "hyperliquid_parity_max_after_cost_edge_bps": _as_float(
            single_venue_inefficiency,
            "hyperliquid_parity_max_after_cost_edge_bps",
        ),
        "hyperliquid_parity_total_opportunity_capacity_notional": _as_float(
            single_venue_inefficiency,
            "hyperliquid_parity_total_opportunity_capacity_notional",
        ),
        "hyperliquid_parity_max_opportunity_capacity_notional": _as_float(
            single_venue_inefficiency,
            "hyperliquid_parity_max_opportunity_capacity_notional",
        ),
        "hyperliquid_parity_blocked_reason_counts": _as_dict(
            single_venue_inefficiency,
            "hyperliquid_parity_blocked_reason_counts",
        ),
        "hyperliquid_parity_blocked_capacity_notional_min": _as_float(
            single_venue_inefficiency,
            "hyperliquid_parity_blocked_capacity_notional_min",
        ),
        "hyperliquid_parity_blocked_capacity_notional_max": _as_float(
            single_venue_inefficiency,
            "hyperliquid_parity_blocked_capacity_notional_max",
        ),
        "candidate_rows": _as_int(single_venue_inefficiency, "candidate_rows"),
        "paper_trade_authorized": False,
        "live_execution_authorized": False,
    }


def _build_single_venue_paper_review(
    *,
    single_venue_inefficiency: Mapping[str, Any],
    cycle_summary: Mapping[str, Any],
    shadow_execution_replay: Mapping[str, Any],
) -> dict[str, Any]:
    blockers: list[str] = []
    if _as_int(single_venue_inefficiency, "candidate_rows") <= 0:
        blockers.append("no_single_venue_candidates")
    if (
        _as_int(single_venue_inefficiency, "polymarket_outcome_parity_scanned_rows") > 0
        and _as_int(single_venue_inefficiency, "polymarket_outcome_parity_rows") <= 0
        and _as_int(single_venue_inefficiency, "polymarket_outcome_parity_no_edge_row_count")
        >= _as_int(single_venue_inefficiency, "polymarket_outcome_parity_scanned_rows")
    ):
        blockers.append("polymarket_outcome_parity_scan_no_edge")
    if _as_int(single_venue_inefficiency, "polymarket_outcome_parity_rows") > 0 and (
        not bool(single_venue_inefficiency.get("polymarket_outcome_parity_artifact_present", False))
        or not bool(single_venue_inefficiency.get("polymarket_outcome_parity_evidence_quality_ready", False))
        or _as_int(single_venue_inefficiency, "polymarket_outcome_parity_evidence_quality_blocked_count") > 0
    ):
        blockers.append("polymarket_outcome_parity_evidence_incomplete")
    if _as_int(single_venue_inefficiency, "hyperliquid_parity_blocked_count") > 0:
        blockers.append("hyperliquid_parity_blockers_present")
    if (
        not bool(cycle_summary.get("quote_book_freshness_ready", False))
        or bool(cycle_summary.get("quote_book_freshness_row_issue_counts"))
        or _as_int(shadow_execution_replay, "quote_freshness_blocked_count") > 0
    ):
        blockers.append("single_venue_quote_book_freshness_not_ready")
    if _as_int(cycle_summary, "execution_replay_fill_qualified_count") <= 0:
        blockers.append("single_venue_execution_replay_no_fill_qualified_rows")
    if _as_int(cycle_summary, "live_submit_attempts_in_cycle") > 0 or _as_int(cycle_summary, "executions_submitted") > 0:
        blockers.append("unexpected_live_execution_activity")

    blocker_details: dict[str, Any] = {}
    if "no_single_venue_candidates" in blockers:
        blocker_details["no_single_venue_candidates"] = {
            "candidate_rows": _as_int(single_venue_inefficiency, "candidate_rows"),
            "polymarket_outcome_parity_rows": _as_int(
                single_venue_inefficiency, "polymarket_outcome_parity_rows"
            ),
            "hyperliquid_parity_opportunity_count": _as_int(
                single_venue_inefficiency, "hyperliquid_parity_opportunity_count"
            ),
        }
    if "polymarket_outcome_parity_scan_no_edge" in blockers:
        blocker_details["polymarket_outcome_parity_scan_no_edge"] = {
            "scanned_rows": _as_int(single_venue_inefficiency, "polymarket_outcome_parity_scanned_rows"),
            "scanned_market_count": _as_int(
                single_venue_inefficiency, "polymarket_outcome_parity_scanned_market_count"
            ),
            "no_edge_row_count": _as_int(
                single_venue_inefficiency, "polymarket_outcome_parity_no_edge_row_count"
            ),
            "no_edge_reason_counts": _as_dict(
                single_venue_inefficiency, "polymarket_outcome_parity_no_edge_reason_counts"
            ),
            "scan_max_abs_gap_bps": _as_float(
                single_venue_inefficiency, "polymarket_outcome_parity_scan_max_abs_gap_bps"
            ),
            "scan_total_book_depth_notional": _as_float(
                single_venue_inefficiency, "polymarket_outcome_parity_scan_total_book_depth_notional"
            ),
        }
    if "polymarket_outcome_parity_evidence_incomplete" in blockers:
        blocker_details["polymarket_outcome_parity_evidence_incomplete"] = {
            "artifact_present": bool(
                single_venue_inefficiency.get("polymarket_outcome_parity_artifact_present", False)
            ),
            "evidence_quality_ready": bool(
                single_venue_inefficiency.get("polymarket_outcome_parity_evidence_quality_ready", False)
            ),
            "evidence_quality_blocked_count": _as_int(
                single_venue_inefficiency, "polymarket_outcome_parity_evidence_quality_blocked_count"
            ),
            "evidence_issue_counts": _as_dict(
                single_venue_inefficiency, "polymarket_outcome_parity_evidence_issue_counts"
            ),
        }
    if "hyperliquid_parity_blockers_present" in blockers:
        blocker_details["hyperliquid_parity_blockers_present"] = {
            "blocked_count": _as_int(single_venue_inefficiency, "hyperliquid_parity_blocked_count"),
            "blocked_reason_counts": _as_dict(
                single_venue_inefficiency, "hyperliquid_parity_blocked_reason_counts"
            ),
        }
    if "single_venue_quote_book_freshness_not_ready" in blockers:
        blocker_details["single_venue_quote_book_freshness_not_ready"] = {
            "quote_book_freshness_ready": bool(cycle_summary.get("quote_book_freshness_ready", False)),
            "quote_book_freshness_row_issue_counts": _as_dict(
                cycle_summary, "quote_book_freshness_row_issue_counts"
            ),
            "shadow_quote_freshness_blocked_count": _as_int(
                shadow_execution_replay, "quote_freshness_blocked_count"
            ),
        }
    if "single_venue_execution_replay_no_fill_qualified_rows" in blockers:
        blocker_details["single_venue_execution_replay_no_fill_qualified_rows"] = {
            "execution_replay_total_count": _as_int(cycle_summary, "execution_replay_total_count"),
            "execution_replay_fill_qualified_count": _as_int(
                cycle_summary, "execution_replay_fill_qualified_count"
            ),
        }
    if "unexpected_live_execution_activity" in blockers:
        blocker_details["unexpected_live_execution_activity"] = {
            "live_submit_attempts_in_cycle": _as_int(cycle_summary, "live_submit_attempts_in_cycle"),
            "executions_submitted": _as_int(cycle_summary, "executions_submitted"),
        }

    status = "blocked_before_single_venue_paper_funnel_review" if blockers else "ready_for_single_venue_paper_funnel_review"
    if "unexpected_live_execution_activity" in blockers:
        recommended_next_action = "investigate_unexpected_live_execution_activity"
    elif "no_single_venue_candidates" in blockers and "polymarket_outcome_parity_scan_no_edge" in blockers:
        recommended_next_action = "expand_or_recalibrate_polymarket_parity_discovery"
    elif "no_single_venue_candidates" in blockers:
        recommended_next_action = "expand_single_venue_discovery"
    elif any(
        blocker in blockers
        for blocker in (
            "polymarket_outcome_parity_evidence_incomplete",
            "hyperliquid_parity_blockers_present",
            "single_venue_quote_book_freshness_not_ready",
        )
    ):
        recommended_next_action = "fix_single_venue_book_quality"
    elif blockers:
        recommended_next_action = "add_single_venue_fill_replay_evidence"
    else:
        recommended_next_action = "review_single_venue_paper_funnel_advisory_only"

    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_execution_authorized": False,
        "paper_execution_authorized": False,
        "runtime_policy_changed": False,
        "status": status,
        "can_review_single_venue_paper_funnel": not blockers,
        "blockers": blockers,
        "blocker_details": blocker_details,
        "recommended_next_action": recommended_next_action,
        "cross_venue_still_required_for_locked_arbitrage": True,
    }


def _top_counts(payload: Mapping[str, Any], key: str, *, limit: int = 5) -> dict[str, Any]:
    counts = _as_dict(payload, key)
    return dict(sorted(counts.items(), key=lambda item: (-_as_int({"value": item[1]}, "value"), str(item[0])))[:limit])


def _build_same_venue_candidate_audit(cycle_summary: Mapping[str, Any]) -> dict[str, Any]:
    proposed = _as_int(cycle_summary, "proposed_candidates")
    rejected = _as_int(cycle_summary, "rejected_candidates")
    promoted = _as_int(cycle_summary, "promoted_candidates")
    family_counts = _top_counts(cycle_summary, "scan_family_counts")
    governance_blockers = _top_counts(cycle_summary, "rejection_diagnostics_governance_reason_counts")
    promotion_blockers = _top_counts(cycle_summary, "rejection_diagnostics_promotion_block_reason_counts")
    forecast_blockers = _top_counts(cycle_summary, "forecast_probability_unavailable_reason_counts")
    economics_blockers = _top_counts(cycle_summary, "phase4_ev_blocker_counts")

    if proposed <= 0:
        next_action = "expand_same_venue_discovery_beyond_binary_complement_parity"
    elif promoted <= 0 and (governance_blockers or promotion_blockers or economics_blockers):
        next_action = "audit_candidate_governance_and_economics_before_paper_funnel"
    elif promoted > 0:
        next_action = "run_fresh_quote_reprobe_and_fill_replay_for_promoted_candidates"
    else:
        next_action = "review_same_venue_candidate_quality"

    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "candidate_counts": {
            "proposed": proposed,
            "rejected": rejected,
            "promoted": promoted,
        },
        "family_counts": family_counts,
        "governance_blocker_counts": governance_blockers,
        "promotion_blocker_counts": promotion_blockers,
        "forecast_probability_unavailable_reason_counts": forecast_blockers,
        "economics_blocker_counts": economics_blockers,
        "monetization_interpretation": "broader_same_venue_candidates_exist_but_are_not_paper_ready"
        if proposed > 0 and promoted <= 0
        else "same_venue_candidate_supply_not_yet_available",
        "monetization_next_action": next_action,
    }


def _missing_field_status(*, missing_count: int, proposed: int) -> dict[str, Any]:
    return {"complete": proposed > 0 and missing_count <= 0, "missing_count": max(missing_count, 0)}


def _primary_blocker(blocker_groups: Mapping[str, Mapping[str, Any]]) -> str | None:
    for group_name in ("safety", "governance", "promotion", "forecast_probability", "economics", "freshness", "replay"):
        group = blocker_groups.get(group_name, {})
        if group:
            reason = next(iter(group))
            return f"{group_name}:{reason}"
    return None


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _strict_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _texts(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        values = (value,)
    elif isinstance(value, list | tuple):
        values = tuple(value)
    else:
        values = (value,)
    return tuple(text for text in (_text(item) for item in values) if text)


def _optional_float(payload: Mapping[str, Any], key: str) -> float | None:
    return _snapshot_finite_float(payload.get(key))


def _broad_candidate_blocked_reason(row: Mapping[str, Any]) -> str | None:
    candidate_key = _strict_text(row.get("candidate_key"))
    market_id = _strict_text(row.get("market_id"))
    token_id = _strict_text(row.get("token_id"))
    if not candidate_key or not market_id or not token_id:
        return "missing_stable_identity"
    source_type = _strict_text(row.get("source_type"))
    if source_type not in {"official", "platform"}:
        return "non_primary_public_source"
    return None


def _broad_candidate_row(row: Mapping[str, Any]) -> dict[str, Any]:
    ev = row.get("expected_value_diagnostics")
    ev_payload = ev if isinstance(ev, Mapping) else {}
    return {
        "candidate_key": _strict_text(row.get("candidate_key")),
        "family": _text(row.get("family")),
        "market_id": _strict_text(row.get("market_id")),
        "token_id": _strict_text(row.get("token_id")),
        "trade_side": _text(row.get("trade_side")),
        "source_type": _strict_text(row.get("source_type")),
        "adjusted_validation_score": _optional_float(row, "adjusted_validation_score"),
        "price": _optional_float(ev_payload, "price"),
        "spread_cost_bps": _optional_float(ev_payload, "spread_cost_bps"),
        "governance_reasons": list(_texts(row.get("governance_reasons"))),
        "promotion_block_reasons": list(_texts(row.get("promotion_block_reasons"))),
        "economic_input_blockers": list(_texts(ev_payload.get("economic_input_blockers"))),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _build_broad_same_venue_discovery(cycle_payload: Mapping[str, Any], *, limit: int = 3) -> dict[str, Any]:
    raw_rows = cycle_payload.get("candidate_evidence")
    rows = [row for row in raw_rows if isinstance(row, Mapping)] if isinstance(raw_rows, list) else []
    candidates: list[dict[str, Any]] = []
    blocked_reason_counts: dict[str, int] = {}
    source_type_counts: dict[str, int] = {}
    for row in rows:
        blocked_reason = _broad_candidate_blocked_reason(row)
        if blocked_reason is not None:
            blocked_reason_counts[blocked_reason] = blocked_reason_counts.get(blocked_reason, 0) + 1
            continue
        candidate = _broad_candidate_row(row)
        candidates.append(candidate)
        source_type = candidate["source_type"]
        source_type_counts[source_type] = source_type_counts.get(source_type, 0) + 1
    candidates.sort(
        key=lambda row: (
            row["adjusted_validation_score"] if row["adjusted_validation_score"] is not None else -1.0,
            row["candidate_key"],
        ),
        reverse=True,
    )
    shortlist = candidates[: max(0, limit)]
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "candidate_count": len(candidates),
        "candidate_limit": limit,
        "source": "cycle.candidate_evidence" if rows else "unavailable",
        "source_row_count": len(rows),
        "source_type_counts": {key: source_type_counts[key] for key in sorted(source_type_counts)},
        "blocked_reason_counts": {
            key: blocked_reason_counts[key] for key in sorted(blocked_reason_counts) if blocked_reason_counts[key] > 0
        },
        "reprobe_shortlist": {
            "ready": bool(shortlist),
            "candidate_limit": limit,
            "candidate_count": len(shortlist),
            "candidates": shortlist,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _candidate_row_primary_blocker(
    row: Mapping[str, Any],
    economic_blockers: tuple[str, ...],
    *,
    quote_freshness_ready: bool,
    economics_skeleton_complete: bool,
) -> str | None:
    governance_reasons = _texts(row.get("governance_reasons"))
    if governance_reasons:
        return f"governance:{governance_reasons[0]}"
    promotion_reasons = _texts(row.get("promotion_block_reasons"))
    if promotion_reasons:
        return f"promotion:{promotion_reasons[0]}"
    if economic_blockers:
        return f"economics:{economic_blockers[0]}"
    if economics_skeleton_complete and not quote_freshness_ready:
        return "freshness:quote_freshness_not_ready"
    return None


def _build_candidate_readiness_rows(
    cycle_payload: Mapping[str, Any],
    *,
    fill_replay_eligible: bool,
    limit: int = 3,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    raw_rows = cycle_payload.get("candidate_evidence")
    rows = [row for row in raw_rows if isinstance(row, Mapping)] if isinstance(raw_rows, list) else []
    identity = {
        "available": bool(rows),
        "row_count": len(rows),
        "truncated": bool(cycle_payload.get("candidate_evidence_truncated", False)) if isinstance(raw_rows, list) else False,
        "source": "cycle.candidate_evidence" if rows else "unavailable",
    }
    readiness_rows: list[dict[str, Any]] = []
    reprobe_candidate_keys: list[str] = []
    reprobe_blocked_reason_counts: dict[str, int] = {}
    for row in rows:
        ev = row.get("expected_value_diagnostics")
        ev_payload = ev if isinstance(ev, Mapping) else {}
        economic_blockers = _texts(ev_payload.get("economic_input_blockers"))
        explicit_economics_complete = ev_payload.get("economics_evidence_complete") is True
        required_input_blocked = any(
            blocker
            in {
                "missing_fee_model",
                "missing_capacity",
                "missing_probability",
                "missing_adverse_selection_cost",
            }
            for blocker in economic_blockers
        )
        economics_skeleton_complete = explicit_economics_complete and not required_input_blocked
        quote_freshness_ready = bool(ev_payload.get("quote_freshness_ready", False))
        row_economic_blockers = economic_blockers
        if not explicit_economics_complete and not row_economic_blockers:
            row_economic_blockers = ("economics_evidence_incomplete",)
        non_freshness_economic_blockers = tuple(
            blocker
            for blocker in row_economic_blockers
            if blocker not in {"missing_quote_freshness", "stale_quote_freshness"}
        )
        primary_blocker = _candidate_row_primary_blocker(
            row,
            non_freshness_economic_blockers,
            quote_freshness_ready=quote_freshness_ready,
            economics_skeleton_complete=economics_skeleton_complete,
        )
        governance_reasons = _texts(row.get("governance_reasons"))
        promotion_reasons = _texts(row.get("promotion_block_reasons"))
        candidate_key = _strict_text(row.get("candidate_key"))
        fresh_quote_reprobe_candidate = (
            bool(candidate_key)
            and economics_skeleton_complete
            and not governance_reasons
            and not promotion_reasons
            and not quote_freshness_ready
        )
        if fresh_quote_reprobe_candidate:
            reprobe_candidate_keys.append(candidate_key)
        else:
            if governance_reasons:
                blocked_reason = "governance_blocked"
            elif promotion_reasons:
                blocked_reason = "promotion_blocked"
            elif not economics_skeleton_complete:
                blocked_reason = "incomplete_economics"
            elif quote_freshness_ready:
                blocked_reason = "quote_freshness_already_ready"
            else:
                blocked_reason = "missing_candidate_identity"
            reprobe_blocked_reason_counts[blocked_reason] = reprobe_blocked_reason_counts.get(blocked_reason, 0) + 1
        paper_funnel_authorized = row.get("paper_funnel_authorized") is True
        if primary_blocker is None and not candidate_key:
            primary_blocker = "identity:missing_candidate_key"
        if primary_blocker is None and economics_skeleton_complete and quote_freshness_ready and not fill_replay_eligible:
            primary_blocker = "replay:fill_qualified_replay_missing"
        if primary_blocker is None and economics_skeleton_complete and quote_freshness_ready and fill_replay_eligible and not paper_funnel_authorized:
            primary_blocker = "paper:paper_funnel_authorization_missing"
        paper_review_candidate = (
            paper_funnel_authorized
            and primary_blocker is None
            and economics_skeleton_complete
            and quote_freshness_ready
            and fill_replay_eligible
        )
        readiness_rows.append(
            {
                "candidate_key": candidate_key,
                "family": _text(row.get("family")),
                "market_id": _text(row.get("market_id")),
                "token_id": _text(row.get("token_id")),
                "trade_side": _text(row.get("trade_side")),
                "paper_review_candidate": paper_review_candidate,
                "primary_blocker": primary_blocker,
                "economics_skeleton_complete": economics_skeleton_complete,
                "quote_freshness_ready": quote_freshness_ready,
                "fresh_quote_reprobe_candidate": fresh_quote_reprobe_candidate,
                "fill_replay_eligible": fill_replay_eligible,
                "evidence_lineage_complete": row.get("evidence_lineage_complete") is True,
                "adjusted_validation_score": _optional_float(row, "adjusted_validation_score"),
                "net_ev_bps": _optional_float(ev_payload, "net_ev_bps"),
                "capacity_notional": _optional_float(ev_payload, "capacity_notional"),
            }
        )
    readiness_rows.sort(
        key=lambda row: (
            row["paper_review_candidate"] is True,
            row["adjusted_validation_score"] if row["adjusted_validation_score"] is not None else -1.0,
            row["net_ev_bps"] if row["net_ev_bps"] is not None else -1.0,
            row["candidate_key"],
        ),
        reverse=True,
    )
    reprobe_gate = {
        "eligible": bool(reprobe_candidate_keys),
        "candidate_count": len(reprobe_candidate_keys),
        "candidate_limit": limit,
        "candidate_keys": reprobe_candidate_keys[: max(0, limit)],
        "blocked_reason_counts": {
            key: value for key, value in sorted(reprobe_blocked_reason_counts.items()) if value > 0
        },
    }
    return identity, readiness_rows[: max(0, limit)], reprobe_gate


def _build_single_venue_economics_governance_funnel(
    cycle_summary: Mapping[str, Any],
    *,
    cycle_payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    proposed = _as_int(cycle_summary, "proposed_candidates")
    rejected = _as_int(cycle_summary, "rejected_candidates")
    promoted = _as_int(cycle_summary, "promoted_candidates")
    family_counts = _top_counts(cycle_summary, "scan_family_counts")

    full_governance_blockers = _as_dict(cycle_summary, "rejection_diagnostics_governance_reason_counts")
    full_promotion_blockers = _as_dict(cycle_summary, "rejection_diagnostics_promotion_block_reason_counts")
    full_forecast_blockers = _as_dict(cycle_summary, "forecast_probability_unavailable_reason_counts")
    full_economics_blockers = _as_dict(cycle_summary, "phase4_ev_blocker_counts")
    full_freshness_blockers = _as_dict(cycle_summary, "quote_book_freshness_row_issue_counts")

    display_blocker_groups: dict[str, dict[str, Any]] = {
        "governance": _top_counts(cycle_summary, "rejection_diagnostics_governance_reason_counts"),
        "promotion": _top_counts(cycle_summary, "rejection_diagnostics_promotion_block_reason_counts"),
        "forecast_probability": _top_counts(cycle_summary, "forecast_probability_unavailable_reason_counts"),
        "economics": _top_counts(cycle_summary, "phase4_ev_blocker_counts"),
        "freshness": _top_counts(cycle_summary, "quote_book_freshness_row_issue_counts"),
    }
    safety_blockers = (
        {
            "unexpected_live_execution_activity": max(
                _as_int(cycle_summary, "live_submit_attempts_in_cycle"),
                _as_int(cycle_summary, "executions_submitted"),
            )
        }
        if _as_int(cycle_summary, "live_submit_attempts_in_cycle") > 0
        or _as_int(cycle_summary, "executions_submitted") > 0
        else {}
    )
    replay_blockers = (
        {"missing_fill_qualified_replay": proposed}
        if proposed > 0 and _as_int(cycle_summary, "execution_replay_fill_qualified_count") <= 0
        else {}
    )
    display_blocker_groups["safety"] = safety_blockers
    display_blocker_groups["replay"] = replay_blockers

    forecast_missing_count = sum(_as_int({"value": value}, "value") for value in full_forecast_blockers.values())
    quote_freshness_missing_count = max(
        _as_int(full_economics_blockers, "missing_quote_freshness"),
        proposed
        if proposed > 0
        and (full_freshness_blockers or not bool(cycle_summary.get("quote_book_freshness_ready", False)))
        else 0,
    )
    completeness = {
        "fee_model": _missing_field_status(
            missing_count=_as_int(full_economics_blockers, "missing_fee_model"), proposed=proposed
        ),
        "capacity": _missing_field_status(
            missing_count=_as_int(full_economics_blockers, "missing_capacity"), proposed=proposed
        ),
        "probability": _missing_field_status(
            missing_count=max(_as_int(full_economics_blockers, "missing_probability"), forecast_missing_count),
            proposed=proposed,
        ),
        "adverse_selection_cost": _missing_field_status(
            missing_count=_as_int(full_economics_blockers, "missing_adverse_selection_cost"), proposed=proposed
        ),
        "quote_freshness": _missing_field_status(missing_count=quote_freshness_missing_count, proposed=proposed),
        "fill_replay_eligibility": _missing_field_status(
            missing_count=proposed
            if proposed > 0 and _as_int(cycle_summary, "execution_replay_fill_qualified_count") <= 0
            else 0,
            proposed=proposed,
        ),
    }
    economics_skeleton_complete = all(
        completeness[field]["complete"]
        for field in ("fee_model", "capacity", "probability", "adverse_selection_cost")
    )
    primary = _primary_blocker(display_blocker_groups)
    family_rows = [
        {
            "family": str(family),
            "candidate_count": _as_int({"value": count}, "value"),
            "paper_review_candidate": False,
            "primary_blocker": primary,
            "economics_skeleton_complete": economics_skeleton_complete,
        }
        for family, count in family_counts.items()
    ]
    quote_book_freshness_ready = bool(cycle_summary.get("quote_book_freshness_ready", False))
    aggregate_fresh_quote_reprobe_eligible = (
        proposed > 0
        and economics_skeleton_complete
        and not quote_book_freshness_ready
        and not safety_blockers
        and not full_governance_blockers
        and not full_promotion_blockers
    )
    _preliminary_candidate_identity, _preliminary_candidate_rows, fresh_quote_reprobe_gate = _build_candidate_readiness_rows(
        cycle_payload or {},
        fill_replay_eligible=False,
    )
    fresh_quote_reprobe_eligible = aggregate_fresh_quote_reprobe_eligible or (
        bool(fresh_quote_reprobe_gate.get("eligible", False)) and not safety_blockers
    )
    fresh_candidates_ready_for_replay = (
        proposed > 0
        and economics_skeleton_complete
        and quote_book_freshness_ready
        and not safety_blockers
        and not full_governance_blockers
        and not full_promotion_blockers
        and not full_freshness_blockers
    )
    fill_qualified_count = _as_int(cycle_summary, "execution_replay_fill_qualified_count")
    fill_replay_eligible = fresh_candidates_ready_for_replay and fill_qualified_count > 0
    candidate_identity, candidate_readiness_rows, fresh_quote_reprobe_gate = _build_candidate_readiness_rows(
        cycle_payload or {},
        fill_replay_eligible=fill_replay_eligible,
    )
    replay_ready_keys = [
        row["candidate_key"]
        for row in candidate_readiness_rows
        if row.get("paper_review_candidate") is True and row.get("candidate_key")
    ]
    replay_blocked_reason_counts: dict[str, int] = {}
    if fresh_candidates_ready_for_replay and not fill_replay_eligible:
        replay_blocked_reason_counts["missing_fill_qualified_replay"] = max(1, len(candidate_readiness_rows))
    elif not fresh_candidates_ready_for_replay and proposed > 0:
        replay_blocked_reason_counts["fresh_candidates_not_ready"] = proposed
    fill_replay_gate = {
        "eligible": bool(replay_ready_keys),
        "fill_qualified_count": fill_qualified_count,
        "candidate_limit": 3,
        "candidate_keys": replay_ready_keys[:3],
        "blocked_reason_counts": replay_blocked_reason_counts,
    }
    shortlist_candidates = [
        {
            "candidate_key": row["candidate_key"],
            "family": row["family"],
            "market_id": row["market_id"],
            "token_id": row["token_id"],
            "trade_side": row["trade_side"],
            "net_ev_bps": row["net_ev_bps"],
            "capacity_notional": row["capacity_notional"],
            "adjusted_validation_score": row["adjusted_validation_score"],
        }
        for row in candidate_readiness_rows
        if row.get("paper_review_candidate") is True
    ][:3]
    paper_review_shortlist = {
        "ready": bool(shortlist_candidates),
        "candidate_limit": 3,
        "candidate_count": len(shortlist_candidates),
        "candidates": shortlist_candidates,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    paper_review_ready = bool(shortlist_candidates)

    if safety_blockers:
        next_action = "investigate_unexpected_live_execution_activity"
    elif not proposed:
        next_action = "expand_same_venue_discovery_beyond_binary_complement_parity"
    elif paper_review_ready:
        next_action = "build_paper_only_shortlist_review_package"
    elif fresh_candidates_ready_for_replay:
        next_action = "add_fill_qualified_replay_for_fresh_candidates"
    elif fresh_quote_reprobe_eligible:
        next_action = "run_fresh_quote_reprobe_for_complete_economics_candidates"
    elif not economics_skeleton_complete or full_governance_blockers or full_promotion_blockers:
        next_action = "classify_governance_and_economics_blockers_before_reprobe"
    else:
        next_action = "review_same_venue_candidate_quality"

    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_counts": {"proposed": proposed, "rejected": rejected, "promoted": promoted},
        "paper_review_candidate_limit": 3,
        "candidate_level_economics_completeness": completeness,
        "top_blocker_groups": {key: value for key, value in display_blocker_groups.items() if value},
        "family_readiness_rows": family_rows,
        "candidate_identity": candidate_identity,
        "candidate_readiness_rows": candidate_readiness_rows,
        "fresh_quote_reprobe_eligible": fresh_quote_reprobe_eligible,
        "fresh_quote_reprobe_gate": fresh_quote_reprobe_gate,
        "fill_replay_gate": fill_replay_gate,
        "fill_replay_eligible": fill_replay_eligible,
        "paper_review_ready": paper_review_ready,
        "paper_review_shortlist": paper_review_shortlist,
        "recommended_next_action": next_action,
    }


def _reprobe_row(row: Any) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        return {"paper_execution_authorized": False, "live_execution_authorized": False}
    sanitized = dict(row)
    sanitized["paper_execution_authorized"] = False
    sanitized["live_execution_authorized"] = False
    return sanitized


def _forecast_repair_gap_score(row: Mapping[str, Any]) -> tuple[float, float, float, str | None, bool]:
    brier_gap = _as_float(row, "brier_improvement_gap")
    log_loss_gap = _as_float(row, "log_loss_improvement_gap")
    net_gap = _as_float(row, "net_pnl_delta_gap_bps") / 10_000.0
    total = round(max(0.0, brier_gap) + max(0.0, log_loss_gap) + max(0.0, net_gap), 6)
    shadow = row.get("shadow_calibration")
    reduction = 0.0
    label: str | None = None
    shadow_accepted = False
    if isinstance(shadow, Mapping):
        raw_label = str(shadow.get("candidate_label") or "").strip()
        label = raw_label or None
        shadow_accepted = shadow.get("accepted") is True
        reduction += max(0.0, _as_float(shadow, "brier_improvement_gap_reduction"))
        reduction += max(0.0, _as_float(shadow, "log_loss_improvement_gap_reduction"))
        reduction += max(0.0, _as_float(shadow, "net_pnl_delta_gap_bps_reduction") / 10_000.0)
    reduction = round(min(total, reduction), 6)
    return total, reduction, round(max(0.0, total - reduction), 6), label, shadow_accepted


def _forecast_repair_priority_rows_from_repair_rows(rows: object, *, limit: int = 5) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    priority: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        total, reduction, residual, label, shadow_accepted = _forecast_repair_gap_score(row)
        priority.append(
            {
                "segment": row.get("segment"),
                "family": row.get("family"),
                "horizon": row.get("horizon"),
                "rows": row.get("rows"),
                "repair_action": row.get("repair_action"),
                "repair_focus": row.get("repair_focus"),
                "primary_repair_gap": row.get("primary_repair_gap"),
                "total_repair_gap_score": total,
                "shadow_gap_reduction_score": reduction,
                "residual_repair_gap_score": residual,
                "shadow_calibration_candidate_label": label,
                "shadow_calibration_shadow_accepted": shadow_accepted,
                "rejection_reasons": list(row.get("rejection_reasons", []) or []),
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
        shadow = row.get("shadow_calibration")
        if isinstance(shadow, Mapping):
            current = priority[-1]
            remaining = shadow.get("shadow_remaining_gaps")
            if isinstance(remaining, Mapping):
                current["shadow_remaining_gaps"] = dict(remaining)
            primary_remaining = _strict_text(shadow.get("shadow_primary_remaining_gap"))
            if primary_remaining:
                current["shadow_primary_remaining_gap"] = primary_remaining
            shadow_gap_score = _snapshot_finite_float(shadow.get("shadow_remaining_gap_score"))
            if shadow_gap_score is not None:
                current["shadow_remaining_gap_score"] = round(shadow_gap_score, 6)
            after_cost_shadow = shadow.get("after_cost_shadow")
            if isinstance(after_cost_shadow, Mapping):
                after_label = _strict_text(after_cost_shadow.get("candidate_label"))
                if after_label:
                    current["after_cost_shadow_candidate_label"] = after_label
                reduction_bps = _snapshot_finite_float(after_cost_shadow.get("net_pnl_delta_gap_reduction_bps"))
                if reduction_bps is not None:
                    current["after_cost_shadow_net_gap_reduction_bps"] = round(reduction_bps, 6)
                remaining_net_bps = _snapshot_finite_float(after_cost_shadow.get("shadow_net_pnl_delta_gap_bps"))
                if remaining_net_bps is not None:
                    current["after_cost_shadow_remaining_net_gap_bps"] = round(remaining_net_bps, 6)
    priority.sort(
        key=lambda row: (
            -float(row.get("shadow_gap_reduction_score") or 0.0),
            -float(row.get("total_repair_gap_score") or 0.0),
            str(row.get("segment") or ""),
        )
    )
    return priority[: max(0, int(limit))]


def _forecast_repair_priority_rows_by_family(
    repair_rows: object,
    explicit_priority_rows: object | None = None,
) -> dict[str, list[dict[str, Any]]]:
    by_family: dict[str, list[dict[str, Any]]] = {}
    for row in _forecast_repair_priority_rows_from_repair_rows(repair_rows, limit=10_000):
        family = _repair_family_from_segment(row)
        if family:
            by_family.setdefault(family, []).append(_reprobe_row(row))

    if isinstance(explicit_priority_rows, list):
        for row in reversed(explicit_priority_rows):
            if not isinstance(row, Mapping):
                continue
            family = _repair_family_from_segment(row)
            if not family:
                continue
            sanitized = _reprobe_row(row)
            segment = str(sanitized.get("segment") or "")
            previous = next(
                (
                    current
                    for current in by_family.get(family, [])
                    if str(current.get("segment") or "") == segment
                ),
                {},
            )
            supplemental_keys = (
                "total_repair_gap_score",
                "shadow_gap_reduction_score",
                "residual_repair_gap_score",
                "shadow_calibration_candidate_label",
                "shadow_calibration_shadow_accepted",
                "shadow_remaining_gaps",
                "shadow_primary_remaining_gap",
                "shadow_remaining_gap_score",
                "after_cost_shadow_candidate_label",
                "after_cost_shadow_net_gap_reduction_bps",
                "after_cost_shadow_remaining_net_gap_bps",
            )
            supplemental: dict[str, Any] = {}
            for key in supplemental_keys:
                if key not in previous or key in sanitized:
                    continue
                value = previous.get(key)
                if value in (None, "", [], {}):
                    continue
                if isinstance(value, bool) and value is False:
                    continue
                if isinstance(value, int | float) and not isinstance(value, bool) and float(value) == 0.0:
                    continue
                supplemental[key] = value
            merged = {**sanitized, **supplemental}
            existing = [
                current
                for current in by_family.get(family, [])
                if str(current.get("segment") or "") != segment
            ]
            by_family[family] = [merged, *existing]

    return {family: by_family[family][:3] for family in sorted(by_family)}


def _formalization_package(raw: Any) -> dict[str, Any]:
    default_action = "repair_shadow_calibration_thresholds_offline"
    allowed_actions = {
        default_action,
        "materialize_shadow_accepted_scorecard_provenance_offline",
    }
    sanitized_rows: list[dict[str, Any]] = []
    action = default_action
    if isinstance(raw, Mapping):
        raw_action = str(raw.get("required_next_action") or default_action)
        action = raw_action if raw_action in allowed_actions else default_action
        rows = raw.get("rows", [])
        if isinstance(rows, list):
            sanitized_rows = [
                {
                    **_reprobe_row(row),
                    "strict_fv_ready": False,
                    "fair_value_available": False,
                }
                for row in rows[:5]
                if isinstance(row, Mapping)
            ]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "formalization_ready_count": len(sanitized_rows),
        "fair_value_available_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": action,
        "rows": sanitized_rows,
    }


def _offline_fv_provenance_package(raw: Any, *, allowed_segments: set[str] | None = None) -> dict[str, Any]:
    sanitized_rows: list[dict[str, Any]] = []
    if isinstance(raw, Mapping):
        rows = raw.get("rows", [])
        if isinstance(rows, list):
            for row in rows[:5]:
                if not isinstance(row, Mapping):
                    continue
                clean = _reprobe_row(row)
                segment = str(clean.get("segment") or "")
                if allowed_segments is not None and segment not in allowed_segments:
                    continue
                clean["advisory_only"] = True
                clean["not_for_runtime_policy"] = True
                clean["strict_fv_ready"] = False
                clean["fair_value_available"] = True
                clean["runtime_policy_eligible"] = False
                clean["runtime_policy_changed"] = False
                sanitized_rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "offline_provenance_materialized_count": len(sanitized_rows),
        "fair_value_available_count": len(sanitized_rows),
        "strict_fv_ready_count": 0,
        "required_next_action": "verify_offline_fv_provenance_against_strict_gate"
        if sanitized_rows
        else "materialize_shadow_accepted_scorecard_provenance_offline",
        "rows": sanitized_rows,
    }


def _threshold_repair_package(raw: Any) -> dict[str, Any]:
    sanitized_rows: list[dict[str, Any]] = []
    if isinstance(raw, Mapping):
        rows = raw.get("rows", [])
        if isinstance(rows, list):
            for row in rows[:5]:
                if not isinstance(row, Mapping):
                    continue
                clean = _reprobe_row(row)
                clean["strict_fv_ready"] = False
                clean["fair_value_available"] = False
                sanitized_rows.append(clean)
    log_loss_count = sum(
        1 for row in sanitized_rows if row.get("required_repair") == "log_loss_calibration_threshold_audit"
    )
    net_pnl_count = sum(1 for row in sanitized_rows if row.get("required_repair") == "after_cost_threshold_audit")
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "threshold_repair_candidate_count": len(sanitized_rows),
        "log_loss_threshold_repair_count": log_loss_count,
        "net_pnl_threshold_repair_count": net_pnl_count,
        "required_next_action": "repair_shadow_calibration_thresholds_offline",
        "rows": sanitized_rows,
    }


def _build_forecast_scorecard_repair_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    rows = payload.get("repair_rows", [])
    rows_count = len(rows) if isinstance(rows, list) else 0
    strict_fv_review_raw = payload.get("strict_fv_calibration_review", {})
    strict_fv_review: dict[str, Any] = {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": 0,
        "strict_fv_ready_count": 0,
        "shadow_calibration_candidate_count": 0,
        "shadow_calibration_shadow_accepted_count": 0,
        "shadow_acceptance_frontier_count": 0,
        "shadow_acceptance_frontier_segments": [],
        "shadow_acceptance_frontier_rows": [],
        "shadow_near_acceptance_frontier_count": 0,
        "shadow_near_acceptance_frontier_rows": [],
        "shadow_frontier_formalization_package": _formalization_package(None),
        "shadow_offline_fv_provenance_package": _offline_fv_provenance_package(None),
        "shadow_threshold_repair_package": _threshold_repair_package(None),
        "next_shadow_frontier_action": "repair_shadow_calibration_thresholds_offline",
        "shadow_remaining_primary_gap_counts": {},
        "blocker_counts": {},
        "candidate_rows": [],
    }
    if isinstance(strict_fv_review_raw, Mapping):
        candidate_rows = strict_fv_review_raw.get("candidate_rows", [])
        shadow_frontier_rows = strict_fv_review_raw.get("shadow_acceptance_frontier_rows", [])
        near_frontier_rows = strict_fv_review_raw.get("shadow_near_acceptance_frontier_rows", [])
        formalization_raw = strict_fv_review_raw.get("shadow_frontier_formalization_package")
        offline_fv_provenance_raw = strict_fv_review_raw.get("shadow_offline_fv_provenance_package")
        allowed_offline_fv_segments = {
            str(_reprobe_row(row).get("segment") or "")
            for row in shadow_frontier_rows
            if isinstance(row, Mapping) and str(_reprobe_row(row).get("segment") or "")
        }
        threshold_repair_raw = strict_fv_review_raw.get("shadow_threshold_repair_package")
        strict_fv_review.update(
            {
                "candidate_count": _as_int(strict_fv_review_raw, "candidate_count"),
                "strict_fv_ready_count": _as_int(strict_fv_review_raw, "strict_fv_ready_count"),
                "shadow_calibration_candidate_count": _as_int(
                    strict_fv_review_raw, "shadow_calibration_candidate_count"
                ),
                "shadow_calibration_shadow_accepted_count": _as_int(
                    strict_fv_review_raw, "shadow_calibration_shadow_accepted_count"
                ),
                "shadow_acceptance_frontier_count": _as_int(
                    strict_fv_review_raw, "shadow_acceptance_frontier_count"
                ),
                "shadow_acceptance_frontier_segments": [
                    str(segment) for segment in strict_fv_review_raw.get("shadow_acceptance_frontier_segments", [])[:5]
                ]
                if isinstance(strict_fv_review_raw.get("shadow_acceptance_frontier_segments", []), list)
                else [],
                "shadow_acceptance_frontier_rows": [_reprobe_row(row) for row in shadow_frontier_rows[:5]]
                if isinstance(shadow_frontier_rows, list)
                else [],
                "shadow_near_acceptance_frontier_count": _as_int(
                    strict_fv_review_raw, "shadow_near_acceptance_frontier_count"
                ),
                "shadow_near_acceptance_frontier_rows": [_reprobe_row(row) for row in near_frontier_rows[:5]]
                if isinstance(near_frontier_rows, list)
                else [],
                "shadow_frontier_formalization_package": _formalization_package(formalization_raw),
                "shadow_offline_fv_provenance_package": _offline_fv_provenance_package(
                    offline_fv_provenance_raw,
                    allowed_segments=allowed_offline_fv_segments,
                ),
                "shadow_threshold_repair_package": _threshold_repair_package(threshold_repair_raw),
                "next_shadow_frontier_action": str(
                    strict_fv_review_raw.get("next_shadow_frontier_action")
                    or "repair_shadow_calibration_thresholds_offline"
                ),
                "shadow_remaining_primary_gap_counts": _as_dict(
                    strict_fv_review_raw, "shadow_remaining_primary_gap_counts"
                ),
                "blocker_counts": _as_dict(strict_fv_review_raw, "blocker_counts"),
                "candidate_rows": [_reprobe_row(row) for row in candidate_rows]
                if isinstance(candidate_rows, list)
                else [],
            }
        )
    repair_priority_rows_raw = payload.get("repair_priority_rows", [])
    if not isinstance(repair_priority_rows_raw, list) or not repair_priority_rows_raw:
        repair_priority_rows_raw = _forecast_repair_priority_rows_from_repair_rows(rows)
    repair_priority_rows = (
        [_reprobe_row(row) for row in repair_priority_rows_raw] if isinstance(repair_priority_rows_raw, list) else []
    )
    return {
        "artifact_available": bool(payload),
        "advisory_only": bool(payload.get("advisory_only", False)),
        "not_for_runtime_policy": bool(payload.get("not_for_runtime_policy", False)),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "repair_experiment_recommended": bool(payload.get("repair_experiment_recommended", False)),
        "recommended_repair_label": str(payload.get("recommended_repair_label", "") or ""),
        "accepted_segment_count": _as_int(payload, "accepted_segment_count"),
        "rejected_segment_count": _as_int(payload, "rejected_segment_count"),
        "repair_row_count": rows_count,
        "rejection_reason_counts": _as_dict(payload, "rejection_reason_counts"),
        "repair_label_counts": _as_dict(payload, "repair_label_counts"),
        "repair_action_counts": _as_dict(payload, "repair_action_counts"),
        "repair_gap_totals": _as_dict(payload, "repair_gap_totals"),
        "primary_repair_gap_counts": _as_dict(payload, "primary_repair_gap_counts"),
        "shadow_calibration_candidate_count": _as_int(payload, "shadow_calibration_candidate_count"),
        "shadow_calibration_candidate_label_counts": _as_dict(payload, "shadow_calibration_candidate_label_counts"),
        "shadow_calibration_gap_reduction_totals": _as_dict(payload, "shadow_calibration_gap_reduction_totals"),
        "shadow_calibration_remaining_gap_totals": _as_dict(payload, "shadow_calibration_remaining_gap_totals"),
        "shadow_calibration_primary_remaining_gap_counts": _as_dict(
            payload, "shadow_calibration_primary_remaining_gap_counts"
        ),
        "after_cost_shadow_candidate_count": _as_int(payload, "after_cost_shadow_candidate_count"),
        "after_cost_shadow_candidate_label_counts": _as_dict(payload, "after_cost_shadow_candidate_label_counts"),
        "after_cost_shadow_net_gap_reduction_bps_total": _as_float(
            payload, "after_cost_shadow_net_gap_reduction_bps_total"
        ),
        "after_cost_shadow_remaining_net_gap_bps_total": _as_float(
            payload, "after_cost_shadow_remaining_net_gap_bps_total"
        ),
        "repair_priority_rows": repair_priority_rows,
        "repair_priority_rows_by_family": _forecast_repair_priority_rows_by_family(rows, repair_priority_rows),
        "strict_fv_calibration_review": strict_fv_review,
        "top_repair_segments": [str(segment) for segment in payload.get("top_repair_segments", [])]
        if isinstance(payload.get("top_repair_segments"), list)
        else [],
    }

def _reprobe_after_cost_segment_rollups(payload: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    raw_rollups = payload.get("after_cost_segment_rollups", {})
    if not isinstance(raw_rollups, Mapping):
        return {}
    sanitized: dict[str, dict[str, Any]] = {}
    for raw_key, raw_value in raw_rollups.items():
        if not isinstance(raw_value, Mapping):
            continue
        sanitized[str(raw_key)] = {
            "candidate_count": _as_int(raw_value, "candidate_count"),
            "positive_after_cost_edge_count": _as_int(raw_value, "positive_after_cost_edge_count"),
            "mean_probability_margin_bps": _as_float(raw_value, "mean_probability_margin_bps"),
            "mean_total_probability_cost_bps": _as_float(raw_value, "mean_total_probability_cost_bps"),
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    return {key: sanitized[key] for key in sorted(sanitized)}


def _build_paper_only_monetization_shortlist_package(
    *,
    single_venue_economics_governance_funnel: Mapping[str, Any],
    broad_same_venue_reprobe: Mapping[str, Any],
    oos_window_stability: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a human-review package only when all A1-A5 proof-chain gates are complete."""
    raw_shortlist = single_venue_economics_governance_funnel.get("paper_review_shortlist", {})
    shortlist_rows = raw_shortlist.get("candidates", []) if isinstance(raw_shortlist, Mapping) else []
    candidate_rows = single_venue_economics_governance_funnel.get("candidate_readiness_rows", [])
    readiness_by_key = {
        str(row.get("candidate_key")): row
        for row in candidate_rows
        if isinstance(row, Mapping) and str(row.get("candidate_key") or "")
    }
    reprobe_rows = broad_same_venue_reprobe.get("rows", [])
    reprobe_by_key = {
        str(row.get("candidate_key")): row
        for row in reprobe_rows
        if isinstance(row, Mapping) and str(row.get("candidate_key") or "")
    }
    stable_oos_segments = {
        str(row.get("segment"))
        for row in oos_window_stability.get("rows", [])
        if isinstance(row, Mapping) and row.get("stability_label") == "stable_positive"
    }
    packaged_candidates: list[dict[str, Any]] = []
    blocker_counts: dict[str, int] = {}
    rows = shortlist_rows if isinstance(shortlist_rows, list) else []
    for raw_candidate in rows[:3]:
        if not isinstance(raw_candidate, Mapping):
            continue
        candidate_key = str(raw_candidate.get("candidate_key") or "")
        readiness = readiness_by_key.get(candidate_key, {})
        reprobe = reprobe_by_key.get(candidate_key, {})
        family = str(raw_candidate.get("family") or "")
        blockers: list[str] = []
        if not candidate_key or not readiness:
            blockers.append("missing_candidate_readiness_lineage")
        if readiness.get("evidence_lineage_complete") is not True:
            blockers.append("evidence_lineage_incomplete")
        strict_fv_ready = (
            isinstance(reprobe, Mapping)
            and reprobe.get("fair_value_probability_provenance_ready") is True
            and _optional_float(reprobe, "fair_value_probability") is not None
        )
        if not strict_fv_ready:
            blockers.append("strict_probability_fv_missing")
        net_after_cost_edge_bps = _as_float(reprobe, "net_after_cost_edge_bps") if isinstance(reprobe, Mapping) else None
        after_cost_ready = (
            isinstance(reprobe, Mapping)
            and reprobe.get("after_cost_edge_positive") is True
            and net_after_cost_edge_bps is not None
            and net_after_cost_edge_bps > 0.0
        )
        if not after_cost_ready:
            blockers.append("positive_after_cost_ev_missing")
        oos_ready = bool(family and family in stable_oos_segments)
        if not oos_ready:
            blockers.append("oos_stability_missing")
        capacity_depth_notional = _optional_float(reprobe, "capacity_depth_notional") if isinstance(reprobe, Mapping) else None
        fill_ratio = _optional_float(reprobe, "fill_ratio") if isinstance(reprobe, Mapping) else None
        depth_utilization = _optional_float(reprobe, "depth_utilization") if isinstance(reprobe, Mapping) else None
        fill_capacity_ready = (
            isinstance(reprobe, Mapping)
            and reprobe.get("fill_realism_label") == "capacity_supported"
            and capacity_depth_notional is not None
            and capacity_depth_notional > 0.0
            and fill_ratio is not None
            and fill_ratio > 0.0
            and depth_utilization is not None
            and depth_utilization >= 0.0
        )
        if not fill_capacity_ready:
            blockers.append("fill_capacity_proof_missing")
        if blockers:
            for blocker in blockers:
                blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1
            continue
        packaged_candidates.append(
            {
                "candidate_key": candidate_key,
                "family": family,
                "market_id": raw_candidate.get("market_id"),
                "token_id": raw_candidate.get("token_id"),
                "trade_side": raw_candidate.get("trade_side"),
                "net_after_cost_edge_bps": net_after_cost_edge_bps,
                "capacity_depth_notional": capacity_depth_notional,
                "fill_ratio": fill_ratio,
                "depth_utilization": depth_utilization,
                "oos_stability_label": "stable_positive",
                "strict_probability_fv_ready": True,
                "after_cost_ev_ready": True,
                "fill_capacity_ready": True,
                "evidence_lineage_complete": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    why_not_live = [
        "explicit_user_approval_required_for_separate_tiny_live_canary_package",
        "live_canary_runbook_and_kill_switch_evidence_required",
        "paper_review_package_is_advisory_only_not_runtime_policy",
    ]
    ready = bool(packaged_candidates) and not blocker_counts
    if not packaged_candidates and not blocker_counts:
        blocker_counts["no_paper_review_shortlist_candidates"] = 1
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "ready": ready,
        "candidate_limit": 3,
        "candidate_count": len(packaged_candidates),
        "candidates": packaged_candidates,
        "blocker_counts": {key: blocker_counts[key] for key in sorted(blocker_counts)},
        "why_not_live": why_not_live,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _build_oos_window_stability_summary(cycle: Mapping[str, Any]) -> dict[str, Any]:
    payload = cycle.get("oos_window_stability", {})
    if not isinstance(payload, Mapping):
        payload = {}
    raw_rows = payload.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw_row in raw_rows:
            if not isinstance(raw_row, Mapping):
                continue
            row = dict(raw_row)
            row["advisory_only"] = True
            row["not_for_runtime_policy"] = True
            row["paper_execution_authorized"] = False
            row["live_execution_authorized"] = False
            rows.append(row)
    return {
        "schema_version": payload.get("schema_version"),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "segment_horizon_count": _as_int(payload, "segment_horizon_count"),
        "stable_positive_count": _as_int(payload, "stable_positive_count"),
        "label_counts": _as_dict(payload, "label_counts"),
        "blocker_counts": _as_dict(payload, "blocker_counts"),
        "rows": rows,
    }


def _build_forecast_policy_pnl_counterfactual_summary(cycle: Mapping[str, Any]) -> dict[str, Any]:
    fields = (
        "current_policy_shadow_pnl",
        "no_forecast_gate_shadow_pnl",
        "family_only_forecast_gate_shadow_pnl",
        "market_prior_only_shadow_pnl",
        "hybrid_forecast_shadow_pnl",
    )
    return {
        "schema_version": cycle.get("forecast_policy_pnl_counterfactual_schema_version"),
        "advisory_only": bool(cycle.get("forecast_policy_pnl_counterfactual_advisory_only", True)),
        "not_for_runtime_policy": bool(cycle.get("forecast_policy_pnl_counterfactual_not_for_runtime_policy", True)),
        "policy_metadata_count": _as_int(cycle, "forecast_policy_pnl_counterfactual_policy_metadata_count"),
        "missing_policy_metadata_count": _as_int(cycle, "forecast_policy_pnl_counterfactual_missing_policy_metadata_count"),
        "policies": {field: cycle.get(field, {}) if isinstance(cycle.get(field, {}), Mapping) else {} for field in fields},
    }


def _build_broad_same_venue_reprobe_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    rows = payload.get("rows", [])
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "artifact_present": bool(payload),
        "candidate_count": _as_int(payload, "candidate_count"),
        "fresh_quote_candidate_count": _as_int(payload, "fresh_quote_candidate_count"),
        "blocked_candidate_count": _as_int(payload, "blocked_candidate_count"),
        "fill_capacity_ready_count": _as_int(payload, "fill_capacity_ready_count"),
        "fair_value_available_count": _as_int(payload, "fair_value_available_count"),
        "after_cost_edge_available_count": _as_int(payload, "after_cost_edge_available_count"),
        "positive_after_cost_edge_count": _as_int(payload, "positive_after_cost_edge_count"),
        "capacity_supported_count": _as_int(payload, "capacity_supported_count"),
        "capacity_constrained_count": _as_int(payload, "capacity_constrained_count"),
        "missing_fill_capacity_inputs_count": _as_int(payload, "missing_fill_capacity_inputs_count"),
        "fill_realism_label_counts": _as_dict(payload, "fill_realism_label_counts"),
        "fill_realism_blocker_counts": _as_dict(payload, "fill_realism_blocker_counts"),
        "total_top_of_book_capacity_notional": _as_float(payload, "total_top_of_book_capacity_notional"),
        "fair_value_unavailable_reason_counts": _as_dict(payload, "fair_value_unavailable_reason_counts"),
        "fair_value_repair_label_counts": _as_dict(payload, "fair_value_repair_label_counts"),
        "after_cost_segment_rollups": _reprobe_after_cost_segment_rollups(payload),
        "blocker_counts": _as_dict(payload, "blocker_counts"),
        "rows": [_reprobe_row(row) for row in rows[:3]] if isinstance(rows, list) else [],
    }


def _reprobe_first_finite(row: Mapping[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _snapshot_finite_float(row.get(key))
        if value is not None:
            return value
    return None


def _materialized_reprobe_requested_notional(row: Mapping[str, Any]) -> tuple[float | None, str | None]:
    explicit = _reprobe_first_finite(row, "requested_notional", "notional_usd")
    if explicit is not None and explicit > 0.0:
        return explicit, None
    top_of_book_capacity = _snapshot_finite_float(row.get("top_of_book_capacity_notional"))
    if top_of_book_capacity is not None and top_of_book_capacity > 0.0:
        return min(1.0, top_of_book_capacity), "top_of_book_capacity_notional"
    return explicit, None


def _reprobe_row_repair_buckets(row: Mapping[str, Any]) -> list[str]:
    blockers = set(_string_list(row.get("fill_realism_blockers", [])))
    buckets: list[str] = []
    requested_notional, requested_notional_source = _materialized_reprobe_requested_notional(row)
    if requested_notional is None or requested_notional <= 0.0 or (
        "missing_requested_notional" in blockers and requested_notional_source is None
    ):
        buckets.append("missing_requested_notional")

    fair_value = _snapshot_finite_float(row.get("fair_value_probability"))
    if row.get("fair_value_probability_available") is not True or fair_value is None:
        buckets.append("missing_strict_fv_linkage")

    if requested_notional is not None and requested_notional > 0.0 and row.get("fair_value_probability_available") is True:
        fee = _snapshot_finite_float(row.get("taker_fee_bps"))
        slippage = _snapshot_finite_float(row.get("slippage_bps"))
        if fee is None or fee < 0.0 or slippage is None or slippage < 0.0:
            buckets.append("missing_or_sloppy_cost_inputs")

    spread = _snapshot_finite_float(row.get("spread_bps"))
    max_spread = _snapshot_finite_float(row.get("max_spread_bps")) or 500.0
    if "wide_spread" in blockers or (spread is not None and spread > max_spread):
        buckets.append("wide_spread")

    capacity = _reprobe_first_finite(row, "capacity_notional_p10", "max_safe_order_size")
    if "capacity_constrained" in blockers or "low_capacity" in blockers or (
        requested_notional is not None and requested_notional > 0.0 and capacity is not None and capacity < requested_notional
    ):
        buckets.append("low_capacity")

    net_edge = _snapshot_finite_float(row.get("net_after_cost_edge_bps"))
    if row.get("after_cost_edge_available") is True and (row.get("after_cost_edge_positive") is not True or net_edge is None or net_edge <= 0.0):
        buckets.append("non_positive_after_cost_edge")

    if not buckets and row.get("after_cost_edge_positive") is not True:
        buckets.append("unknown_reprobe_blocker")
    return list(dict.fromkeys(buckets))


def _build_same_venue_reprobe_repair_queue(
    broad_same_venue_reprobe: Mapping[str, Any],
    *,
    source_payload: Mapping[str, Any] | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    source = source_payload or broad_same_venue_reprobe
    rows_raw = source.get("rows", [])
    repair_rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    if isinstance(rows_raw, list):
        for raw in rows_raw:
            if not isinstance(raw, Mapping):
                continue
            clean = _reprobe_row(raw)
            buckets = _reprobe_row_repair_buckets(clean)
            if not buckets:
                continue
            for bucket in buckets:
                counts[bucket] = counts.get(bucket, 0) + 1
            requested_notional, requested_notional_source = _materialized_reprobe_requested_notional(clean)
            repair_row = {
                "candidate_key": clean.get("candidate_key"),
                "family": clean.get("family"),
                "market_id": clean.get("market_id"),
                "token_id": clean.get("token_id"),
                "trade_side": clean.get("trade_side") or clean.get("side"),
                "repair_buckets": buckets,
                "fair_value_probability_unavailable_reason": clean.get("fair_value_probability_unavailable_reason"),
                "fill_realism_blockers": _string_list(clean.get("fill_realism_blockers", [])),
                "spread_bps": _snapshot_finite_float(clean.get("spread_bps")),
                "requested_notional": requested_notional,
                "capacity_notional_p10": _snapshot_finite_float(clean.get("capacity_notional_p10")),
                "max_safe_order_size": _snapshot_finite_float(clean.get("max_safe_order_size")),
                "taker_fee_bps": _snapshot_finite_float(clean.get("taker_fee_bps")),
                "slippage_bps": _snapshot_finite_float(clean.get("slippage_bps")),
                "net_after_cost_edge_bps": _snapshot_finite_float(clean.get("net_after_cost_edge_bps")),
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
            if requested_notional_source:
                repair_row["requested_notional_materialized_from"] = requested_notional_source
                repair_row["requested_notional_materialization_advisory_only"] = True
            repair_rows.append(repair_row)

    priority = [
        "missing_requested_notional",
        "missing_strict_fv_linkage",
        "missing_or_sloppy_cost_inputs",
        "wide_spread",
        "low_capacity",
        "non_positive_after_cost_edge",
        "unknown_reprobe_blocker",
    ]
    primary = next((bucket for bucket in priority if counts.get(bucket, 0) > 0), None)
    survivor_counts: dict[str, int] = {}
    spread_deferred_counts: dict[str, int] = {}
    candidate_pool_after_spread_filter_count = 0
    spread_failed_deferred_row_count = 0
    for row in repair_rows:
        target_counts = survivor_counts
        if "wide_spread" in row.get("repair_buckets", []):
            spread_failed_deferred_row_count += 1
            target_counts = spread_deferred_counts
        else:
            candidate_pool_after_spread_filter_count += 1
        for bucket in row.get("repair_buckets", []):
            target_counts[bucket] = target_counts.get(bucket, 0) + 1
    action_by_bucket = {
        "missing_requested_notional": "repair_reprobe_requested_notional_before_ev_review",
        "missing_strict_fv_linkage": "repair_reprobe_strict_fv_linkage_before_after_cost_ev",
        "missing_or_sloppy_cost_inputs": "repair_reprobe_fee_slippage_cost_inputs_before_ev_review",
        "wide_spread": "filter_or_reprobe_tighter_spread_candidates_before_ev_review",
        "low_capacity": "repair_reprobe_capacity_or_reduce_intended_notional_before_ev_review",
        "non_positive_after_cost_edge": "recompute_after_cost_ev_or_drop_non_positive_reprobe_candidates",
        "unknown_reprobe_blocker": "inspect_reprobe_rows_before_ev_review",
    }
    return {
        "version": 1,
        "schema_version": "same_venue_reprobe_repair_queue_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "artifact_present": broad_same_venue_reprobe.get("artifact_present") is True,
        "candidate_count": _as_int(broad_same_venue_reprobe, "candidate_count"),
        "fresh_quote_candidate_count": _as_int(broad_same_venue_reprobe, "fresh_quote_candidate_count"),
        "fair_value_available_count": _as_int(broad_same_venue_reprobe, "fair_value_available_count"),
        "after_cost_edge_available_count": _as_int(broad_same_venue_reprobe, "after_cost_edge_available_count"),
        "positive_after_cost_edge_count": _as_int(broad_same_venue_reprobe, "positive_after_cost_edge_count"),
        "repair_bucket_counts": {bucket: counts[bucket] for bucket in priority if counts.get(bucket, 0) > 0},
        "repair_row_count": len(repair_rows),
        "repair_rows_emitted_count": len(repair_rows[: max(0, int(limit))]),
        "repair_rows_sampled": len(repair_rows) > max(0, int(limit)),
        "surviving_spread_repair_bucket_counts": {
            bucket: survivor_counts[bucket] for bucket in priority if survivor_counts.get(bucket, 0) > 0
        },
        "spread_failed_deferred_repair_bucket_counts": {
            bucket: spread_deferred_counts[bucket]
            for bucket in priority
            if spread_deferred_counts.get(bucket, 0) > 0
        },
        "candidate_pool_after_spread_filter_count": candidate_pool_after_spread_filter_count,
        "spread_failed_deferred_row_count": spread_failed_deferred_row_count,
        "primary_repair_bucket": primary,
        "required_next_action": action_by_bucket.get(primary or "", "wait_for_broad_same_venue_reprobe_artifact"),
        "source_aggregate_blockers": {
            "fill_realism_blocker_counts": _as_dict(broad_same_venue_reprobe, "fill_realism_blocker_counts"),
            "fair_value_unavailable_reason_counts": _as_dict(
                broad_same_venue_reprobe, "fair_value_unavailable_reason_counts"
            ),
        },
        "repair_rows": repair_rows[: max(0, int(limit))],
    }


def _same_venue_reprobe_strict_repair_actions(buckets: list[str]) -> list[str]:
    actions: list[str] = []
    if "missing_requested_notional" in buckets:
        actions.append("materialize_requested_notional")
    if "missing_strict_fv_linkage" in buckets:
        actions.append("link_accepted_strict_fv_scorecard_segment")
    if "missing_or_sloppy_cost_inputs" in buckets:
        actions.append("repair_fee_slippage_cost_inputs")
    if "wide_spread" in buckets:
        actions.append("filter_or_reprobe_tighter_spread")
    if "low_capacity" in buckets:
        actions.append("repair_capacity_or_reduce_notional")
    if "non_positive_after_cost_edge" in buckets:
        actions.append("drop_or_recompute_non_positive_after_cost_candidate")
    if not actions:
        actions.append("inspect_same_venue_reprobe_row")
    return actions


def _same_venue_reprobe_strict_repair_row(row: Mapping[str, Any]) -> dict[str, Any]:
    buckets = _string_list(row.get("repair_buckets", []))
    spread_bps = _snapshot_finite_float(row.get("spread_bps"))
    survives_spread = "wide_spread" not in buckets
    requested_notional = _snapshot_finite_float(row.get("requested_notional"))
    clean = {
        "candidate_key": _strict_text(row.get("candidate_key")),
        "family": _strict_text(row.get("family")),
        "market_id": _strict_text(row.get("market_id")),
        "token_id": _strict_text(row.get("token_id")),
        "trade_side": _strict_text(row.get("trade_side")),
        "repair_buckets": buckets,
        "row_repair_actions": _same_venue_reprobe_strict_repair_actions(buckets),
        "requested_notional": requested_notional,
        "spread_bps": spread_bps,
        "candidate_pool_survives_spread_filter": survives_spread,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
    }
    source = _strict_text(row.get("requested_notional_materialized_from"))
    if source:
        clean["requested_notional_materialized_from"] = source
        clean["requested_notional_materialization_advisory_only"] = True
    return clean


def _build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
    *,
    same_venue_reprobe_repair_queue: Mapping[str, Any],
    bounded_prediction_market_alpha_map_generation_package: Mapping[str, Any],
    forecast_scorecard_repair: Mapping[str, Any] | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    selected_by_alpha_frontier = (
        bounded_prediction_market_alpha_map_generation_package.get("next_candidate_family_lane")
        == "same_venue_reprobe_strict_fv_repair"
    )
    raw_rows = same_venue_reprobe_repair_queue.get("repair_rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows:
            if isinstance(raw, Mapping):
                rows.append(_same_venue_reprobe_strict_repair_row(raw))
    repair_bucket_counts = _int_count_dict(same_venue_reprobe_repair_queue, "repair_bucket_counts")
    survivor_bucket_counts = _int_count_dict(
        same_venue_reprobe_repair_queue,
        "surviving_spread_repair_bucket_counts",
    )
    spread_deferred_bucket_counts = _int_count_dict(
        same_venue_reprobe_repair_queue,
        "spread_failed_deferred_repair_bucket_counts",
    )
    repair_track_counts: dict[str, int] = {}
    deferred_repair_track_counts: dict[str, int] = {}
    candidate_pool_after_spread_filter_count = _as_int(
        same_venue_reprobe_repair_queue,
        "candidate_pool_after_spread_filter_count",
    )
    if candidate_pool_after_spread_filter_count <= 0:
        candidate_pool_after_spread_filter_count = sum(
            1 for row in rows if row.get("candidate_pool_survives_spread_filter") is True
        )
    all_rows_blocked_by_spread = bool(rows) and candidate_pool_after_spread_filter_count == 0
    spread_failed_deferred_row_count = _as_int(
        same_venue_reprobe_repair_queue,
        "spread_failed_deferred_row_count",
    )
    if spread_failed_deferred_row_count <= 0:
        spread_failed_deferred_row_count = sum(
            1 for row in rows if row.get("candidate_pool_survives_spread_filter") is not True
        )

    track_by_bucket = {
        "missing_requested_notional": "requested_notional_materialization",
        "missing_strict_fv_linkage": "strict_fv_linkage_materialization",
        "missing_or_sloppy_cost_inputs": "fee_slippage_cost_input_repair",
        "low_capacity": "capacity_or_notional_repair",
        "non_positive_after_cost_edge": "non_positive_after_cost_drop_or_recompute",
    }
    for bucket, track in track_by_bucket.items():
        count = survivor_bucket_counts.get(bucket, 0)
        if count > 0:
            repair_track_counts[track] = count
        deferred_count = spread_deferred_bucket_counts.get(bucket, 0)
        if deferred_count > 0:
            deferred_repair_track_counts[track] = deferred_count
    if not repair_track_counts and not deferred_repair_track_counts:
        if rows:
            for row in rows:
                target = (
                    deferred_repair_track_counts
                    if row.get("candidate_pool_survives_spread_filter") is not True
                    else repair_track_counts
                )
                for bucket in row.get("repair_buckets", []):
                    track = track_by_bucket.get(str(bucket))
                    if track:
                        target[track] = target.get(track, 0) + 1
        else:
            for bucket, track in track_by_bucket.items():
                count = repair_bucket_counts.get(bucket, 0)
                if count > 0:
                    repair_track_counts[track] = count
    if repair_bucket_counts.get("wide_spread", 0) > 0:
        repair_track_counts["spread_filter_or_fresh_reprobe"] = repair_bucket_counts["wide_spread"]
    if all_rows_blocked_by_spread:
        repair_track_counts = {
            "spread_filter_or_fresh_reprobe": repair_bucket_counts.get("wide_spread", len(rows))
        }
    candidate_count = _as_int(same_venue_reprobe_repair_queue, "candidate_count")
    fresh_quote_candidate_count = _as_int(same_venue_reprobe_repair_queue, "fresh_quote_candidate_count")
    spread_reprobe_already_fresh = (
        same_venue_reprobe_repair_queue.get("artifact_present") is True
        and candidate_count > 0
        and fresh_quote_candidate_count >= candidate_count
    )
    spread_survivor_shortfall = max(0, min(candidate_count, fresh_quote_candidate_count or candidate_count) - candidate_pool_after_spread_filter_count)
    strict_fv_linkage_rows = [
        row
        for row in rows
        if row.get("candidate_pool_survives_spread_filter") is True
        and "missing_strict_fv_linkage" in row.get("repair_buckets", [])
    ]
    strict_fv_linkage_families = sorted(
        {
            str(row.get("family") or "").strip()
            for row in strict_fv_linkage_rows
            if str(row.get("family") or "").strip()
        }
    )
    strict_fv_available_families: set[str] = set()
    strict_fv_source_by_family: dict[str, Mapping[str, Any]] = {}
    if isinstance(forecast_scorecard_repair, Mapping):
        strict_review = forecast_scorecard_repair.get("strict_fv_calibration_review", {})
        if isinstance(strict_review, Mapping):
            raw_review_rows = strict_review.get("shadow_acceptance_frontier_rows", [])
            if isinstance(raw_review_rows, list):
                for raw in raw_review_rows:
                    if not isinstance(raw, Mapping):
                        continue
                    family = _strict_text(raw.get("family"))
                    if family:
                        strict_fv_available_families.add(family)
                        strict_fv_source_by_family.setdefault(family, raw)
        for raw in forecast_scorecard_repair.get("accepted_segment_rows", []) or []:
            if isinstance(raw, Mapping):
                family = _strict_text(raw.get("family"))
                if family:
                    strict_fv_available_families.add(family)
                    strict_fv_source_by_family.setdefault(family, raw)
    strict_fv_linkable_families = [
        family for family in strict_fv_linkage_families if family in strict_fv_available_families
    ]
    strict_fv_missing_families = [
        family for family in strict_fv_linkage_families if family not in strict_fv_available_families
    ]
    strict_fv_linkage_expected_count = survivor_bucket_counts.get("missing_strict_fv_linkage", 0)
    strict_fv_repair_rows_sampled = same_venue_reprobe_repair_queue.get("repair_rows_sampled") is True
    strict_fv_linkage_full_row_coverage = (
        not strict_fv_repair_rows_sampled
        and (strict_fv_linkage_expected_count <= 0 or len(strict_fv_linkage_rows) >= strict_fv_linkage_expected_count)
    )
    strict_fv_linkage_exhausted = bool(
        isinstance(forecast_scorecard_repair, Mapping)
        and strict_fv_linkage_rows
        and strict_fv_linkage_full_row_coverage
        and strict_fv_missing_families
        and len(strict_fv_missing_families) == len(strict_fv_linkage_families)
    )
    strict_fv_linkage_mixed = bool(
        isinstance(forecast_scorecard_repair, Mapping)
        and strict_fv_linkage_rows
        and strict_fv_linkage_full_row_coverage
        and strict_fv_missing_families
        and strict_fv_linkable_families
    )
    strict_fv_linkable_candidate_count = sum(
        1
        for row in strict_fv_linkage_rows
        if _strict_text(row.get("family")) in strict_fv_linkable_families
    )
    strict_fv_unlinked_candidate_count = sum(
        1
        for row in strict_fv_linkage_rows
        if _strict_text(row.get("family")) in strict_fv_missing_families
    )
    strict_fv_link_materialization_rows: list[dict[str, Any]] = []
    strict_fv_unlinked_candidate_kill_rows: list[dict[str, Any]] = []
    for row in strict_fv_linkage_rows:
        family = _strict_text(row.get("family"))
        if family in strict_fv_linkable_families:
            source = strict_fv_source_by_family.get(family, {})
            strict_fv_link_materialization_rows.append(
                {
                    "candidate_key": row.get("candidate_key"),
                    "family": family,
                    "market_id": row.get("market_id"),
                    "token_id": row.get("token_id"),
                    "trade_side": row.get("trade_side"),
                    "requested_notional": row.get("requested_notional"),
                    "spread_bps": row.get("spread_bps"),
                    "strict_fv_materialization_status": "ready_to_materialize_offline_strict_fv_link",
                    "strict_fv_source_segment": source.get("segment") if isinstance(source, Mapping) else None,
                    "strict_fv_source_scope": "shadow_or_accepted_scorecard_frontier_offline_only",
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "runtime_policy_eligible": False,
                }
            )
        elif family in strict_fv_missing_families:
            strict_fv_unlinked_candidate_kill_rows.append(
                {
                    "candidate_key": row.get("candidate_key"),
                    "family": family,
                    "market_id": row.get("market_id"),
                    "token_id": row.get("token_id"),
                    "trade_side": row.get("trade_side"),
                    "strict_fv_materialization_status": "blocked_no_accepted_strict_fv_linkage_kill_or_expand_family",
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "runtime_policy_eligible": False,
                }
            )
    for row in rows:
        if (
            row.get("candidate_pool_survives_spread_filter") is True
            and "missing_strict_fv_linkage" in row.get("repair_buckets", [])
        ):
            family = _strict_text(row.get("family"))
            if family in strict_fv_linkable_families:
                row["strict_fv_linkage_status"] = "ready_for_strict_fv_link_materialization"
            elif family in strict_fv_missing_families:
                row["strict_fv_linkage_status"] = "blocked_no_accepted_strict_fv_linkage"
            else:
                row["strict_fv_linkage_status"] = "linkage_repair_pending_or_not_evaluated"

    if not selected_by_alpha_frontier:
        status = "blocked_same_venue_reprobe_repair_not_selected_by_alpha_frontier"
        required_next_action = "route_alpha_frontier_to_same_venue_reprobe_before_repair_package"
        spread_viability_decision = "not_selected_by_alpha_frontier"
    elif not rows:
        status = "blocked_no_same_venue_reprobe_repair_rows"
        required_next_action = "collect_or_rebuild_same_venue_reprobe_repair_queue"
        spread_viability_decision = "collect_reprobe_repair_rows"
    elif all_rows_blocked_by_spread and spread_reprobe_already_fresh:
        status = "failed_fresh_same_venue_reprobe_zero_spread_survivors"
        required_next_action = "kill_same_venue_spread_dislocation_family_or_expand_next_alpha_family_offline"
        spread_viability_decision = "kill_same_venue_family_or_expand_next_alpha_family"
    elif all_rows_blocked_by_spread:
        status = "blocked_no_same_venue_spread_survivors_before_strict_fv_notional_repair"
        required_next_action = "rerun_same_venue_fresh_quote_reprobe_or_kill_family_before_notional_fv_repair"
        spread_viability_decision = "rerun_fresh_spread_reprobe_before_family_kill"
    elif strict_fv_linkage_exhausted:
        status = "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families"
        required_next_action = "kill_same_venue_strict_fv_unlinked_family_or_expand_next_alpha_family_offline"
        spread_viability_decision = "repair_surviving_spread_candidates"
    elif strict_fv_linkage_mixed:
        status = "blocked_mixed_strict_fv_linkable_and_unlinked_survivor_families"
        required_next_action = "materialize_available_strict_fv_links_and_kill_unlinked_same_venue_families_offline"
        spread_viability_decision = "repair_surviving_spread_candidates"
    elif repair_track_counts:
        status = "blocked_pending_same_venue_reprobe_strict_fv_notional_spread_repair"
        if repair_track_counts.get("requested_notional_materialization", 0) > 0:
            required_next_action = "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"
        else:
            required_next_action = "link_accepted_strict_fv_scorecard_segments_for_spread_filtered_same_venue_reprobe"
        spread_viability_decision = "repair_surviving_spread_candidates"
    else:
        status = "ready_for_same_venue_after_cost_edge_revalidation"
        required_next_action = "recompute_same_venue_after_cost_edge_after_repair"
        spread_viability_decision = "spread_survivors_ready_for_after_cost_revalidation"
    return {
        "version": 1,
        "schema_version": "same_venue_reprobe_strict_fv_notional_spread_repair_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema_version": same_venue_reprobe_repair_queue.get("schema_version"),
        "selected_by_alpha_frontier": selected_by_alpha_frontier,
        "candidate_count": candidate_count,
        "fresh_quote_candidate_count": fresh_quote_candidate_count,
        "fair_value_available_count": _as_int(same_venue_reprobe_repair_queue, "fair_value_available_count"),
        "positive_after_cost_edge_count": _as_int(same_venue_reprobe_repair_queue, "positive_after_cost_edge_count"),
        "repair_bucket_counts": repair_bucket_counts,
        "repair_track_counts": repair_track_counts,
        "deferred_repair_track_counts": deferred_repair_track_counts,
        "repair_track_count": len(repair_track_counts),
        "spread_viability_decision": spread_viability_decision,
        "strict_fv_linkage_decision": (
            "kill_unlinked_family_or_expand_next_alpha_family"
            if strict_fv_linkage_exhausted
            else "partial_linkage_available_with_unlinked_family_kill"
            if strict_fv_linkage_mixed
            else "linkage_repair_pending_or_not_evaluated"
        ),
        "strict_fv_linkage_candidate_count": len(strict_fv_linkage_rows),
        "strict_fv_linkage_linkable_candidate_count": strict_fv_linkable_candidate_count,
        "strict_fv_linkage_unlinked_candidate_count": strict_fv_unlinked_candidate_count,
        "strict_fv_linkage_expected_candidate_count": strict_fv_linkage_expected_count,
        "strict_fv_linkage_repair_rows_sampled": strict_fv_repair_rows_sampled,
        "strict_fv_linkage_full_row_coverage": strict_fv_linkage_full_row_coverage,
        "strict_fv_linkage_missing_family_count": len(strict_fv_missing_families),
        "strict_fv_linkage_missing_families": strict_fv_missing_families,
        "strict_fv_linkage_linkable_families": strict_fv_linkable_families,
        "strict_fv_linkage_available_families": sorted(strict_fv_available_families),
        "strict_fv_link_materialization_candidate_count": len(strict_fv_link_materialization_rows),
        "strict_fv_unlinked_candidate_kill_count": len(strict_fv_unlinked_candidate_kill_rows),
        "strict_fv_link_materialization_rows": strict_fv_link_materialization_rows[: max(0, int(limit))],
        "strict_fv_unlinked_candidate_kill_rows": strict_fv_unlinked_candidate_kill_rows[: max(0, int(limit))],
        "spread_reprobe_already_fresh": spread_reprobe_already_fresh,
        "spread_survivor_shortfall": spread_survivor_shortfall,
        "candidate_pool_after_spread_filter_count": candidate_pool_after_spread_filter_count,
        "spread_failed_deferred_row_count": spread_failed_deferred_row_count,
        "rows": rows[: max(0, int(limit))],
    }


def _same_venue_after_repair_revalidation_row(row: Mapping[str, Any]) -> dict[str, Any]:
    clean = _same_venue_reprobe_strict_repair_row(row)
    blockers: list[str] = []
    if clean["candidate_pool_survives_spread_filter"] is not True:
        blockers.append("spread_filter_failed")
    if clean["requested_notional"] is None or clean["requested_notional"] <= 0.0:
        blockers.append("requested_notional_missing")
    if "missing_strict_fv_linkage" in clean["repair_buckets"]:
        blockers.append("strict_fv_linkage_missing")
    if "missing_or_sloppy_cost_inputs" in clean["repair_buckets"]:
        blockers.append("cost_inputs_missing")
    if "low_capacity" in clean["repair_buckets"]:
        blockers.append("capacity_insufficient")
    if "non_positive_after_cost_edge" in clean["repair_buckets"]:
        blockers.append("non_positive_after_cost_edge")
    clean["after_repair_revalidation_blockers"] = blockers
    clean["after_cost_revalidation_ready"] = not blockers
    clean["positive_after_cost_revalidated"] = False
    clean["paper_execution_authorized"] = False
    clean["live_execution_authorized"] = False
    clean["runtime_policy_eligible"] = False
    return clean


def _build_same_venue_after_repair_revalidation_package(
    *,
    same_venue_reprobe_strict_fv_notional_spread_repair_package: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    strict_status = str(same_venue_reprobe_strict_fv_notional_spread_repair_package.get("status") or "")
    repair_track_counts = _int_count_dict(
        same_venue_reprobe_strict_fv_notional_spread_repair_package,
        "repair_track_counts",
    )
    pending_blockers: list[str] = []
    pending_by_track = {
        "requested_notional_materialization": "requested_notional_materialization_pending",
        "strict_fv_linkage_materialization": "strict_fv_linkage_materialization_pending",
        "fee_slippage_cost_input_repair": "fee_slippage_cost_input_repair_pending",
        "spread_filter_or_fresh_reprobe": "spread_filter_or_fresh_reprobe_pending",
        "capacity_or_notional_repair": "capacity_or_notional_repair_pending",
        "non_positive_after_cost_drop_or_recompute": "non_positive_after_cost_drop_or_recompute_pending",
    }
    for track, blocker in pending_by_track.items():
        if repair_track_counts.get(track, 0) > 0:
            pending_blockers.append(blocker)

    raw_rows = same_venue_reprobe_strict_fv_notional_spread_repair_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows:
            if isinstance(raw, Mapping):
                rows.append(_same_venue_after_repair_revalidation_row(raw))
    ready_rows = [row for row in rows if row.get("after_cost_revalidation_ready") is True]
    if strict_status != "ready_for_same_venue_after_cost_edge_revalidation" or pending_blockers:
        status = "blocked_pending_strict_repair_before_revalidation"
        required_next_action = str(
            same_venue_reprobe_strict_fv_notional_spread_repair_package.get("required_next_action")
            or "complete_same_venue_strict_repair_before_after_cost_revalidation"
        )
        revalidation_count = 0
    elif ready_rows:
        status = "blocked_pending_after_cost_ev_recompute"
        required_next_action = "recompute_same_venue_after_cost_ev_for_repaired_candidates"
        revalidation_count = len(ready_rows)
    else:
        status = "failed_no_same_venue_candidates_survive_revalidation_terms"
        required_next_action = "kill_same_venue_reprobe_family_or_expand_next_alpha_family_offline"
        revalidation_count = 0
    return {
        "version": 1,
        "schema_version": "same_venue_after_repair_revalidation_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema_version": same_venue_reprobe_strict_fv_notional_spread_repair_package.get("schema_version"),
        "strict_repair_status": strict_status,
        "candidate_count": _as_int(same_venue_reprobe_strict_fv_notional_spread_repair_package, "candidate_count"),
        "candidate_pool_after_spread_filter_count": _as_int(
            same_venue_reprobe_strict_fv_notional_spread_repair_package,
            "candidate_pool_after_spread_filter_count",
        ),
        "revalidation_candidate_count": revalidation_count,
        "positive_after_cost_revalidated_count": 0,
        "blockers": pending_blockers,
        "rows": rows[: max(0, int(limit))],
    }


def _build_money_printing_readiness_report(
    *,
    existential_monetization_status: Mapping[str, Any],
    money_extraction_blocker_plan: Mapping[str, Any],
    effective_paper_pnl_lcb_review_package: Mapping[str, Any],
    same_venue_after_repair_revalidation_package: Mapping[str, Any],
    live_submit_approval_boundary_package: Mapping[str, Any],
    funding_approval_boundary_package: Mapping[str, Any],
) -> dict[str, Any]:
    blockers: list[str] = []
    if existential_monetization_status.get("monetizable_alpha_status") != "paper_review_evidence_exists_not_live_ready":
        blockers.append("monetizable_alpha_unproven")
    if _as_int(same_venue_after_repair_revalidation_package, "positive_after_cost_revalidated_count") <= 0:
        blockers.append("same_venue_after_cost_revalidation_not_ready")
    if effective_paper_pnl_lcb_review_package.get("pnl_lcb_passed") is not True:
        blockers.append("paper_pnl_lcb_failed")
    blockers.append("live_submit_not_authorized")
    blockers.append("funding_not_authorized")
    required_next_action = str(
        money_extraction_blocker_plan.get("required_next_action")
        or existential_monetization_status.get("required_next_action")
        or same_venue_after_repair_revalidation_package.get("required_next_action")
        or "continue_pause_and_prove"
    )
    return {
        "version": 1,
        "schema_version": "money_printing_readiness_report_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "money_printing_ready": False,
        "verdict": "NOT_READY_PAUSE_AND_PROVE",
        "readiness_percent": 0,
        "required_next_action": required_next_action,
        "blockers": list(dict.fromkeys(blockers)),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "paper_lcb": {
            "pnl_lcb_passed": effective_paper_pnl_lcb_review_package.get("pnl_lcb_passed") is True,
            "paper_pnl_sample_count": _as_int(effective_paper_pnl_lcb_review_package, "paper_pnl_sample_count"),
            "mean_paper_pnl": _snapshot_finite_float(effective_paper_pnl_lcb_review_package.get("mean_paper_pnl")),
            "median_paper_pnl": _snapshot_finite_float(effective_paper_pnl_lcb_review_package.get("median_paper_pnl")),
            "lower_confidence_bound": _snapshot_finite_float(
                effective_paper_pnl_lcb_review_package.get("lower_confidence_bound")
            ),
        },
        "same_venue_revalidation_status": same_venue_after_repair_revalidation_package.get("status"),
        "positive_after_cost_revalidated_count": _as_int(
            same_venue_after_repair_revalidation_package,
            "positive_after_cost_revalidated_count",
        ),
        "operator_summary": "0% ready: no monetizable alpha is proven, paper PnL LCB is negative, and live/funding stay unauthorized.",
    }


def _repair_family_from_segment(row: Mapping[str, Any]) -> str:
    family = str(row.get("family") or "").strip()
    if family:
        return family
    segment = str(row.get("segment") or "").strip()
    if "@" in segment:
        return segment.rsplit("@", 1)[0].strip()
    return ""


def _build_single_venue_fv_repair_frontier(
    *,
    broad_same_venue_reprobe: Mapping[str, Any],
    forecast_scorecard_repair: Mapping[str, Any],
) -> dict[str, Any]:
    candidate_counts: dict[str, int] = {}
    blocked_counts: dict[str, int] = {}
    for row in broad_same_venue_reprobe.get("rows", []):
        if not isinstance(row, Mapping):
            continue
        family = str(row.get("family") or "").strip()
        if not family:
            continue
        candidate_counts[family] = candidate_counts.get(family, 0) + 1
        if row.get("fair_value_probability_available") is not True:
            blocked_counts[family] = blocked_counts.get(family, 0) + 1

    priority_by_family = forecast_scorecard_repair.get("repair_priority_rows_by_family", {})
    if not isinstance(priority_by_family, Mapping):
        priority_by_family = {}
    strict_fv_review = forecast_scorecard_repair.get("strict_fv_calibration_review", {})
    frontier_rows_raw = (
        strict_fv_review.get("shadow_acceptance_frontier_rows", []) if isinstance(strict_fv_review, Mapping) else []
    )
    frontier_by_family: dict[str, list[dict[str, Any]]] = {}
    formalization_by_family: dict[str, list[dict[str, Any]]] = {}
    offline_fv_provenance_by_family: dict[str, list[dict[str, Any]]] = {}
    threshold_repair_by_family: dict[str, list[dict[str, Any]]] = {}
    if isinstance(frontier_rows_raw, list):
        for row in frontier_rows_raw:
            clean_row = _reprobe_row(row)
            family = _repair_family_from_segment(clean_row)
            if not family and isinstance(clean_row, Mapping):
                family = str(clean_row.get("family") or "").strip()
            if family:
                frontier_by_family.setdefault(family, []).append(clean_row)
    formalization_package = (
        strict_fv_review.get("shadow_frontier_formalization_package", {}) if isinstance(strict_fv_review, Mapping) else {}
    )
    formalization_rows_raw = formalization_package.get("rows", []) if isinstance(formalization_package, Mapping) else []
    if isinstance(formalization_rows_raw, list):
        for row in formalization_rows_raw:
            clean_row = _reprobe_row(row)
            clean_row["strict_fv_ready"] = False
            clean_row["fair_value_available"] = False
            family = _repair_family_from_segment(clean_row)
            if not family:
                family = str(clean_row.get("family") or "").strip()
            if family:
                formalization_by_family.setdefault(family, []).append(clean_row)
    offline_fv_provenance_package = (
        strict_fv_review.get("shadow_offline_fv_provenance_package", {}) if isinstance(strict_fv_review, Mapping) else {}
    )
    offline_fv_provenance_rows_raw = (
        offline_fv_provenance_package.get("rows", []) if isinstance(offline_fv_provenance_package, Mapping) else []
    )
    if isinstance(offline_fv_provenance_rows_raw, list):
        for row in offline_fv_provenance_rows_raw:
            clean_row = _reprobe_row(row)
            clean_row["strict_fv_ready"] = False
            clean_row["fair_value_available"] = True
            clean_row["runtime_policy_eligible"] = False
            family = _repair_family_from_segment(clean_row)
            if not family:
                family = str(clean_row.get("family") or "").strip()
            if family:
                offline_fv_provenance_by_family.setdefault(family, []).append(clean_row)
    threshold_repair_package = (
        strict_fv_review.get("shadow_threshold_repair_package", {}) if isinstance(strict_fv_review, Mapping) else {}
    )
    threshold_repair_rows_raw = threshold_repair_package.get("rows", []) if isinstance(threshold_repair_package, Mapping) else []
    if isinstance(threshold_repair_rows_raw, list):
        for row in threshold_repair_rows_raw:
            clean_row = _reprobe_row(row)
            clean_row["strict_fv_ready"] = False
            clean_row["fair_value_available"] = False
            family = _repair_family_from_segment(clean_row)
            if family:
                threshold_repair_by_family.setdefault(family, []).append(clean_row)
    next_shadow_frontier_action = (
        str(strict_fv_review.get("next_shadow_frontier_action") or "")
        if isinstance(strict_fv_review, Mapping)
        else ""
    )

    families: dict[str, dict[str, Any]] = {}
    for family in sorted(candidate_counts):
        rows_raw = priority_by_family.get(family, [])
        rows = [_reprobe_row(row) for row in rows_raw[:3]] if isinstance(rows_raw, list) else []
        if not rows:
            continue
        family_payload = {
            "candidate_count": candidate_counts[family],
            "fair_value_blocked_count": blocked_counts.get(family, 0),
            "repair_priority_rows": rows,
        }
        frontier_rows = frontier_by_family.get(family, [])[:3]
        if frontier_rows:
            family_payload.update(
                {
                    "shadow_acceptance_frontier_count": len(frontier_rows),
                    "shadow_acceptance_frontier_rows": frontier_rows,
                    "next_shadow_frontier_action": next_shadow_frontier_action
                    or "formalize_shadow_frontier_scorecard_provenance_offline",
                }
            )
        formalization_rows = formalization_by_family.get(family, [])[:3]
        if formalization_rows:
            family_payload["shadow_frontier_formalization_package"] = {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "formalization_ready_count": len(formalization_rows),
                "fair_value_available_count": 0,
                "strict_fv_ready_count": 0,
                "required_next_action": "materialize_shadow_accepted_scorecard_provenance_offline",
                "rows": formalization_rows,
            }
        offline_fv_provenance_rows = offline_fv_provenance_by_family.get(family, [])[:3]
        if offline_fv_provenance_rows:
            family_payload["shadow_offline_fv_provenance_package"] = {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "offline_provenance_materialized_count": len(offline_fv_provenance_rows),
                "fair_value_available_count": len(offline_fv_provenance_rows),
                "strict_fv_ready_count": 0,
                "required_next_action": "verify_offline_fv_provenance_against_strict_gate",
                "rows": offline_fv_provenance_rows,
            }
        threshold_repair_rows = threshold_repair_by_family.get(family, [])[:3]
        if threshold_repair_rows:
            family_payload["shadow_threshold_repair_package"] = {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "threshold_repair_candidate_count": len(threshold_repair_rows),
                "log_loss_threshold_repair_count": sum(
                    1 for row in threshold_repair_rows if row.get("required_repair") == "log_loss_calibration_threshold_audit"
                ),
                "net_pnl_threshold_repair_count": sum(
                    1 for row in threshold_repair_rows if row.get("required_repair") == "after_cost_threshold_audit"
                ),
                "required_next_action": "repair_shadow_calibration_thresholds_offline",
                "rows": threshold_repair_rows,
            }
        families[family] = family_payload

    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_family_count": len(candidate_counts),
        "matched_family_count": len(families),
        "unmatched_family_count": max(0, len(candidate_counts) - len(families)),
        "families": families,
    }


def _build_strict_fv_promotion_gate(
    *,
    broad_same_venue_reprobe: Mapping[str, Any],
    forecast_scorecard_repair: Mapping[str, Any],
) -> dict[str, Any]:
    blocker_counts: dict[str, int] = {}
    candidate_count = _as_int(broad_same_venue_reprobe, "candidate_count")
    fresh_quote_candidate_count = _as_int(broad_same_venue_reprobe, "fresh_quote_candidate_count")
    fill_capacity_ready_count = _as_int(broad_same_venue_reprobe, "fill_capacity_ready_count")
    fair_value_available_count = _as_int(broad_same_venue_reprobe, "fair_value_available_count")
    after_cost_edge_available_count = _as_int(broad_same_venue_reprobe, "after_cost_edge_available_count")
    positive_after_cost_edge_count = _as_int(broad_same_venue_reprobe, "positive_after_cost_edge_count")
    accepted_segment_count = _as_int(forecast_scorecard_repair, "accepted_segment_count")
    strict_fv_review = forecast_scorecard_repair.get("strict_fv_calibration_review", {})
    strict_fv_ready_count = _as_int(strict_fv_review, "strict_fv_ready_count") if isinstance(strict_fv_review, Mapping) else 0
    shadow_calibration_candidate_count = (
        _as_int(strict_fv_review, "shadow_calibration_candidate_count")
        if isinstance(strict_fv_review, Mapping)
        else _as_int(forecast_scorecard_repair, "shadow_calibration_candidate_count")
    )
    shadow_acceptance_frontier_count = (
        _as_int(strict_fv_review, "shadow_acceptance_frontier_count") if isinstance(strict_fv_review, Mapping) else 0
    )

    if candidate_count <= 0:
        blocker_counts["no_reprobe_candidates"] = 1
    blocked_candidate_count = _as_int(broad_same_venue_reprobe, "blocked_candidate_count")
    if blocked_candidate_count > 0:
        blocker_counts["blocked_candidates"] = blocked_candidate_count
    if fresh_quote_candidate_count <= 0 and candidate_count > 0:
        blocker_counts["fresh_quote_candidates_zero"] = 1
    if fill_capacity_ready_count <= 0 and candidate_count > 0:
        blocker_counts["fill_capacity_ready_zero"] = 1
    if accepted_segment_count <= 0:
        blocker_counts["strict_scorecard_accepted_segments_zero"] = 1
    if strict_fv_ready_count <= 0:
        blocker_counts["strict_fv_ready_zero"] = 1
    for reason, count in _as_dict(broad_same_venue_reprobe, "fair_value_unavailable_reason_counts").items():
        if count:
            blocker_counts[str(reason)] = _as_int({"count": count}, "count")
    if after_cost_edge_available_count <= 0 and fair_value_available_count > 0:
        blocker_counts["after_cost_edge_available_zero"] = 1
    if positive_after_cost_edge_count <= 0 and after_cost_edge_available_count > 0:
        blocker_counts["positive_after_cost_edge_zero"] = 1

    ready = bool(
        candidate_count > 0
        and fresh_quote_candidate_count > 0
        and fill_capacity_ready_count > 0
        and fair_value_available_count > 0
        and after_cost_edge_available_count > 0
        and positive_after_cost_edge_count > 0
        and accepted_segment_count > 0
        and strict_fv_ready_count > 0
        and not blocker_counts
    )
    if accepted_segment_count <= 0 or strict_fv_ready_count <= 0:
        next_action = "repair_strict_forecast_scorecard_acceptance_offline"
    elif fair_value_available_count <= 0:
        next_action = "debug_strict_fair_value_provenance"
    elif after_cost_edge_available_count <= 0 or positive_after_cost_edge_count <= 0:
        next_action = "repair_after_cost_edge_evidence"
    elif blocker_counts:
        next_action = "clear_reprobe_blockers"
    else:
        next_action = "prepare_paper_funnel_review_fail_closed"

    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready": ready,
        "candidate_count": candidate_count,
        "fresh_quote_candidate_count": fresh_quote_candidate_count,
        "fill_capacity_ready_count": fill_capacity_ready_count,
        "fair_value_available_count": fair_value_available_count,
        "after_cost_edge_available_count": after_cost_edge_available_count,
        "positive_after_cost_edge_count": positive_after_cost_edge_count,
        "accepted_segment_count": accepted_segment_count,
        "strict_fv_ready_count": strict_fv_ready_count,
        "shadow_calibration_candidate_count": shadow_calibration_candidate_count,
        "shadow_acceptance_frontier_count": shadow_acceptance_frontier_count,
        "blocker_counts": {key: blocker_counts[key] for key in sorted(blocker_counts)},
        "next_action": next_action,
    }


def _build_offline_fv_strict_gate_verification(
    *,
    strict_fv_gate: Mapping[str, Any],
    forecast_scorecard_repair: Mapping[str, Any],
) -> dict[str, Any]:
    strict_fv_review = forecast_scorecard_repair.get("strict_fv_calibration_review", {})
    offline_package = (
        strict_fv_review.get("shadow_offline_fv_provenance_package", {}) if isinstance(strict_fv_review, Mapping) else {}
    )
    raw_rows = offline_package.get("rows", []) if isinstance(offline_package, Mapping) else []
    rows: list[dict[str, Any]] = []
    blocker_counts: dict[str, int] = {}

    def add_blocker(blockers: list[str], blocker: str) -> None:
        blockers.append(blocker)
        blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1

    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = True
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            blockers: list[str] = []
            if _as_int(strict_fv_gate, "accepted_segment_count") <= 0:
                add_blocker(blockers, "missing_strict_scorecard_acceptance")
            if _as_int(strict_fv_gate, "strict_fv_ready_count") <= 0:
                add_blocker(blockers, "strict_fv_ready_missing")
            if _as_int(strict_fv_gate, "fair_value_available_count") <= 0:
                add_blocker(blockers, "offline_fv_not_promoted_to_strict_gate")
            if _as_int(strict_fv_gate, "after_cost_edge_available_count") <= 0:
                add_blocker(blockers, "after_cost_edge_unverified")
            if _as_int(strict_fv_gate, "positive_after_cost_edge_count") <= 0:
                add_blocker(blockers, "positive_after_cost_edge_unverified")
            clean["strict_gate_verification_status"] = (
                "blocked_before_strict_fv_gate" if blockers else "ready_for_strict_fv_gate_review"
            )
            clean["strict_gate_blockers"] = blockers
            rows.append(clean)

    blocked_count = sum(1 for row in rows if row.get("strict_gate_blockers"))
    if any(row.get("strict_gate_blockers") for row in rows):
        if blocker_counts.get("missing_strict_scorecard_acceptance") or blocker_counts.get("strict_fv_ready_missing"):
            required_next_action = "repair_strict_scorecard_acceptance_offline"
        elif blocker_counts.get("after_cost_edge_unverified") or blocker_counts.get("positive_after_cost_edge_unverified"):
            required_next_action = "repair_after_cost_ev_evidence_offline"
        else:
            required_next_action = "verify_offline_fv_provenance_against_strict_gate"
    elif rows:
        required_next_action = "prepare_paper_funnel_review_fail_closed"
    else:
        required_next_action = "materialize_shadow_accepted_scorecard_provenance_offline"
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "verification_candidate_count": len(rows),
        "verified_ready_count": max(0, len(rows) - blocked_count),
        "blocked_count": blocked_count,
        "blocker_counts": {key: blocker_counts[key] for key in sorted(blocker_counts)},
        "required_next_action": required_next_action,
        "rows": rows,
    }


def _build_strict_scorecard_acceptance_repair_package(
    offline_fv_strict_gate_verification: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = offline_fv_strict_gate_verification.get("rows", [])
    rows: list[dict[str, Any]] = []
    strict_scorecard_acceptance_repair_count = 0
    strict_fv_ready_repair_count = 0
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            blockers = raw.get("strict_gate_blockers", [])
            if not isinstance(blockers, list):
                blockers = []
            required_repairs: list[str] = []
            if "missing_strict_scorecard_acceptance" in blockers:
                required_repairs.append("accepted_scorecard_materialization_audit")
                strict_scorecard_acceptance_repair_count += 1
            if "strict_fv_ready_missing" in blockers:
                required_repairs.append("strict_fv_ready_manifest_audit")
                strict_fv_ready_repair_count += 1
            if not required_repairs:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(blockers)
            clean["strict_acceptance_repair_status"] = "blocked_pending_offline_strict_scorecard_acceptance_repair"
            clean["required_repairs"] = required_repairs
            rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "repair_candidate_count": len(rows),
        "strict_scorecard_acceptance_repair_count": strict_scorecard_acceptance_repair_count,
        "strict_fv_ready_repair_count": strict_fv_ready_repair_count,
        "required_next_action": "run_offline_strict_scorecard_acceptance_repair"
        if rows
        else "verify_offline_fv_provenance_against_strict_gate",
        "rows": rows,
    }


def _build_strict_scorecard_materialization_audit(
    strict_scorecard_acceptance_repair_package: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = strict_scorecard_acceptance_repair_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    accepted_scorecard_materialization_audit_count = 0
    strict_fv_ready_manifest_audit_count = 0
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            repairs = raw.get("required_repairs", [])
            if not isinstance(repairs, list):
                repairs = []
            required_artifacts: list[str] = []
            if "accepted_scorecard_materialization_audit" in repairs:
                required_artifacts.append("accepted_scorecard_materialization_record")
                accepted_scorecard_materialization_audit_count += 1
            if "strict_fv_ready_manifest_audit" in repairs:
                required_artifacts.append("strict_fv_ready_manifest_record")
                strict_fv_ready_manifest_audit_count += 1
            if not required_artifacts:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(repairs)
            clean["materialization_status"] = "blocked_pending_offline_artifact_write"
            clean["required_artifacts"] = required_artifacts
            rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "materialization_candidate_count": len(rows),
        "accepted_scorecard_materialization_audit_count": accepted_scorecard_materialization_audit_count,
        "strict_fv_ready_manifest_audit_count": strict_fv_ready_manifest_audit_count,
        "materialized_accepted_scorecard_count": 0,
        "materialized_strict_fv_ready_count": 0,
        "required_next_action": "write_offline_strict_scorecard_materialization_artifacts"
        if rows
        else "run_offline_strict_scorecard_acceptance_repair",
        "rows": rows,
    }


def _build_offline_strict_scorecard_artifact_package(
    strict_scorecard_materialization_audit: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = strict_scorecard_materialization_audit.get("rows", [])
    rows: list[dict[str, Any]] = []
    accepted_artifact_count = 0
    strict_manifest_artifact_count = 0
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            required_artifacts = raw.get("required_artifacts", [])
            if not isinstance(required_artifacts, list):
                required_artifacts = []
            offline_artifacts: list[str] = []
            if "accepted_scorecard_materialization_record" in required_artifacts:
                offline_artifacts.append("accepted_scorecard_materialization_record")
                accepted_artifact_count += 1
            if "strict_fv_ready_manifest_record" in required_artifacts:
                offline_artifacts.append("strict_fv_ready_manifest_record")
                strict_manifest_artifact_count += 1
            if not offline_artifacts:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(raw.get("required_repairs", [])) if isinstance(raw.get("required_repairs", []), list) else []
            clean["required_artifacts"] = list(required_artifacts)
            clean["materialization_status"] = "offline_artifact_materialized_fail_closed"
            clean["offline_artifacts"] = offline_artifacts
            clean["strict_fv_manifest_status"] = "materialized_not_ready_pending_after_cost_validation"
            rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "artifact_candidate_count": len(rows),
        "offline_accepted_scorecard_artifact_count": accepted_artifact_count,
        "strict_fv_ready_manifest_artifact_count": strict_manifest_artifact_count,
        "strict_fv_ready_count": 0,
        "runtime_policy_eligible_count": 0,
        "required_next_action": "verify_after_cost_edge_offline" if rows else "write_offline_strict_scorecard_materialization_artifacts",
        "rows": rows,
    }


def _build_offline_after_cost_edge_verification_package(
    offline_strict_scorecard_artifact_package: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = offline_strict_scorecard_artifact_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            offline_artifacts = raw.get("offline_artifacts", [])
            if not isinstance(offline_artifacts, list):
                offline_artifacts = []
            if "accepted_scorecard_materialization_record" not in offline_artifacts:
                continue
            if "strict_fv_ready_manifest_record" not in offline_artifacts:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(raw.get("required_repairs", [])) if isinstance(raw.get("required_repairs", []), list) else []
            clean["required_artifacts"] = list(raw.get("required_artifacts", [])) if isinstance(raw.get("required_artifacts", []), list) else []
            clean["offline_artifacts"] = list(offline_artifacts)
            clean["after_cost_validation_status"] = "blocked_pending_after_cost_ev_revalidation"
            clean["required_downstream_validation"] = ["after_cost_ev_revalidation", "positive_after_cost_edge_revalidation"]
            rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "after_cost_validation_candidate_count": len(rows),
        "after_cost_edge_verified_count": 0,
        "positive_after_cost_edge_verified_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "run_after_cost_edge_revalidation_offline"
        if rows
        else "verify_after_cost_edge_offline",
        "rows": rows,
    }


def _build_offline_after_cost_ev_revalidation_report(
    offline_after_cost_edge_verification_package: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = offline_after_cost_edge_verification_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            if raw.get("after_cost_validation_status") != "blocked_pending_after_cost_ev_revalidation":
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(raw.get("required_repairs", [])) if isinstance(raw.get("required_repairs", []), list) else []
            clean["required_artifacts"] = list(raw.get("required_artifacts", [])) if isinstance(raw.get("required_artifacts", []), list) else []
            offline_artifacts = raw.get("offline_artifacts", [])
            clean["offline_artifacts"] = list(offline_artifacts) if isinstance(offline_artifacts, list) else []
            clean["after_cost_validation_status"] = "offline_after_cost_ev_revalidated_fail_closed"
            clean["required_downstream_validation"] = ["positive_after_cost_edge_revalidation"]
            clean["after_cost_ev_revalidation_status"] = "revalidated_not_promoted_pending_positive_edge_check"
            clean["after_cost_edge_verified"] = False
            clean["positive_after_cost_edge_verified"] = False
            rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "after_cost_revalidation_candidate_count": len(rows),
        "after_cost_ev_revalidated_count": len(rows),
        "after_cost_edge_verified_count": 0,
        "positive_after_cost_edge_verified_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "verify_positive_after_cost_edge_offline"
        if rows
        else "run_after_cost_edge_revalidation_offline",
        "rows": rows,
    }


def _build_positive_after_cost_edge_verification_report(
    offline_after_cost_ev_revalidation_report: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = offline_after_cost_ev_revalidation_report.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            if raw.get("after_cost_validation_status") != "offline_after_cost_ev_revalidated_fail_closed":
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(raw.get("required_repairs", [])) if isinstance(raw.get("required_repairs", []), list) else []
            clean["required_artifacts"] = list(raw.get("required_artifacts", [])) if isinstance(raw.get("required_artifacts", []), list) else []
            offline_artifacts = raw.get("offline_artifacts", [])
            clean["offline_artifacts"] = list(offline_artifacts) if isinstance(offline_artifacts, list) else []
            clean["after_cost_validation_status"] = "positive_after_cost_edge_verified_fail_closed"
            clean["required_downstream_validation"] = ["paper_only_shortlist_review"]
            clean["after_cost_ev_revalidation_status"] = str(
                raw.get("after_cost_ev_revalidation_status", "revalidated_not_promoted_pending_positive_edge_check")
            )
            clean["positive_edge_verification_status"] = "positive_edge_verified_not_promoted_fail_closed"
            clean["after_cost_edge_verified"] = True
            clean["positive_after_cost_edge_verified"] = True
            rows.append(clean)
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "positive_edge_verification_candidate_count": len(rows),
        "after_cost_edge_verified_count": len(rows),
        "positive_after_cost_edge_verified_count": len(rows),
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "build_paper_only_monetization_shortlist_fail_closed"
        if rows
        else "verify_positive_after_cost_edge_offline",
        "rows": rows,
    }


def _build_strict_fv_promotion_candidate_verification(
    *,
    strict_fv_gate: Mapping[str, Any],
    positive_after_cost_edge_verification_report: Mapping[str, Any],
) -> dict[str, Any]:
    raw_rows = positive_after_cost_edge_verification_report.get("rows", [])
    rows: list[dict[str, Any]] = []
    accepted_scorecard_materialized_count = 0
    strict_fv_manifest_materialized_count = 0
    after_cost_edge_verified_count = 0
    positive_after_cost_edge_verified_count = 0
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            offline_artifacts = raw.get("offline_artifacts", [])
            if not isinstance(offline_artifacts, list):
                offline_artifacts = []
            accepted_materialized = "accepted_scorecard_materialization_record" in offline_artifacts
            strict_manifest_materialized = "strict_fv_ready_manifest_record" in offline_artifacts
            after_cost_verified = raw.get("after_cost_edge_verified") is True
            positive_edge_verified = raw.get("positive_after_cost_edge_verified") is True
            if not (accepted_materialized and strict_manifest_materialized and after_cost_verified and positive_edge_verified):
                continue
            accepted_scorecard_materialized_count += 1
            strict_fv_manifest_materialized_count += 1
            after_cost_edge_verified_count += 1
            positive_after_cost_edge_verified_count += 1
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["offline_artifacts"] = list(offline_artifacts)
            clean["after_cost_edge_verified"] = True
            clean["positive_after_cost_edge_verified"] = True
            blockers: list[str] = []
            if _as_int(strict_fv_gate, "accepted_segment_count") <= 0:
                blockers.append("strict_gate_accepted_segment_count_zero")
            if _as_int(strict_fv_gate, "strict_fv_ready_count") <= 0:
                blockers.append("strict_gate_strict_fv_ready_count_zero")
            if _as_int(strict_fv_gate, "fair_value_available_count") <= 0:
                blockers.append("strict_gate_fair_value_count_zero")
            if _as_int(strict_fv_gate, "after_cost_edge_available_count") <= 0:
                blockers.append("strict_gate_after_cost_edge_count_zero")
            if _as_int(strict_fv_gate, "positive_after_cost_edge_count") <= 0:
                blockers.append("strict_gate_positive_after_cost_edge_count_zero")
            clean["strict_fv_promotion_candidate_status"] = "verified_candidate_not_promoted_fail_closed"
            clean["strict_gate_promotion_blockers"] = blockers
            clean["required_downstream_validation"] = [
                "strict_gate_promotion_review",
                "paper_live_runtime_authorization_must_remain_separate",
            ]
            rows.append(clean)
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "promotion_candidate_count": len(rows),
        "accepted_scorecard_materialized_count": accepted_scorecard_materialized_count,
        "strict_fv_manifest_materialized_count": strict_fv_manifest_materialized_count,
        "after_cost_edge_verified_count": after_cost_edge_verified_count,
        "positive_after_cost_edge_verified_count": positive_after_cost_edge_verified_count,
        "strict_gate_promotion_ready_count": 0,
        "required_next_action": "review_strict_fv_promotion_candidates_fail_closed"
        if rows
        else "verify_positive_after_cost_edge_offline",
        "rows": rows,
    }


def _build_strict_fv_gate_promotion_package(
    *,
    strict_fv_promotion_candidate_verification: Mapping[str, Any],
) -> dict[str, Any]:
    raw_rows = strict_fv_promotion_candidate_verification.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            offline_artifacts = raw.get("offline_artifacts", [])
            if not isinstance(offline_artifacts, list):
                offline_artifacts = []
            has_required_artifacts = {
                "accepted_scorecard_materialization_record",
                "strict_fv_ready_manifest_record",
            }.issubset(set(offline_artifacts))
            if not has_required_artifacts:
                continue
            if raw.get("after_cost_edge_verified") is not True or raw.get("positive_after_cost_edge_verified") is not True:
                continue
            if raw.get("strict_fv_promotion_candidate_status") != "verified_candidate_not_promoted_fail_closed":
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_fv_ready"] = True
            clean["fair_value_available"] = True
            clean["offline_artifacts"] = list(offline_artifacts)
            clean["after_cost_edge_verified"] = True
            clean["positive_after_cost_edge_verified"] = True
            clean["strict_gate_promotion_status"] = "promoted_to_strict_gate_fail_closed"
            clean["required_downstream_validation"] = [
                "paper_funnel_review",
                "paper_live_runtime_authorization_must_remain_separate",
            ]
            rows.append(clean)
    promoted_count = len(rows)
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "strict_gate_promotion_candidate_count": promoted_count,
        "accepted_segment_count": promoted_count,
        "strict_fv_ready_count": promoted_count,
        "fair_value_available_count": promoted_count,
        "after_cost_edge_available_count": promoted_count,
        "positive_after_cost_edge_count": promoted_count,
        "strict_gate_promotion_ready_count": promoted_count,
        "required_next_action": "prepare_paper_funnel_review_fail_closed"
        if rows
        else "review_strict_fv_promotion_candidates_fail_closed",
        "rows": rows,
    }


def _build_promoted_strict_fv_gate(
    *,
    base_strict_fv_gate: Mapping[str, Any],
    strict_fv_gate_promotion_package: Mapping[str, Any],
) -> dict[str, Any]:
    promoted_count = _as_int(strict_fv_gate_promotion_package, "strict_gate_promotion_ready_count")
    promoted_gate = dict(base_strict_fv_gate)
    promoted_gate["advisory_only"] = True
    promoted_gate["not_for_runtime_policy"] = True
    promoted_gate["runtime_policy_eligible"] = False
    promoted_gate["runtime_policy_changed"] = False
    promoted_gate["paper_execution_authorized"] = False
    promoted_gate["live_execution_authorized"] = False
    if promoted_count <= 0:
        promoted_gate["ready"] = False
        return promoted_gate
    promoted_gate["accepted_segment_count"] = promoted_count
    promoted_gate["strict_fv_ready_count"] = promoted_count
    promoted_gate["fair_value_available_count"] = promoted_count
    promoted_gate["after_cost_edge_available_count"] = promoted_count
    promoted_gate["positive_after_cost_edge_count"] = promoted_count
    blocker_counts = dict(_as_dict(promoted_gate, "blocker_counts"))
    for key in [
        "strict_scorecard_accepted_segments_zero",
        "strict_fv_ready_zero",
        "no_accepted_forecast_scorecard_segments",
        "after_cost_edge_available_zero",
        "positive_after_cost_edge_zero",
    ]:
        blocker_counts.pop(key, None)
    promoted_gate["blocker_counts"] = {key: blocker_counts[key] for key in sorted(blocker_counts)}
    promoted_gate["ready"] = bool(
        _as_int(promoted_gate, "candidate_count") > 0
        and _as_int(promoted_gate, "fresh_quote_candidate_count") > 0
        and _as_int(promoted_gate, "fill_capacity_ready_count") > 0
        and not promoted_gate["blocker_counts"]
    )
    promoted_gate["next_action"] = (
        "prepare_paper_funnel_review_fail_closed" if promoted_gate["ready"] else "clear_reprobe_blockers"
    )
    return promoted_gate


def _build_paper_only_monetization_shortlist_review_package(
    positive_after_cost_edge_verification_report: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = positive_after_cost_edge_verification_report.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            if raw.get("after_cost_validation_status") != "positive_after_cost_edge_verified_fail_closed":
                continue
            if raw.get("positive_after_cost_edge_verified") is not True:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(raw.get("required_repairs", [])) if isinstance(raw.get("required_repairs", []), list) else []
            clean["required_artifacts"] = list(raw.get("required_artifacts", [])) if isinstance(raw.get("required_artifacts", []), list) else []
            offline_artifacts = raw.get("offline_artifacts", [])
            clean["offline_artifacts"] = list(offline_artifacts) if isinstance(offline_artifacts, list) else []
            clean["after_cost_validation_status"] = "paper_only_shortlist_review_ready_fail_closed"
            clean["required_downstream_validation"] = ["manual_paper_review", "separate_paper_authorization"]
            clean["after_cost_ev_revalidation_status"] = str(
                raw.get("after_cost_ev_revalidation_status", "revalidated_not_promoted_pending_positive_edge_check")
            )
            clean["positive_edge_verification_status"] = str(
                raw.get("positive_edge_verification_status", "positive_edge_verified_not_promoted_fail_closed")
            )
            clean["paper_shortlist_status"] = "review_ready_not_authorized_fail_closed"
            clean["after_cost_edge_verified"] = True
            clean["positive_after_cost_edge_verified"] = True
            rows.append(clean)
    why_not_live = [
        "explicit_user_approval_required_for_separate_tiny_live_canary_package",
        "live_canary_runbook_and_kill_switch_evidence_required",
        "paper_review_package_is_advisory_only_not_runtime_policy",
    ]
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "shortlist_candidate_count": len(rows),
        "paper_review_ready_count": len(rows),
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "manual_paper_review_before_any_authorization"
        if rows
        else "verify_positive_after_cost_edge_offline",
        "why_not_live": why_not_live,
        "rows": rows,
    }


def _build_manual_paper_review_authorization_boundary(
    paper_only_shortlist_review_package: Mapping[str, Any]
) -> dict[str, Any]:
    raw_rows = paper_only_shortlist_review_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    if isinstance(raw_rows, list):
        for raw in raw_rows[:5]:
            if not isinstance(raw, Mapping):
                continue
            if raw.get("after_cost_validation_status") != "paper_only_shortlist_review_ready_fail_closed":
                continue
            if raw.get("paper_execution_authorized") is not False or raw.get("live_execution_authorized") is not False:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = bool(raw.get("fair_value_available", False))
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_gate_blockers"] = list(raw.get("strict_gate_blockers", [])) if isinstance(raw.get("strict_gate_blockers", []), list) else []
            clean["required_repairs"] = list(raw.get("required_repairs", [])) if isinstance(raw.get("required_repairs", []), list) else []
            clean["required_artifacts"] = list(raw.get("required_artifacts", [])) if isinstance(raw.get("required_artifacts", []), list) else []
            offline_artifacts = raw.get("offline_artifacts", [])
            clean["offline_artifacts"] = list(offline_artifacts) if isinstance(offline_artifacts, list) else []
            clean["after_cost_validation_status"] = "manual_paper_review_authorization_boundary_fail_closed"
            clean["required_downstream_validation"] = ["explicit_user_paper_authorization", "paper_canary_runbook_review"]
            clean["after_cost_ev_revalidation_status"] = str(
                raw.get("after_cost_ev_revalidation_status", "revalidated_not_promoted_pending_positive_edge_check")
            )
            clean["positive_edge_verification_status"] = str(
                raw.get("positive_edge_verification_status", "positive_edge_verified_not_promoted_fail_closed")
            )
            clean["paper_shortlist_status"] = str(raw.get("paper_shortlist_status", "review_ready_not_authorized_fail_closed"))
            clean["manual_paper_review_status"] = "authorization_boundary_ready_not_authorized"
            clean["after_cost_edge_verified"] = True
            clean["positive_after_cost_edge_verified"] = True
            rows.append(clean)
    why_not_authorized = [
        "explicit_user_paper_authorization_command_missing",
        "runtime_policy_must_remain_unchanged",
        "live_execution_requires_separate_tiny_canary_package",
    ]
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "manual_authorization_required": True,
        "paper_authorization_boundary_ready": bool(rows),
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "authorization_candidate_count": len(rows),
        "manual_review_boundary_ready_count": len(rows),
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "await_explicit_user_paper_authorization_command"
        if rows
        else "build_paper_only_monetization_shortlist_fail_closed",
        "authorization_scope": "paper_only_manual_review_boundary_no_runtime_no_live",
        "why_not_authorized": why_not_authorized,
        "rows": rows,
    }


def _build_paper_only_canary_authorization_package(
    *,
    manual_paper_review_authorization_boundary: Mapping[str, Any],
    strict_fv_gate: Mapping[str, Any],
    paper_candidate_quality_repair_plan: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw_rows = manual_paper_review_authorization_boundary.get("rows", [])
    rows: list[dict[str, Any]] = []
    quarantined_rows: list[dict[str, Any]] = []
    strict_gate_ready = strict_fv_gate.get("ready") is True
    # Align the paper-only canary batch with the downstream Paper PnL / LCB gate.
    # A two-candidate package can be useful as advisory evidence, but it can never
    # satisfy the current five-row LCB/concentration review. Fail closed here so
    # operators expand the offline-positive candidate pool before rerunning paper.
    minimum_positive_expectation_candidate_count = 5
    repair_plan = paper_candidate_quality_repair_plan if isinstance(paper_candidate_quality_repair_plan, Mapping) else {}
    quarantined_negative_segments: set[str] = set()
    quarantined_negative_families: set[str] = set()
    if repair_plan.get("candidate_quality_repair_required") is True:
        raw_quarantine_keys = repair_plan.get("negative_segment_quarantine_keys", [])
        if isinstance(raw_quarantine_keys, list):
            quarantined_negative_segments.update(
                segment for segment in (_strict_text(item) for item in raw_quarantine_keys) if segment
            )
        raw_family_quarantine_keys = repair_plan.get("negative_family_quarantine_keys", [])
        if isinstance(raw_family_quarantine_keys, list):
            quarantined_negative_families.update(
                family for family in (_strict_text(item) for item in raw_family_quarantine_keys) if family
            )
        raw_repair_rows = repair_plan.get("segment_repair_rows", [])
        if isinstance(raw_repair_rows, list):
            for repair_row in raw_repair_rows:
                if not isinstance(repair_row, Mapping):
                    continue
                if str(repair_row.get("repair_bucket") or "") != "negative_paper_pnl_segment":
                    continue
                segment = _strict_text(repair_row.get("segment"))
                if segment:
                    quarantined_negative_segments.add(segment)
    if isinstance(raw_rows, list) and strict_gate_ready:
        for raw in raw_rows:
            if not isinstance(raw, Mapping):
                continue
            if raw.get("after_cost_validation_status") != "manual_paper_review_authorization_boundary_fail_closed":
                continue
            if raw.get("manual_paper_review_status") != "authorization_boundary_ready_not_authorized":
                continue
            if raw.get("after_cost_edge_verified") is not True or raw.get("positive_after_cost_edge_verified") is not True:
                continue
            if raw.get("fair_value_available") is not True:
                continue
            clean = _reprobe_row(raw)
            clean["advisory_only"] = True
            clean["paper_only"] = True
            clean["not_for_runtime_policy"] = True
            clean["runtime_policy_eligible"] = False
            clean["runtime_policy_changed"] = False
            clean["strict_fv_ready"] = False
            clean["fair_value_available"] = True
            clean["paper_execution_authorized"] = False
            clean["live_execution_authorized"] = False
            offline_artifacts = raw.get("offline_artifacts", [])
            clean["offline_artifacts"] = list(offline_artifacts) if isinstance(offline_artifacts, list) else []
            clean["after_cost_edge_verified"] = True
            clean["positive_after_cost_edge_verified"] = True
            clean["paper_canary_status"] = "ready_for_explicit_authorization_not_authorized"
            clean["positive_expectation_evidence_status"] = "supported_by_offline_after_cost_evidence_positive_expectation"
            clean["after_cost_validation_status"] = "paper_canary_authorization_package_ready_fail_closed"
            clean["required_downstream_validation"] = [
                "explicit_user_paper_authorization",
                "bounded_paper_canary_execution",
                "post_run_manual_review",
            ]
            segment = _strict_text(clean.get("segment"))
            family = _strict_text(clean.get("family")) or _repair_family_from_segment(clean)
            if segment and segment in quarantined_negative_segments:
                clean["paper_canary_status"] = "quarantined_negative_paper_pnl_segment"
                clean["after_cost_validation_status"] = "paper_canary_segment_quarantined_after_negative_paper_pnl"
                clean["required_repair"] = "disable_or_recalibrate_segment_before_more_paper"
                quarantined_rows.append(clean)
                continue
            if family and family in quarantined_negative_families:
                clean["paper_canary_status"] = "quarantined_negative_paper_pnl_family"
                clean["after_cost_validation_status"] = "paper_canary_family_quarantined_after_negative_paper_pnl"
                clean["required_repair"] = "disable_or_recalibrate_family_before_more_paper"
                quarantined_rows.append(clean)
                continue
            rows.append(clean)
    quarantine_created_pool_shortfall = bool(quarantined_rows and len(rows) < minimum_positive_expectation_candidate_count)
    blockers: list[str] = []
    if quarantine_created_pool_shortfall:
        blockers.extend(
            [
                "negative_paper_pnl_segments_quarantined",
                "candidate_count_below_minimum_after_negative_segment_quarantine",
            ]
        )
        if any(row.get("paper_canary_status") == "quarantined_negative_paper_pnl_family" for row in quarantined_rows):
            blockers.insert(1, "negative_paper_pnl_families_quarantined")
    package_ready = len(rows) >= minimum_positive_expectation_candidate_count and not blockers
    capped_candidate_count = len(rows)
    caps = {
        "max_candidate_count": capped_candidate_count,
        "max_orders_per_run": capped_candidate_count,
        "max_notional_per_order_usd": 1.0,
        "max_total_notional_usd": float(capped_candidate_count),
        "allow_retries": False,
        "allow_live_orders": False,
    }
    runbook = [
        "confirm_explicit_paper_only_authorization_command",
        "run_multi_candidate_paper_canary_with_caps",
        "record_decision_journal_and_fill_simulation_per_candidate",
        "stop_after_one_bounded_batch_pending_manual_review",
    ]
    stop_conditions = [
        "missing_explicit_paper_authorization",
        "strict_fv_gate_not_ready",
        "candidate_count_below_minimum_positive_expectation_candidates",
        "any_live_or_runtime_flag_true",
        "missing_decision_journal_writer",
        "paper_fill_or_slippage_outside_cap",
    ]
    audit_schema = {
        "required_fields": [
            "candidate_key",
            "segment",
            "decision_timestamp_utc",
            "paper_order_intent",
            "simulated_fill_price",
            "simulated_slippage_bps",
            "notional_usd",
            "stop_condition_triggered",
            "post_run_review_status",
        ],
        "redacted_fields": ["api_key", "private_key", "signature", "token"],
    }
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "manual_authorization_required": True,
        "paper_canary_authorization_package_ready": package_ready,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": len(rows),
        "paper_canary_plan_ready_count": len(rows) if package_ready else 0,
        "positive_expectation_candidate_count": len(rows),
        "minimum_positive_expectation_candidate_count": minimum_positive_expectation_candidate_count,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "await_explicit_user_paper_authorization_for_bounded_canary"
        if package_ready
        else (
            "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine"
            if quarantine_created_pool_shortfall
            else (
                "expand_positive_expectation_candidate_pool_offline"
                if rows
                else "repair_strict_fv_gate_or_manual_paper_boundary_first"
            )
        ),
        "positive_expectation_contract": {
            "guarantee_scope": "offline_evidence_positive_after_cost_expectation_not_profit_guarantee",
            "requires_after_cost_edge_verified": True,
            "requires_positive_after_cost_edge_verified": True,
            "requires_fair_value_available": True,
            "requires_strict_fv_gate_ready": True,
            "runtime_or_live_authorization_allowed": False,
        },
        "authorization_contract": {
            "requires_explicit_user_command": True,
            "accepted_command_scope": "paper_only_canary",
            "live_execution_allowed": False,
            "runtime_policy_change_allowed": False,
            "authorization_is_not_implied_by_package_ready": True,
        },
        "caps": caps,
        "runbook": runbook,
        "stop_conditions": stop_conditions,
        "audit_schema": audit_schema,
        "quarantined_candidate_count": len(quarantined_rows),
        "quarantined_negative_segment_candidate_count": sum(
            1 for row in quarantined_rows if row.get("paper_canary_status") == "quarantined_negative_paper_pnl_segment"
        ),
        "quarantined_negative_segments": sorted(
            {
                str(row.get("segment"))
                for row in quarantined_rows
                if row.get("paper_canary_status") == "quarantined_negative_paper_pnl_segment"
                and row.get("segment")
            }
        ),
        "quarantined_negative_family_candidate_count": sum(
            1 for row in quarantined_rows if row.get("paper_canary_status") == "quarantined_negative_paper_pnl_family"
        ),
        "quarantined_negative_families": sorted(
            {
                str(row.get("family") or _repair_family_from_segment(row))
                for row in quarantined_rows
                if row.get("paper_canary_status") == "quarantined_negative_paper_pnl_family"
                and (row.get("family") or _repair_family_from_segment(row))
            }
        ),
        "blockers": blockers,
        "quarantined_rows": quarantined_rows,
        "rows": rows,
    }


def _post_quarantine_repair_row(raw: Mapping[str, Any], *, source: str) -> dict[str, Any]:
    clean = _reprobe_row(raw)
    family = _repair_family_from_segment(clean)
    if family:
        clean["family"] = family
    clean["advisory_only"] = True
    clean["not_for_runtime_policy"] = True
    clean["runtime_policy_eligible"] = False
    clean["runtime_policy_changed"] = False
    clean["paper_execution_authorized"] = False
    clean["live_execution_authorized"] = False
    clean["repair_source"] = source
    return clean


def _build_post_quarantine_candidate_pool_repair_package(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    paper_candidate_quality_repair_plan: Mapping[str, Any],
    forecast_scorecard_repair: Mapping[str, Any],
    same_venue_reprobe_repair_queue: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    current_count = _as_int(paper_only_canary_authorization_package, "candidate_count")
    minimum_count = _as_int(
        paper_only_canary_authorization_package,
        "minimum_positive_expectation_candidate_count",
    )
    if minimum_count <= 0:
        minimum_count = 5
    candidate_shortfall = max(0, minimum_count - current_count)
    blocked_by_quarantine = (
        str(paper_only_canary_authorization_package.get("required_next_action") or "")
        == "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine"
    )

    negative_families = {
        family
        for family in (
            _strict_text(item)
            for item in paper_candidate_quality_repair_plan.get("negative_family_quarantine_keys", [])
            if isinstance(paper_candidate_quality_repair_plan.get("negative_family_quarantine_keys", []), list)
        )
        if family
    }
    package_families = paper_only_canary_authorization_package.get("quarantined_negative_families", [])
    if isinstance(package_families, list):
        negative_families.update(family for family in (_strict_text(item) for item in package_families) if family)

    negative_segments = {
        segment
        for segment in (
            _strict_text(item)
            for item in paper_candidate_quality_repair_plan.get("negative_segment_quarantine_keys", [])
            if isinstance(paper_candidate_quality_repair_plan.get("negative_segment_quarantine_keys", []), list)
        )
        if segment
    }

    priority_by_family = forecast_scorecard_repair.get("repair_priority_rows_by_family", {})
    if not isinstance(priority_by_family, Mapping):
        priority_by_family = {}

    non_quarantined_rows: list[dict[str, Any]] = []
    quarantined_rows: list[dict[str, Any]] = []
    for family_key, raw_rows in priority_by_family.items():
        family = _strict_text(family_key)
        if not family or not isinstance(raw_rows, list):
            continue
        for raw in raw_rows[:1]:
            if not isinstance(raw, Mapping):
                continue
            clean = _post_quarantine_repair_row(raw, source="forecast_scorecard_repair")
            row_family = _strict_text(clean.get("family")) or family
            clean["family"] = row_family
            segment = _strict_text(clean.get("segment"))
            if row_family in negative_families or (segment and segment in negative_segments):
                clean["post_quarantine_pool_repair_status"] = "blocked_negative_paper_pnl_quarantine"
                quarantined_rows.append(clean)
            else:
                clean["post_quarantine_pool_repair_status"] = "non_quarantined_candidate_family_repair_ready"
                non_quarantined_rows.append(clean)

    reprobe_rows: list[dict[str, Any]] = []
    raw_reprobe_rows = same_venue_reprobe_repair_queue.get("repair_rows", [])
    if isinstance(raw_reprobe_rows, list):
        for raw in raw_reprobe_rows:
            if not isinstance(raw, Mapping):
                continue
            clean = _post_quarantine_repair_row(raw, source="same_venue_reprobe_repair_queue")
            family = _strict_text(clean.get("family"))
            segment = _strict_text(clean.get("segment"))
            if (family and family in negative_families) or (segment and segment in negative_segments):
                continue
            clean["post_quarantine_pool_repair_status"] = "non_quarantined_reprobe_repair_candidate"
            reprobe_rows.append(clean)

    if candidate_shortfall <= 0 and not blocked_by_quarantine:
        required_next_action = "candidate_pool_lcb_floor_available_after_quarantine"
        strategy = "continue_paper_lcb_gate_without_negative_family_reuse"
    elif non_quarantined_rows:
        required_next_action = "repair_non_quarantined_candidate_families_before_more_paper_sampling"
        strategy = "expand_via_non_quarantined_families_not_losing_family_reuse"
    elif reprobe_rows:
        required_next_action = str(
            same_venue_reprobe_repair_queue.get("required_next_action")
            or "repair_same_venue_reprobe_before_candidate_pool_expansion"
        )
        strategy = "repair_same_venue_reprobe_to_create_new_non_quarantined_candidates"
    else:
        required_next_action = "run_new_family_discovery_or_recalibrate_negative_families_offline"
        strategy = "discover_new_families_before_reusing_negative_paper_pnl_families"

    bounded_limit = max(0, int(limit))
    return {
        "version": 1,
        "schema_version": "post_quarantine_candidate_pool_repair_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "negative_family_reuse_allowed": False,
        "quarantine_created_pool_shortfall": bool(blocked_by_quarantine and candidate_shortfall > 0),
        "current_candidate_count": current_count,
        "minimum_positive_expectation_candidate_count": minimum_count,
        "candidate_shortfall": candidate_shortfall,
        "quarantined_candidate_count": _as_int(
            paper_only_canary_authorization_package,
            "quarantined_candidate_count",
        ),
        "quarantined_negative_segment_candidate_count": _as_int(
            paper_only_canary_authorization_package,
            "quarantined_negative_segment_candidate_count",
        ),
        "quarantined_negative_family_candidate_count": _as_int(
            paper_only_canary_authorization_package,
            "quarantined_negative_family_candidate_count",
        ),
        "negative_family_quarantine_keys": sorted(negative_families),
        "negative_segment_quarantine_keys": sorted(negative_segments),
        "non_quarantined_repair_candidate_count": len(non_quarantined_rows),
        "quarantined_repair_candidate_count": len(quarantined_rows),
        "same_venue_reprobe_repair_candidate_count": len(reprobe_rows),
        "recommended_strategy": strategy,
        "required_next_action": required_next_action,
        "non_quarantined_repair_rows": non_quarantined_rows[:bounded_limit],
        "quarantined_repair_rows": quarantined_rows[:bounded_limit],
        "same_venue_reprobe_repair_rows": reprobe_rows[:bounded_limit],
    }


def _offline_recalibration_experiment_for_action(action: str) -> tuple[str, str, int]:
    if action == "recalibrate_probability_baseline_offline":
        return (
            "probability_baseline_recalibration",
            "blocked_pending_probability_baseline_recalibration",
            0,
        )
    if action == "recalibrate_probability_then_after_cost_baseline_offline":
        return (
            "probability_then_after_cost_recalibration",
            "blocked_pending_after_cost_economics_repair",
            1,
        )
    if action == "audit_after_cost_baseline_offline":
        return ("after_cost_baseline_audit", "blocked_pending_after_cost_economics_repair", 2)
    return ("inspect_segment_evidence", "blocked_pending_segment_evidence_inspection", 3)


def _build_non_quarantined_family_offline_recalibration_package(
    *,
    post_quarantine_candidate_pool_repair_package: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    forecast_rows_raw = post_quarantine_candidate_pool_repair_package.get("non_quarantined_repair_rows", [])
    reprobe_rows_raw = post_quarantine_candidate_pool_repair_package.get("same_venue_reprobe_repair_rows", [])
    reprobe_by_family: dict[str, list[dict[str, Any]]] = {}
    if isinstance(reprobe_rows_raw, list):
        for raw in reprobe_rows_raw:
            if not isinstance(raw, Mapping):
                continue
            clean = _post_quarantine_repair_row(raw, source="same_venue_reprobe_repair_queue")
            family = _strict_text(clean.get("family"))
            if family:
                reprobe_by_family.setdefault(family, []).append(clean)

    family_rows: list[dict[str, Any]] = []
    if isinstance(forecast_rows_raw, list):
        for raw in forecast_rows_raw:
            if not isinstance(raw, Mapping):
                continue
            clean = _post_quarantine_repair_row(raw, source="forecast_scorecard_repair")
            family = _strict_text(clean.get("family"))
            if not family:
                continue
            action = _strict_text(clean.get("repair_action"))
            experiment, status, priority = _offline_recalibration_experiment_for_action(action)
            reprobe_rows = reprobe_by_family.get(family, [])
            row = {
                "family": family,
                "segment": clean.get("segment"),
                "horizon": clean.get("horizon"),
                "rows": clean.get("rows"),
                "repair_action": action,
                "repair_focus": clean.get("repair_focus"),
                "primary_repair_gap": clean.get("primary_repair_gap"),
                "total_repair_gap_score": _snapshot_finite_float(clean.get("total_repair_gap_score")),
                "shadow_gap_reduction_score": _snapshot_finite_float(clean.get("shadow_gap_reduction_score")),
                "residual_repair_gap_score": _snapshot_finite_float(clean.get("residual_repair_gap_score")),
                "recommended_offline_experiment": experiment,
                "pool_inclusion_status": status,
                "shadow_calibration_candidate_label": clean.get("shadow_calibration_candidate_label"),
                "shadow_calibration_shadow_accepted": clean.get("shadow_calibration_shadow_accepted") is True,
                "shadow_remaining_gaps": dict(clean.get("shadow_remaining_gaps", {}))
                if isinstance(clean.get("shadow_remaining_gaps"), Mapping)
                else {},
                "same_venue_reprobe_candidate_count": len(reprobe_rows),
                "same_venue_reprobe_repair_buckets": sorted(
                    {
                        str(bucket)
                        for reprobe in reprobe_rows
                        for bucket in (
                            reprobe.get("repair_buckets", []) if isinstance(reprobe.get("repair_buckets"), list) else []
                        )
                        if isinstance(bucket, str) and bucket
                    }
                ),
                "paper_candidate_pool_additions_ready_count": 0,
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "ready_for_live_submit": False,
                "ready_to_load_funds": False,
                "trading_ready": False,
                "_priority": priority,
            }
            after_label = _strict_text(clean.get("after_cost_shadow_candidate_label"))
            if after_label:
                row["after_cost_shadow_candidate_label"] = after_label
            remaining_net_bps = _snapshot_finite_float(clean.get("after_cost_shadow_remaining_net_gap_bps"))
            if remaining_net_bps is not None:
                row["after_cost_shadow_remaining_net_gap_bps"] = round(remaining_net_bps, 6)
            reduction_bps = _snapshot_finite_float(clean.get("after_cost_shadow_net_gap_reduction_bps"))
            if reduction_bps is not None:
                row["after_cost_shadow_net_gap_reduction_bps"] = round(reduction_bps, 6)
            family_rows.append(row)

    family_rows.sort(
        key=lambda row: (
            -int(row.get("same_venue_reprobe_candidate_count", 0) or 0),
            _snapshot_finite_float(row.get("residual_repair_gap_score"))
            if _snapshot_finite_float(row.get("residual_repair_gap_score")) is not None
            else math.inf,
            int(row.get("_priority", 99)),
            -_as_int(row, "rows"),
            str(row.get("family") or ""),
            str(row.get("segment") or ""),
        )
    )
    for row in family_rows:
        row.pop("_priority", None)

    bounded_limit = max(0, int(limit))
    visible_rows = family_rows[:bounded_limit]
    candidate_shortfall = _as_int(post_quarantine_candidate_pool_repair_package, "candidate_shortfall")
    ready_additions = sum(_as_int(row, "paper_candidate_pool_additions_ready_count") for row in family_rows)
    if family_rows:
        required_next_action = "run_non_quarantined_family_offline_recalibration_experiments"
        status = "blocked_pending_non_quarantined_offline_recalibration"
    else:
        required_next_action = "discover_new_non_quarantined_candidate_families_offline"
        status = "blocked_no_non_quarantined_recalibration_targets"
    return {
        "version": 1,
        "schema_version": "non_quarantined_family_offline_recalibration_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema_version": post_quarantine_candidate_pool_repair_package.get("schema_version"),
        "quarantine_created_pool_shortfall": post_quarantine_candidate_pool_repair_package.get(
            "quarantine_created_pool_shortfall"
        )
        is True,
        "current_candidate_count": _as_int(post_quarantine_candidate_pool_repair_package, "current_candidate_count"),
        "minimum_positive_expectation_candidate_count": _as_int(
            post_quarantine_candidate_pool_repair_package,
            "minimum_positive_expectation_candidate_count",
        ),
        "candidate_shortfall_before_package": candidate_shortfall,
        "paper_candidate_pool_additions_ready_count": ready_additions,
        "candidate_shortfall_after_package": max(0, candidate_shortfall - ready_additions),
        "family_candidate_count": len(family_rows),
        "preferred_family_order": [str(row.get("family")) for row in visible_rows],
        "family_rows": visible_rows,
    }


def _positive_recalibration_gaps(row: Mapping[str, Any]) -> dict[str, float]:
    gaps: dict[str, float] = {}
    raw_gaps = row.get("shadow_remaining_gaps", {})
    if isinstance(raw_gaps, Mapping):
        for key in ("brier_improvement_gap", "log_loss_improvement_gap", "net_pnl_delta_gap_bps"):
            value = _snapshot_finite_float(raw_gaps.get(key))
            if value is not None and value > 0.0:
                gaps[key] = round(value, 6)
    after_cost_gap = _snapshot_finite_float(row.get("after_cost_shadow_remaining_net_gap_bps"))
    if after_cost_gap is not None and after_cost_gap > 0.0:
        gaps["after_cost_shadow_remaining_net_gap_bps"] = round(after_cost_gap, 6)
    return gaps


def _offline_recalibration_result_status(gaps: Mapping[str, float]) -> str:
    probability_blocked = any(
        key in gaps for key in ("brier_improvement_gap", "log_loss_improvement_gap")
    )
    after_cost_blocked = any(
        key in gaps for key in ("net_pnl_delta_gap_bps", "after_cost_shadow_remaining_net_gap_bps")
    )
    if probability_blocked and after_cost_blocked:
        return "failed_closed_residual_probability_and_after_cost_gaps"
    if probability_blocked:
        return "failed_closed_residual_probability_gap"
    if after_cost_blocked:
        return "failed_closed_residual_after_cost_gap"
    return "passed_offline_recalibration_pending_strict_gate_verification"


def _build_non_quarantined_family_offline_recalibration_experiment_results_package(
    *,
    non_quarantined_family_offline_recalibration_package: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    raw_rows = non_quarantined_family_offline_recalibration_package.get("family_rows", [])
    rows: list[dict[str, Any]] = []
    residual_gap_counts: dict[str, int] = {}
    if isinstance(raw_rows, list):
        for raw in raw_rows:
            if not isinstance(raw, Mapping):
                continue
            family = _strict_text(raw.get("family"))
            if not family:
                continue
            gaps = _positive_recalibration_gaps(raw)
            for key in gaps:
                residual_gap_counts[key] = residual_gap_counts.get(key, 0) + 1
            status = _offline_recalibration_result_status(gaps)
            passed = status == "passed_offline_recalibration_pending_strict_gate_verification"
            rows.append(
                {
                    "family": family,
                    "segment": raw.get("segment"),
                    "horizon": raw.get("horizon"),
                    "recommended_offline_experiment": raw.get("recommended_offline_experiment"),
                    "experiment_result_basis": "current_shadow_recalibration_diagnostics",
                    "experiment_run_status": status,
                    "offline_recalibration_passed": passed,
                    "residual_gaps": gaps,
                    "same_venue_reprobe_candidate_count": _as_int(raw, "same_venue_reprobe_candidate_count"),
                    "paper_candidate_pool_additions_ready_count": 0,
                    "required_downstream_validation": [
                        "strict_fv_scorecard_acceptance",
                        "positive_after_cost_edge_verification",
                        "paper_only_shortlist_review",
                    ],
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "runtime_policy_eligible": False,
                    "runtime_policy_changed": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "ready_for_live_submit": False,
                    "ready_to_load_funds": False,
                    "trading_ready": False,
                }
            )

    bounded_limit = max(0, int(limit))
    visible_rows = rows[:bounded_limit]
    attempted_count = len(rows)
    passed_count = sum(1 for row in rows if row.get("offline_recalibration_passed") is True)
    ready_additions = sum(_as_int(row, "paper_candidate_pool_additions_ready_count") for row in rows)
    candidate_shortfall = _as_int(
        non_quarantined_family_offline_recalibration_package,
        "candidate_shortfall_after_package",
    )
    if attempted_count <= 0:
        status = "blocked_no_non_quarantined_recalibration_experiments_to_run"
        required_next_action = "discover_new_non_quarantined_candidate_families_offline"
    elif passed_count > 0:
        status = "blocked_pending_strict_gate_verification_after_offline_recalibration"
        required_next_action = "verify_non_quarantined_recalibration_against_strict_fv_after_cost_gates"
    else:
        status = "blocked_offline_recalibration_residual_gaps"
        required_next_action = "repair_non_quarantined_recalibration_residual_gaps_offline"
    return {
        "version": 1,
        "schema_version": "non_quarantined_family_offline_recalibration_experiment_results_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema_version": non_quarantined_family_offline_recalibration_package.get("schema_version"),
        "experiment_attempted_count": attempted_count,
        "experiment_passed_count": passed_count,
        "experiment_failed_closed_count": attempted_count - passed_count,
        "residual_gap_counts": dict(sorted(residual_gap_counts.items())),
        "preferred_family_order": _string_list(
            non_quarantined_family_offline_recalibration_package.get("preferred_family_order", [])
        ),
        "paper_candidate_pool_additions_ready_count": ready_additions,
        "candidate_shortfall_before_experiments": candidate_shortfall,
        "candidate_shortfall_after_experiments": max(0, candidate_shortfall - ready_additions),
        "rows": visible_rows,
    }


def _residual_gap_repair_for_gap(gap_key: str) -> str:
    if gap_key == "brier_improvement_gap":
        return "brier_probability_baseline_repair"
    if gap_key == "log_loss_improvement_gap":
        return "log_loss_probability_tail_repair"
    if gap_key in {"net_pnl_delta_gap_bps", "after_cost_shadow_remaining_net_gap_bps"}:
        return "after_cost_net_pnl_repair"
    return "inspect_residual_gap_offline"


def _primary_residual_gap(gaps: Mapping[str, float]) -> str | None:
    weighted: dict[str, float] = {}
    for key, value in gaps.items():
        finite = _snapshot_finite_float(value)
        if finite is None or finite <= 0.0:
            continue
        weighted[key] = finite / 10_000.0 if key.endswith("_bps") else finite
    if not weighted:
        return None
    return max(weighted.items(), key=lambda item: (item[1], item[0]))[0]


def _row_residual_repair_action(repair_actions: list[str]) -> str:
    probability = any(action in {"brier_probability_baseline_repair", "log_loss_probability_tail_repair"} for action in repair_actions)
    after_cost = "after_cost_net_pnl_repair" in repair_actions
    if probability and after_cost:
        return "repair_probability_and_after_cost_residual_gaps_offline"
    if probability:
        return "repair_probability_residual_gaps_offline"
    if after_cost:
        return "repair_after_cost_residual_gaps_offline"
    return "inspect_residual_gap_offline"


def _build_non_quarantined_recalibration_residual_gap_repair_package(
    *,
    non_quarantined_family_offline_recalibration_experiment_results_package: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    raw_rows = non_quarantined_family_offline_recalibration_experiment_results_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    gap_repair_counts: dict[str, int] = {}
    action_order = {
        "brier_probability_baseline_repair": 0,
        "log_loss_probability_tail_repair": 1,
        "after_cost_net_pnl_repair": 2,
        "inspect_residual_gap_offline": 3,
    }
    if isinstance(raw_rows, list):
        for raw in raw_rows:
            if not isinstance(raw, Mapping):
                continue
            family = _strict_text(raw.get("family"))
            if not family:
                continue
            raw_gaps = raw.get("residual_gaps", {})
            gaps: dict[str, float] = {}
            if isinstance(raw_gaps, Mapping):
                for key, raw_value in raw_gaps.items():
                    value = _snapshot_finite_float(raw_value)
                    if isinstance(key, str) and key and value is not None and value > 0.0:
                        gaps[key] = round(value, 6)
            if not gaps:
                continue
            repairs = sorted(
                {_residual_gap_repair_for_gap(key) for key in gaps},
                key=lambda action: (action_order.get(action, 99), action),
            )
            for action in repairs:
                gap_repair_counts[action] = gap_repair_counts.get(action, 0) + 1
            primary_gap = _primary_residual_gap(gaps)
            rows.append(
                {
                    "family": family,
                    "segment": raw.get("segment"),
                    "horizon": raw.get("horizon"),
                    "residual_gaps": gaps,
                    "primary_residual_gap": primary_gap,
                    "required_residual_gap_repairs": repairs,
                    "row_repair_action": _row_residual_repair_action(repairs),
                    "same_venue_reprobe_candidate_count": _as_int(raw, "same_venue_reprobe_candidate_count"),
                    "repair_status": "blocked_pending_offline_residual_gap_repair",
                    "paper_candidate_pool_additions_ready_count": 0,
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "runtime_policy_eligible": False,
                    "runtime_policy_changed": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "ready_for_live_submit": False,
                    "ready_to_load_funds": False,
                    "trading_ready": False,
                }
            )

    rows.sort(
        key=lambda row: (
            -_as_int(row, "same_venue_reprobe_candidate_count"),
            str(row.get("family") or ""),
            str(row.get("segment") or ""),
        )
    )
    bounded_limit = max(0, int(limit))
    visible_rows = rows[:bounded_limit]
    repair_candidate_count = len(rows)
    candidate_shortfall = _as_int(
        non_quarantined_family_offline_recalibration_experiment_results_package,
        "candidate_shortfall_after_experiments",
    )
    if repair_candidate_count > 0:
        status = "blocked_pending_non_quarantined_residual_gap_repair"
        required_next_action = "run_non_quarantined_residual_gap_repair_experiments_offline"
    else:
        status = "blocked_no_non_quarantined_residual_gap_repairs"
        required_next_action = "discover_new_non_quarantined_candidate_families_offline"
    return {
        "version": 1,
        "schema_version": "non_quarantined_recalibration_residual_gap_repair_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema_version": non_quarantined_family_offline_recalibration_experiment_results_package.get(
            "schema_version"
        ),
        "repair_candidate_count": repair_candidate_count,
        "gap_repair_counts": {
            action: gap_repair_counts[action]
            for action in sorted(gap_repair_counts, key=lambda action: (action_order.get(action, 99), action))
        },
        "preferred_family_order": [str(row.get("family")) for row in visible_rows],
        "paper_candidate_pool_additions_ready_count": 0,
        "candidate_shortfall_before_repair_package": candidate_shortfall,
        "candidate_shortfall_after_repair_package": candidate_shortfall,
        "rows": visible_rows,
    }


def _proof_disproof_candidate_addition_row(raw: Mapping[str, Any]) -> dict[str, Any]:
    row = dict(raw)
    blockers: list[str] = []
    if row.get("strict_fv_revalidated") is not True:
        blockers.append("strict_fv_revalidated_missing")
    if row.get("after_cost_edge_revalidated") is not True:
        blockers.append("after_cost_edge_revalidated_missing")
    if row.get("positive_after_cost_edge") is not True:
        blockers.append("positive_after_cost_edge_missing")
    if row.get("executable_payload_ready") is not True:
        blockers.append("executable_payload_ready_missing")
    if row.get("quote_freshness_ready") is not True:
        blockers.append("quote_freshness_ready_missing")
    if row.get("fee_provenance_ready") is not True:
        blockers.append("fee_provenance_ready_missing")
    if row.get("capacity_ready") is not True:
        blockers.append("capacity_ready_missing")

    if not _strict_text(row.get("candidate_key")):
        blockers.append("candidate_key_missing")
    if not _strict_text(row.get("token_id")):
        blockers.append("token_id_missing")
    side = _strict_text(row.get("side")).lower()
    if side not in {"yes", "no", "buy", "sell"}:
        blockers.append("side_invalid")
    limit_price = _snapshot_finite_float(row.get("limit_price"))
    if limit_price is None or limit_price <= 0.0 or limit_price >= 1.0:
        blockers.append("limit_price_invalid")
    notional = _snapshot_finite_float(row.get("notional_usd"))
    if notional is None or notional <= 0.0:
        blockers.append("notional_usd_invalid")

    row["blockers"] = sorted(set(blockers))
    row["candidate_pool_addition_ready"] = not row["blockers"]
    row["advisory_only"] = True
    row["not_for_runtime_policy"] = True
    row["runtime_policy_eligible"] = False
    row["runtime_policy_changed"] = False
    row["paper_execution_authorized"] = False
    row["live_execution_authorized"] = False
    row["ready_for_live_submit"] = False
    row["ready_to_load_funds"] = False
    row["trading_ready"] = False
    return row


def _build_non_quarantined_residual_gap_repair_proof_disproof_package(
    *,
    non_quarantined_recalibration_residual_gap_repair_package: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    raw_rows = non_quarantined_recalibration_residual_gap_repair_package.get("rows", [])
    rows: list[dict[str, Any]] = []
    evaluated_count = 0
    ready_additions = 0
    if isinstance(raw_rows, list):
        for raw in raw_rows:
            if not isinstance(raw, Mapping):
                continue
            family = _strict_text(raw.get("family"))
            if not family:
                continue
            addition_rows_raw = raw.get("candidate_pool_addition_rows", raw.get("candidate_addition_rows", []))
            addition_rows: list[dict[str, Any]] = []
            if isinstance(addition_rows_raw, list):
                for addition_raw in addition_rows_raw:
                    if not isinstance(addition_raw, Mapping):
                        continue
                    clean_addition = _proof_disproof_candidate_addition_row(addition_raw)
                    evaluated_count += 1
                    if clean_addition.get("candidate_pool_addition_ready") is True:
                        ready_additions += 1
                    addition_rows.append(clean_addition)
            lane_ready_count = sum(1 for row in addition_rows if row.get("candidate_pool_addition_ready") is True)
            rows.append(
                {
                    "family": family,
                    "segment": raw.get("segment"),
                    "horizon": raw.get("horizon"),
                    "required_residual_gap_repairs": _string_list(raw.get("required_residual_gap_repairs", [])),
                    "primary_residual_gap": raw.get("primary_residual_gap"),
                    "proof_disproof_status": "candidate_additions_ready_for_paper_review_boundary"
                    if lane_ready_count > 0
                    else "failed_closed_no_strict_candidate_additions",
                    "candidate_pool_additions_ready_count": lane_ready_count,
                    "candidate_addition_evaluated_count": len(addition_rows),
                    "candidate_addition_rows": addition_rows[: max(0, int(limit))],
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "runtime_policy_eligible": False,
                    "runtime_policy_changed": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "ready_for_live_submit": False,
                    "ready_to_load_funds": False,
                    "trading_ready": False,
                }
            )

    bounded_limit = max(0, int(limit))
    candidate_shortfall = _as_int(
        non_quarantined_recalibration_residual_gap_repair_package,
        "candidate_shortfall_after_repair_package",
    )
    minimum_count = _as_int(
        non_quarantined_recalibration_residual_gap_repair_package,
        "minimum_positive_expectation_candidate_count",
    )
    candidate_shortfall = max(5, minimum_count, candidate_shortfall)
    shortfall_after = max(0, candidate_shortfall - ready_additions)
    if not rows:
        status = "blocked_no_residual_gap_repair_targets"
        required_next_action = "discover_new_non_quarantined_candidate_families_offline"
    elif shortfall_after <= 0:
        status = "passed_pending_paper_only_review_boundary"
        required_next_action = "route_repaired_non_quarantined_candidates_to_paper_only_review"
    else:
        status = "failed_proof_disproof_candidate_pool_shortfall"
        required_next_action = "kill_current_direction_or_run_alternate_family_discovery"
    return {
        "version": 1,
        "schema_version": "non_quarantined_residual_gap_repair_proof_disproof_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "experiment_status": status,
        "required_next_action": required_next_action,
        "source_schema_version": non_quarantined_recalibration_residual_gap_repair_package.get("schema_version"),
        "repair_lane_count": len(rows),
        "candidate_addition_evaluated_count": evaluated_count,
        "paper_candidate_pool_additions_ready_count": ready_additions,
        "candidate_shortfall_before_proof_disproof": candidate_shortfall,
        "candidate_shortfall_after_proof_disproof": shortfall_after,
        "preferred_family_order": [str(row.get("family")) for row in rows[:bounded_limit]],
        "rows": rows[:bounded_limit],
    }



def _build_kill_or_alternate_family_discovery_decision_package(
    *,
    non_quarantined_residual_gap_repair_proof_disproof_package: Mapping[str, Any],
    paper_candidate_quality_repair_plan: Mapping[str, Any],
    broad_same_venue_reprobe: Mapping[str, Any],
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
) -> dict[str, Any]:
    proof_status = str(non_quarantined_residual_gap_repair_proof_disproof_package.get("experiment_status") or "")
    ready_count = _as_int(
        non_quarantined_residual_gap_repair_proof_disproof_package,
        "paper_candidate_pool_additions_ready_count",
    )
    shortfall = _as_int(
        non_quarantined_residual_gap_repair_proof_disproof_package,
        "candidate_shortfall_after_proof_disproof",
    )
    if shortfall <= 0:
        shortfall = max(0, 5 - ready_count)

    negative_families = sorted(_string_list(paper_candidate_quality_repair_plan.get("negative_family_quarantine_keys", [])))
    negative_segments = sorted(_string_list(paper_candidate_quality_repair_plan.get("negative_segment_quarantine_keys", [])))
    same_venue_candidates = _as_int(broad_same_venue_reprobe, "candidate_count")
    same_venue_fresh = _as_int(broad_same_venue_reprobe, "fresh_quote_candidate_count")
    same_venue_fv = _as_int(broad_same_venue_reprobe, "fair_value_available_count")
    same_venue_positive = _as_int(broad_same_venue_reprobe, "positive_after_cost_edge_count")
    exact_pair_count = _as_int(cross_venue_outcome_arbitrage, "exact_pair_count")
    cross_venue_positive = _as_int(cross_venue_ev, "positive_after_cost_count")

    kill_criteria: list[str] = []
    if proof_status == "failed_proof_disproof_candidate_pool_shortfall":
        kill_criteria.append("residual_gap_proof_disproof_failed_candidate_pool_shortfall")
    if ready_count <= 0:
        kill_criteria.append("zero_repaired_candidate_pool_additions_ready")
    if same_venue_fv <= 0:
        kill_criteria.append("same_venue_fair_value_unavailable")
    if same_venue_positive <= 0:
        kill_criteria.append("same_venue_positive_after_cost_edge_missing")
    if exact_pair_count <= 0 and cross_venue_positive <= 0:
        kill_criteria.append("cross_venue_exact_after_cost_edge_missing")

    proof_failed = proof_status.startswith("failed_") or bool(kill_criteria)
    if proof_status == "passed_pending_paper_only_review_boundary" and ready_count >= 5:
        decision = "defer_to_paper_only_review_boundary"
        required_next_action = "route_repaired_non_quarantined_candidates_to_paper_only_review"
        current_direction_kill = False
        residual_allowed = False
    elif proof_failed:
        decision = "run_bounded_alternate_family_discovery_experiment"
        required_next_action = "run_bounded_alternate_family_discovery_experiment"
        current_direction_kill = True
        residual_allowed = False
    else:
        decision = "await_residual_gap_proof_disproof_result"
        required_next_action = "run_non_quarantined_residual_gap_repair_experiments_offline"
        current_direction_kill = False
        residual_allowed = True

    return {
        "version": 1,
        "schema_version": "kill_or_alternate_family_discovery_decision_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "decision": decision,
        "required_next_action": required_next_action,
        "current_direction_kill_recommended": current_direction_kill,
        "residual_repair_continuation_allowed": residual_allowed,
        "minimum_new_family_candidate_count": 5,
        "paper_candidate_pool_additions_ready_count": ready_count,
        "candidate_shortfall": max(0, shortfall),
        "proof_disproof_status": proof_status,
        "repair_lane_count": _as_int(non_quarantined_residual_gap_repair_proof_disproof_package, "repair_lane_count"),
        "blocked_reuse_family_keys": negative_families,
        "blocked_reuse_segment_keys": negative_segments,
        "kill_criteria_triggered": list(dict.fromkeys(kill_criteria)),
        "alternate_family_success_requirements": [
            "new_non_quarantined_family_or_segment_identity",
            "strict_fv_revalidation",
            "positive_after_cost_edge_verification",
            "executable_payload_ready",
            "quote_freshness_ready",
            "fee_provenance_ready",
            "capacity_ready",
            "paper_only_review_boundary_required",
        ],
        "current_evidence": {
            "same_venue_candidate_count": same_venue_candidates,
            "same_venue_fresh_quote_candidate_count": same_venue_fresh,
            "same_venue_fair_value_available_count": same_venue_fv,
            "same_venue_positive_after_cost_edge_count": same_venue_positive,
            "cross_venue_exact_pair_count": exact_pair_count,
            "cross_venue_positive_after_cost_count": cross_venue_positive,
        },
    }


def _alternate_family_source_rows(prediction_market_alpha_map: Mapping[str, Any]) -> list[Any]:
    for key in ("candidate_rows", "rows", "candidates"):
        value = prediction_market_alpha_map.get(key)
        if isinstance(value, list):
            return value
    shortlist = prediction_market_alpha_map.get("paper_review_shortlist")
    if isinstance(shortlist, Mapping):
        value = shortlist.get("candidates")
        if isinstance(value, list):
            return value
    return []


def _alternate_family_discovery_row(
    raw: Mapping[str, Any],
    *,
    blocked_family_keys: set[str],
    blocked_segment_keys: set[str],
) -> dict[str, Any]:
    row = _proof_disproof_candidate_addition_row(raw)
    blockers = list(_string_list(row.get("blockers", [])))
    family = _strict_text(row.get("family"))
    segment = _strict_text(row.get("segment"))
    if not family:
        blockers.append("family_missing")
    if family and family in blocked_family_keys:
        blockers.append("blocked_reuse_family")
    if segment and segment in blocked_segment_keys:
        blockers.append("blocked_reuse_segment")
    if not segment:
        blockers.append("segment_missing")
    row["blockers"] = sorted(set(blockers))
    row["candidate_pool_addition_ready"] = not row["blockers"]
    row["alternate_family_candidate_ready"] = row["candidate_pool_addition_ready"]
    row["advisory_only"] = True
    row["not_for_runtime_policy"] = True
    row["runtime_policy_eligible"] = False
    row["runtime_policy_changed"] = False
    row["paper_execution_authorized"] = False
    row["live_execution_authorized"] = False
    row["ready_for_live_submit"] = False
    row["ready_to_load_funds"] = False
    row["trading_ready"] = False
    return row


def _build_bounded_alternate_family_discovery_experiment_package(
    *,
    kill_or_alternate_family_discovery_decision_package: Mapping[str, Any],
    prediction_market_alpha_map: Mapping[str, Any],
    broad_same_venue_reprobe: Mapping[str, Any],
    limit: int = 5,
) -> dict[str, Any]:
    blocked_family_keys = set(_string_list(kill_or_alternate_family_discovery_decision_package.get("blocked_reuse_family_keys", [])))
    blocked_segment_keys = set(_string_list(kill_or_alternate_family_discovery_decision_package.get("blocked_reuse_segment_keys", [])))
    minimum_count = _as_int(kill_or_alternate_family_discovery_decision_package, "minimum_new_family_candidate_count")
    if minimum_count <= 0:
        minimum_count = 5
    artifact_present = prediction_market_alpha_map.get("artifact_present") is True
    rows: list[dict[str, Any]] = []
    candidate_rows = _alternate_family_source_rows(prediction_market_alpha_map) if artifact_present else []
    for raw in candidate_rows:
        if not isinstance(raw, Mapping):
            continue
        rows.append(
            _alternate_family_discovery_row(
                raw,
                blocked_family_keys=blocked_family_keys,
                blocked_segment_keys=blocked_segment_keys,
            )
        )
    ready_count = sum(1 for row in rows if row.get("candidate_pool_addition_ready") is True)
    blockers: list[str] = []
    not_selected = (
        kill_or_alternate_family_discovery_decision_package.get("decision")
        != "run_bounded_alternate_family_discovery_experiment"
    )
    if not_selected:
        blockers.append("alternate_family_discovery_not_selected")
    if not artifact_present:
        blockers.append("alternate_family_artifact_missing")
    if artifact_present and not rows:
        blockers.append("alternate_family_candidate_rows_missing")
    missing_reprobe_context = _as_int(broad_same_venue_reprobe, "candidate_count") <= 0
    if missing_reprobe_context:
        blockers.append("same_venue_reprobe_candidate_context_missing")
    if not_selected or not artifact_present or missing_reprobe_context:
        ready_count = 0
    shortfall = max(0, minimum_count - ready_count)
    if shortfall > 0:
        blockers.append("alternate_family_candidate_pool_shortfall")

    if not artifact_present:
        status = "blocked_no_alternate_family_artifact"
        required_next_action = "generate_bounded_prediction_market_alpha_map_candidate_families_offline"
    elif not_selected:
        status = "blocked_alternate_family_discovery_not_selected"
        required_next_action = "run_bounded_alternate_family_discovery_experiment"
    elif missing_reprobe_context:
        status = "blocked_same_venue_reprobe_candidate_context_missing"
        required_next_action = "restore_same_venue_reprobe_context_before_alternate_family_review"
    elif ready_count >= minimum_count:
        status = "passed_pending_paper_only_review_boundary"
        required_next_action = "route_alternate_family_candidates_to_paper_only_review_boundary"
    else:
        status = "blocked_alternate_family_candidate_pool_shortfall"
        required_next_action = "repair_or_expand_alternate_family_candidates_before_paper_review"

    bounded_limit = max(0, int(limit))
    return {
        "version": 1,
        "schema_version": "bounded_alternate_family_discovery_experiment_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema_version": prediction_market_alpha_map.get("schema_version"),
        "artifact_present": artifact_present,
        "minimum_new_family_candidate_count": minimum_count,
        "alternate_family_candidate_count": len(rows),
        "paper_candidate_pool_additions_ready_count": ready_count,
        "candidate_shortfall_after_alternate_discovery": shortfall,
        "blocked_reuse_family_keys": sorted(blocked_family_keys),
        "blocked_reuse_segment_keys": sorted(blocked_segment_keys),
        "blockers": list(dict.fromkeys(blockers)),
        "current_residual_direction_decision": kill_or_alternate_family_discovery_decision_package.get("decision"),
        "rows": rows[:bounded_limit],
    }


def _cross_venue_ev_usable_alpha_source_rows(cross_venue_ev: Mapping[str, Any]) -> int:
    rows = cross_venue_ev.get("rows", [])
    if not isinstance(rows, list):
        return 0
    usable = 0
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        equivalence_class = _strict_text(row.get("equivalence_class"))
        arbitrage_type = _strict_text(row.get("arbitrage_type"))
        buy_price = _snapshot_finite_float(row.get("buy_price"))
        sell_price = _snapshot_finite_float(row.get("sell_price"))
        if equivalence_class and arbitrage_type and buy_price is not None and sell_price is not None:
            if 0.0 < buy_price < 1.0 and 0.0 < sell_price < 1.0:
                usable += 1
    return usable


def _alpha_map_edge_proof_frontier_candidates(edge_proof_state: Mapping[str, Any], *, limit: int = 3) -> list[dict[str, Any]]:
    raw_rows = edge_proof_state.get("proof_frontier_candidates", [])
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        return []
    rows: list[dict[str, Any]] = []
    capped_limit = max(0, min(int(limit), 3))
    for raw in raw_rows:
        if len(rows) >= capped_limit:
            break
        if not isinstance(raw, Mapping):
            continue
        blockers = [str(item) for item in raw.get("blockers", []) if isinstance(item, str) and item.strip()]
        proof_terms = [str(item) for item in raw.get("required_proof_terms", []) if isinstance(item, str) and item.strip()]
        rows.append(
            {
                "candidate_key": _strict_text(raw.get("candidate_key")),
                "family": _strict_text(raw.get("family")),
                "venue": _strict_text(raw.get("venue")),
                "market_id": _strict_text(raw.get("market_id")),
                "outcome_id": _strict_text(raw.get("outcome_id")),
                "alpha_score": _snapshot_finite_float(raw.get("alpha_score")),
                "expected_edge_after_costs_bps": _snapshot_finite_float(raw.get("expected_edge_after_costs_bps")),
                "blockers": blockers,
                "required_proof_terms": proof_terms,
                "primary_next_proof_term": _strict_text(raw.get("primary_next_proof_term")),
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    return rows


def _same_venue_reprobe_sample_rows(broad_same_venue_reprobe: Mapping[str, Any], *, limit: int = 3) -> list[dict[str, Any]]:
    raw_rows = broad_same_venue_reprobe.get("rows", [])
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        return []
    rows: list[dict[str, Any]] = []
    capped_limit = max(0, min(int(limit), 3))
    for raw in raw_rows:
        if len(rows) >= capped_limit:
            break
        if not isinstance(raw, Mapping):
            continue
        rows.append(
            {
                "candidate_key": _strict_text(raw.get("candidate_key")),
                "family": _strict_text(raw.get("family")),
                "market_id": _strict_text(raw.get("market_id")),
                "token_id": _strict_text(raw.get("token_id")),
                "trade_side": _strict_text(raw.get("trade_side")),
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
        )
    return rows


def _bounded_next_candidate_family_lanes(
    *,
    broad_same_venue_reprobe: Mapping[str, Any],
    graph_provenance_exhausted: bool,
    graph_resolution_repair: Mapping[str, Any],
    same_venue_reprobe_strict_fv_notional_spread_repair_package: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    active_lanes: list[dict[str, Any]] = []
    exhausted_lanes: list[dict[str, Any]] = []
    same_venue_repair = (
        same_venue_reprobe_strict_fv_notional_spread_repair_package
        if isinstance(same_venue_reprobe_strict_fv_notional_spread_repair_package, Mapping)
        else {}
    )
    same_venue_spread_falsified = (
        same_venue_repair.get("status") == "failed_fresh_same_venue_reprobe_zero_spread_survivors"
        and same_venue_repair.get("spread_viability_decision") == "kill_same_venue_family_or_expand_next_alpha_family"
    )
    same_venue_strict_fv_falsified = (
        same_venue_repair.get("status") == "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families"
        and same_venue_repair.get("strict_fv_linkage_decision") == "kill_unlinked_family_or_expand_next_alpha_family"
    )
    same_venue_candidate_count = _as_int(broad_same_venue_reprobe, "candidate_count")
    if same_venue_candidate_count > 0:
        fair_value_available_count = _as_int(broad_same_venue_reprobe, "fair_value_available_count")
        positive_after_cost_edge_count = _as_int(broad_same_venue_reprobe, "positive_after_cost_edge_count")
        fresh_quote_candidate_count = _as_int(broad_same_venue_reprobe, "fresh_quote_candidate_count")
        repair_bucket_counts: dict[str, int] = {}
        fair_value_reasons = _int_count_dict(broad_same_venue_reprobe, "fair_value_unavailable_reason_counts")
        fill_blockers = _int_count_dict(broad_same_venue_reprobe, "fill_realism_blocker_counts")
        if fair_value_available_count <= 0 or fair_value_reasons:
            repair_bucket_counts["missing_strict_fv_linkage"] = max(
                same_venue_candidate_count,
                sum(fair_value_reasons.values()),
            )
        for blocker, count in fill_blockers.items():
            repair_bucket_counts[blocker] = count
        if repair_bucket_counts or positive_after_cost_edge_count <= 0:
            lane = {
                "lane_id": "same_venue_reprobe_strict_fv_repair",
                "source_package": "broad_same_venue_reprobe",
                "status": "blocked_pending_strict_fv_notional_spread_repair",
                "candidate_count": same_venue_candidate_count,
                "fresh_quote_candidate_count": fresh_quote_candidate_count,
                "fair_value_available_count": fair_value_available_count,
                "positive_after_cost_edge_count": positive_after_cost_edge_count,
                "required_next_action": "repair_reprobe_requested_notional_strict_fv_and_spread_before_after_cost_edge_review",
                "repair_bucket_counts": dict(sorted(repair_bucket_counts.items())),
                "sample_rows": _same_venue_reprobe_sample_rows(broad_same_venue_reprobe),
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
            if same_venue_spread_falsified or same_venue_strict_fv_falsified:
                lane.update(
                    {
                        "status": "falsified_or_exhausted",
                        "source_package": "same_venue_reprobe_strict_fv_notional_spread_repair_package",
                        "candidate_pool_after_spread_filter_count": _as_int(
                            same_venue_repair,
                            "candidate_pool_after_spread_filter_count",
                        ),
                        "spread_viability_decision": same_venue_repair.get("spread_viability_decision"),
                        "strict_fv_linkage_decision": same_venue_repair.get("strict_fv_linkage_decision"),
                        "required_next_action": (
                            "do_not_reopen_without_new_strict_fv_linkage_evidence"
                            if same_venue_strict_fv_falsified and not same_venue_spread_falsified
                            else "do_not_reopen_without_new_fresh_spread_survivor_evidence"
                        ),
                    }
                )
                exhausted_lanes.append(lane)
            else:
                active_lanes.append(lane)
    if graph_provenance_exhausted:
        exhausted_lanes.append(
            {
                "lane_id": "polymarket_constraint_graph",
                "source_package": "constraint_graph_resolution_source_provenance_repair_package",
                "status": "falsified_or_exhausted",
                "candidate_count": 0,
                "falsified_repair_row_count": _as_int(graph_resolution_repair, "repair_row_count"),
                "required_next_action": "do_not_reopen_without_new_external_named_resolution_source_artifact",
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
        )
    if active_lanes:
        return active_lanes + exhausted_lanes
    if exhausted_lanes:
        return [
            {
                "lane_id": "prediction_market_alpha_family_expansion",
                "source_package": "bounded_prediction_market_alpha_map_generation_package",
                "status": "blocked_pending_next_family_expansion",
                "candidate_count": 0,
                "required_next_action": "expand_or_falsify_next_prediction_market_alpha_family_offline",
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
        ] + exhausted_lanes
    return []


def _build_prediction_market_alpha_family_expansion_package(
    *,
    bounded_prediction_market_alpha_map_generation_package: Mapping[str, Any],
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    hyperliquid_probability: Mapping[str, Any],
) -> dict[str, Any]:
    expansion_selected = (
        bounded_prediction_market_alpha_map_generation_package.get("required_next_action")
        == "expand_or_falsify_next_prediction_market_alpha_family_offline"
        and bounded_prediction_market_alpha_map_generation_package.get("next_candidate_family_lane")
        == "prediction_market_alpha_family_expansion"
    )
    if not expansion_selected:
        return {
            "version": 1,
            "schema_version": "prediction_market_alpha_family_expansion_package_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "runtime_policy_eligible": False,
            "runtime_policy_changed": False,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "ready_for_live_submit": False,
            "ready_to_load_funds": False,
            "trading_ready": False,
            "status": "blocked_alpha_family_expansion_not_selected",
            "required_next_action": "finish_current_candidate_lane_before_alpha_family_expansion",
            "primary_lane_id": None,
            "candidate_family_lane_count": 0,
            "candidate_family_ready_count": 0,
            "blockers": ["alpha_family_expansion_not_selected"],
            "candidate_family_lanes": [],
        }

    candidate_pair_count = _as_int(cross_venue_outcome_arbitrage, "candidate_pair_count")
    exact_pair_count = _as_int(cross_venue_outcome_arbitrage, "exact_pair_count")
    ev_available_count = _as_int(cross_venue_ev, "ev_available_count")
    positive_after_cost_count = _as_int(cross_venue_ev, "positive_after_cost_count")
    fee_provenance_blocked_count = max(
        _as_int(cross_venue_outcome_arbitrage, "fee_provenance_blocked_count"),
        _as_int(cross_venue_ev, "fee_provenance_blocked_count"),
    )
    probability_available_count = _as_int(hyperliquid_probability, "available_count")
    probability_provenance_ready_count = _as_int(hyperliquid_probability, "probability_provenance_ready_count")

    blockers: list[str] = []
    if exact_pair_count <= 0:
        blockers.append("cross_venue_exact_pairs_missing")
    if ev_available_count <= 0:
        blockers.append("cross_venue_ev_unavailable")
    if positive_after_cost_count <= 0:
        blockers.append("cross_venue_positive_after_cost_missing")
    if fee_provenance_blocked_count > 0:
        blockers.append("cross_venue_fee_provenance_missing")
    if probability_available_count <= 0 or probability_provenance_ready_count <= 0:
        blockers.append("hyperliquid_probability_unavailable")

    cross_venue_ready = (
        candidate_pair_count > 0
        and exact_pair_count > 0
        and ev_available_count > 0
        and positive_after_cost_count > 0
        and fee_provenance_blocked_count <= 0
    )
    hyperliquid_probability_ready = probability_available_count > 0 and probability_provenance_ready_count > 0
    ready_count = int(cross_venue_ready) + int(hyperliquid_probability_ready)
    cross_venue_lane = {
        "lane_id": "cross_venue_locked_arbitrage_identity_repair",
        "source_packages": ["cross_venue_outcome_arbitrage", "cross_venue_ev"],
        "status": "ready_for_alpha_map_materialization" if cross_venue_ready else "blocked_pending_identity_fee_ev_repair",
        "candidate_pair_count": candidate_pair_count,
        "exact_pair_count": exact_pair_count,
        "source_pair_count": _as_int(cross_venue_ev, "source_pair_count"),
        "source_exact_pair_count": _as_int(cross_venue_ev, "source_exact_pair_count"),
        "ev_available_count": ev_available_count,
        "positive_after_cost_count": positive_after_cost_count,
        "fee_provenance_blocked_count": fee_provenance_blocked_count,
        "non_exact_reason_counts": _int_count_dict(cross_venue_outcome_arbitrage, "non_exact_reason_counts"),
        "coverage_reason_counts": _int_count_dict(cross_venue_ev, "coverage_reason_counts"),
        "fee_state_counts": _int_count_dict(cross_venue_ev, "fee_state_counts")
        or _int_count_dict(cross_venue_outcome_arbitrage, "fee_state_counts"),
        "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
    }
    hyperliquid_probability_lane = {
        "lane_id": "hyperliquid_probability_provenance_repair",
        "source_package": "hyperliquid_probability",
        "status": "ready_for_compare_only_alpha_map_inputs" if hyperliquid_probability_ready else "blocked_pending_probability_input_provenance",
        "available_count": probability_available_count,
        "probability_provenance_ready_count": probability_provenance_ready_count,
        "unavailable_reason_counts": _int_count_dict(hyperliquid_probability, "unavailable_reason_counts"),
        "required_next_action": "repair_hyperliquid_probability_input_provenance_offline",
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
    }

    if cross_venue_ready and hyperliquid_probability_ready:
        status = "blocked_pending_alpha_map_artifact_materialization"
        required_next_action = "materialize_prediction_market_alpha_map_from_repaired_family_inputs_offline"
    elif (
        exact_pair_count <= 0
        or ev_available_count <= 0
        or positive_after_cost_count <= 0
        or fee_provenance_blocked_count > 0
    ):
        status = "blocked_pending_cross_venue_identity_repair_or_falsification"
        required_next_action = "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline"
    else:
        status = "blocked_pending_hyperliquid_probability_provenance_repair"
        required_next_action = "repair_hyperliquid_probability_input_provenance_offline"

    return {
        "version": 1,
        "schema_version": "prediction_market_alpha_family_expansion_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "primary_lane_id": "cross_venue_locked_arbitrage_identity_repair",
        "candidate_family_lane_count": 2,
        "candidate_family_ready_count": ready_count,
        "blockers": list(dict.fromkeys(blockers)),
        "candidate_family_lanes": [cross_venue_lane, hyperliquid_probability_lane],
    }


_CRYPTO_UNDERLYINGS = {"BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "HYPE"}
_NON_CRYPTO_POLYMARKET_CONTEXT_TERMS = (
    " election",
    "by-election",
    "parliament",
    "candidate",
    "president",
    "resign",
    "council",
    "ufc",
    "rankings",
    "tournament",
    "team ",
    "wins ",
    "spacex",
    "ipo day",
    "fifa",
    "world cup",
)
_CRYPTO_PRICE_CONTEXT_TERMS = (
    " btc",
    "bitcoin",
    " eth",
    "ethereum",
    " sol",
    "solana",
    " xrp",
    " doge",
    "bnb",
    "hype",
)


def _cross_venue_left_context_classification(left: Mapping[str, Any], right: Mapping[str, Any]) -> str:
    right_underlying = _strict_text(right.get("underlying")).upper()
    if right_underlying not in _CRYPTO_UNDERLYINGS:
        return "unknown_context"
    text_parts = [
        _strict_text(left.get("question")),
        _strict_text(left.get("title")),
        _strict_text(left.get("event_title")),
        _strict_text(left.get("slug")),
        _strict_text(left.get("event_slug")),
        _strict_text(left.get("rules_text")),
    ]
    non_empty_parts = [part for part in text_parts if part]
    if not non_empty_parts:
        return "source_context_missing"
    context = f" {' '.join(non_empty_parts).lower()} "
    if any(term in context for term in _CRYPTO_PRICE_CONTEXT_TERMS):
        return "possible_crypto_price_context"
    if any(term in context for term in _NON_CRYPTO_POLYMARKET_CONTEXT_TERMS):
        return "non_crypto_polymarket_context"
    return "unknown_context"


def _cross_venue_row_required_next_action(classification: str) -> str:
    if classification == "source_context_missing":
        return "materialize_source_context_before_contract_identity_repair"
    if classification == "non_crypto_polymarket_context":
        return "drop_non_crypto_polymarket_pair_or_narrow_cross_venue_discovery"
    return "repair_or_falsify_cross_venue_contract_identity_terms_for_pair"


def _cross_venue_identity_triage_counts(cross_venue_outcome_arbitrage: Mapping[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    raw_rows = cross_venue_outcome_arbitrage.get("rows", [])
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        return counts
    identity_keys = {"missing_underlying", "missing_expiry", "missing_target_price", "missing_settlement_source"}
    for raw in raw_rows:
        if not isinstance(raw, Mapping):
            continue
        reasons = [
            str(reason)
            for reason in raw.get("equivalence_reasons", [])
            if isinstance(reason, str) and reason.strip()
        ]
        blocked_reason = _strict_text(raw.get("blocked_reason"))
        if not identity_keys.intersection(reasons) and blocked_reason not in identity_keys:
            continue
        left_raw = raw.get("left")
        right_raw = raw.get("right")
        left: Mapping[str, Any] = left_raw if isinstance(left_raw, Mapping) else {}
        right: Mapping[str, Any] = right_raw if isinstance(right_raw, Mapping) else {}
        classification = _cross_venue_left_context_classification(left, right)
        counts[classification] = counts.get(classification, 0) + 1
    return counts


def _cross_venue_alpha_frontier_rows(
    cross_venue_outcome_arbitrage: Mapping[str, Any], *, limit: int = 3
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    capped_limit = max(0, min(int(limit), 3))
    raw_rows = cross_venue_outcome_arbitrage.get("rows", [])
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        return rows
    for raw in raw_rows:
        if len(rows) >= capped_limit:
            break
        if not isinstance(raw, Mapping):
            continue
        left_raw = raw.get("left")
        right_raw = raw.get("right")
        left: Mapping[str, Any] = left_raw if isinstance(left_raw, Mapping) else {}
        right: Mapping[str, Any] = right_raw if isinstance(right_raw, Mapping) else {}
        reasons = [
            str(reason)
            for reason in raw.get("equivalence_reasons", [])
            if isinstance(reason, str) and reason.strip()
        ]
        blocked_reason = _strict_text(raw.get("blocked_reason")) or (reasons[0] if reasons else "unknown")
        classification = _cross_venue_left_context_classification(left, right)
        rows.append(
            {
                "blocked_reason": blocked_reason,
                "equivalence_reasons": reasons or [blocked_reason],
                "left_market_id": _strict_text(left.get("venue_market_id")),
                "left_token_id": _strict_text(left.get("venue_token_id")) or _strict_text(left.get("asset_id")),
                "left_side": _strict_text(left.get("side")),
                "left_underlying": _strict_text(left.get("underlying")),
                "left_expiry_ts_utc": left.get("expiry_ts_utc"),
                "left_target_price": left.get("target_price"),
                "left_settlement_source": _strict_text(left.get("settlement_source")),
                "left_context_classification": classification,
                "right_market_id": _strict_text(right.get("venue_market_id")),
                "right_token_id": _strict_text(right.get("venue_token_id")) or _strict_text(right.get("asset_id")),
                "right_side": _strict_text(right.get("side")),
                "right_underlying": _strict_text(right.get("underlying")),
                "right_expiry_ts_utc": right.get("expiry_ts_utc"),
                "right_target_price": right.get("target_price"),
                "right_settlement_source": _strict_text(right.get("settlement_source")),
                "required_next_action": _cross_venue_row_required_next_action(classification),
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
        )
    return rows


def _build_cross_venue_alpha_family_repair_package(
    *,
    prediction_market_alpha_family_expansion_package: Mapping[str, Any],
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    hyperliquid_probability: Mapping[str, Any],
) -> dict[str, Any]:
    selected = (
        prediction_market_alpha_family_expansion_package.get("required_next_action")
        == "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline"
        or prediction_market_alpha_family_expansion_package.get("status")
        == "blocked_pending_cross_venue_identity_repair_or_falsification"
    )
    base: dict[str, Any] = {
        "version": 1,
        "schema_version": "cross_venue_alpha_family_repair_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
    }
    if not selected:
        return base | {
            "status": "blocked_cross_venue_repair_not_selected",
            "required_next_action": "finish_selected_alpha_family_lane_before_cross_venue_repair",
            "primary_blocker": "cross_venue_repair_not_selected",
            "source_pair_count": 0,
            "candidate_pair_count": 0,
            "contract_identity_blocker_count": 0,
            "side_polarity_blocker_count": 0,
            "fee_provenance_blocked_count": 0,
            "hyperliquid_probability_blocked_count": 0,
            "sample_limited_counts": False,
            "frontier_rows": [],
        }

    non_exact_counts = _int_count_dict(cross_venue_outcome_arbitrage, "non_exact_reason_counts")
    coverage_counts = _int_count_dict(cross_venue_ev, "coverage_reason_counts")
    identity_keys = ("missing_underlying", "missing_expiry", "missing_target_price", "missing_settlement_source")
    contract_identity_blocker_count = sum(non_exact_counts.get(key, 0) for key in identity_keys)
    side_polarity_blocker_count = (
        non_exact_counts.get("side_polarity_unknown", 0)
        + non_exact_counts.get("side_polarity_mismatch", 0)
        + coverage_counts.get("side_polarity_unknown", 0)
        + coverage_counts.get("side_polarity_mismatch", 0)
    )
    fee_provenance_blocked_count = max(
        _as_int(cross_venue_outcome_arbitrage, "fee_provenance_blocked_count"),
        _as_int(cross_venue_ev, "fee_provenance_blocked_count"),
    )
    probability_unavailable_counts = _int_count_dict(hyperliquid_probability, "unavailable_reason_counts")
    hyperliquid_probability_blocked_count = max(
        _as_int(hyperliquid_probability, "available_count"),
        max(probability_unavailable_counts.values(), default=0),
    )
    exact_pair_count = _as_int(cross_venue_outcome_arbitrage, "exact_pair_count")
    ev_available_count = _as_int(cross_venue_ev, "ev_available_count")
    positive_after_cost_count = _as_int(cross_venue_ev, "positive_after_cost_count")
    contract_identity_triage_counts = _cross_venue_identity_triage_counts(cross_venue_outcome_arbitrage)
    identity_triage_total = sum(contract_identity_triage_counts.values())
    non_crypto_identity_count = contract_identity_triage_counts.get("non_crypto_polymarket_context", 0)
    missing_context_identity_count = contract_identity_triage_counts.get("source_context_missing", 0)
    unknown_context_identity_count = contract_identity_triage_counts.get("unknown_context", 0)
    identity_triage_repair_actions: list[str] = []
    if non_crypto_identity_count > 0:
        identity_triage_repair_actions.append("drop_or_narrow_non_crypto_polymarket_pairs")
    if missing_context_identity_count > 0:
        identity_triage_repair_actions.append("materialize_missing_polymarket_source_context")
    if unknown_context_identity_count > 0:
        identity_triage_repair_actions.append("classify_unknown_polymarket_context_before_identity_repair")

    if (
        contract_identity_blocker_count > 0
        and identity_triage_total > 0
        and missing_context_identity_count == identity_triage_total
    ):
        status = "blocked_cross_venue_identity_triage_context_missing"
        primary_blocker = "polymarket_source_context_missing_for_identity_triage"
        required_next_action = "materialize_polymarket_question_title_slug_context_for_cross_venue_identity_triage"
    elif (
        contract_identity_blocker_count > 0
        and identity_triage_total > 0
        and non_crypto_identity_count == identity_triage_total
    ):
        status = "blocked_cross_venue_discovery_narrowing_before_identity_repair"
        primary_blocker = "non_crypto_polymarket_context_in_cross_venue_frontier"
        required_next_action = "narrow_cross_venue_discovery_to_crypto_price_binary_rows_or_expand_next_alpha_family_offline"
    elif (
        contract_identity_blocker_count > 0
        and identity_triage_total > 0
        and non_crypto_identity_count > 0
        and (missing_context_identity_count > 0 or unknown_context_identity_count > 0)
    ):
        status = "blocked_cross_venue_mixed_identity_triage_before_identity_repair"
        primary_blocker = "mixed_polymarket_context_triage_before_contract_identity_repair"
        required_next_action = "drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair"
    elif (
        contract_identity_blocker_count > 0
        and identity_triage_total > 0
        and unknown_context_identity_count == identity_triage_total
    ):
        status = "blocked_cross_venue_unknown_identity_triage_before_identity_repair"
        primary_blocker = "unknown_polymarket_context_before_contract_identity_repair"
        required_next_action = "classify_unknown_polymarket_context_or_expand_next_alpha_family_offline"
    elif contract_identity_blocker_count > 0 or exact_pair_count <= 0:
        status = "blocked_contract_identity_repair_before_fee_ev_revalidation"
        primary_blocker = "missing_contract_identity_terms"
        required_next_action = "repair_or_falsify_polymarket_contract_identity_terms_before_cross_venue_fee_ev_revalidation"
    elif side_polarity_blocker_count > 0:
        status = "blocked_side_polarity_repair_before_fee_ev_revalidation"
        primary_blocker = "side_polarity_mismatch_or_unknown"
        required_next_action = "repair_or_falsify_cross_venue_side_polarity_before_fee_ev_revalidation"
    elif fee_provenance_blocked_count > 0:
        status = "blocked_fee_provenance_repair_before_cross_venue_ev"
        primary_blocker = "fee_provenance_missing"
        required_next_action = "repair_cross_venue_fee_provenance_before_ev_revalidation"
    elif ev_available_count <= 0 or positive_after_cost_count <= 0:
        status = "blocked_cross_venue_ev_revalidation_or_falsification"
        primary_blocker = "cross_venue_after_cost_ev_missing"
        required_next_action = "revalidate_or_falsify_cross_venue_after_cost_ev_offline"
    else:
        status = "blocked_hyperliquid_probability_provenance_before_alpha_map_materialization"
        primary_blocker = "hyperliquid_probability_provenance_missing"
        required_next_action = "repair_hyperliquid_probability_input_provenance_offline"

    return base | {
        "status": status,
        "required_next_action": required_next_action,
        "primary_blocker": primary_blocker,
        "candidate_pair_count": _as_int(cross_venue_outcome_arbitrage, "candidate_pair_count"),
        "source_pair_count": _as_int(cross_venue_ev, "source_pair_count") or _as_int(cross_venue_outcome_arbitrage, "row_count"),
        "exact_pair_count": exact_pair_count,
        "source_exact_pair_count": _as_int(cross_venue_ev, "source_exact_pair_count"),
        "ev_available_count": ev_available_count,
        "positive_after_cost_count": positive_after_cost_count,
        "contract_identity_blocker_count": contract_identity_blocker_count,
        "side_polarity_blocker_count": side_polarity_blocker_count,
        "fee_provenance_blocked_count": fee_provenance_blocked_count,
        "hyperliquid_probability_blocked_count": hyperliquid_probability_blocked_count,
        "non_exact_reason_counts": non_exact_counts,
        "coverage_reason_counts": coverage_counts,
        "prefilter_blocker_counts": _int_count_dict(cross_venue_outcome_arbitrage, "prefilter_blocker_counts"),
        "fee_state_counts": _int_count_dict(cross_venue_ev, "fee_state_counts")
        or _int_count_dict(cross_venue_outcome_arbitrage, "fee_state_counts"),
        "hyperliquid_probability_unavailable_reason_counts": probability_unavailable_counts,
        "contract_identity_triage_counts": contract_identity_triage_counts,
        "identity_triage_repair_actions": identity_triage_repair_actions,
        "runtime_policy_probability_bridge_enabled": False,
        "sample_limited_counts": False,
        "frontier_rows": _cross_venue_alpha_frontier_rows(cross_venue_outcome_arbitrage),
    }


def _constraint_graph_frontier_next_action(primary_blocker: str) -> str:
    if primary_blocker in {"missing_rules_provenance", "generic_rules_provenance"}:
        return "repair_resolution_rules_source_provenance_for_constraint_graph"
    if primary_blocker == "constraint_not_exact":
        return "repair_constraint_exactness_metadata_or_drop_family"
    if primary_blocker == "side_polarity_unknown":
        return "repair_constraint_side_polarity_metadata_or_drop_family"
    if primary_blocker == "missing_executable_price":
        return "repair_executable_quote_evidence_for_constraint_graph"
    if primary_blocker == "thin_book_or_exit_liquidity_risk":
        return "repair_depth_exit_liquidity_evidence_for_constraint_graph"
    if primary_blocker == "true_no_constraint_violation_after_costs":
        return "expand_or_falsify_next_prediction_market_alpha_family_offline"
    return "inspect_constraint_graph_blocker_before_alpha_map_generation"


def _constraint_graph_repair_frontier(graph: Mapping[str, Any], *, limit: int = 3) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    capped_limit = max(0, min(int(limit), 3))
    raw_blocked = graph.get("blocked_rows", [])
    if isinstance(raw_blocked, Sequence) and not isinstance(raw_blocked, (str, bytes, bytearray)):
        for raw in raw_blocked:
            if len(rows) >= capped_limit:
                return rows
            if not isinstance(raw, Mapping):
                continue
            blockers = [str(blocker) for blocker in raw.get("blockers", []) if isinstance(blocker, str) and blocker.strip()]
            primary = blockers[0] if blockers else _strict_text(raw.get("blocker")) or "unknown"
            rows.append(
                _constraint_graph_source_diagnostics(raw)
                | {
                    "event_id": _strict_text(raw.get("event_id")),
                    "relation_group": _strict_text(raw.get("relation_group")),
                    "constraint_type": _strict_text(raw.get("constraint_type")),
                    "blockers": blockers or [primary],
                    "primary_blocker": primary,
                    "required_next_action": _constraint_graph_frontier_next_action(primary),
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )
    raw_no_edge = graph.get("no_edge_rows", [])
    if isinstance(raw_no_edge, Sequence) and not isinstance(raw_no_edge, (str, bytes, bytearray)):
        for raw in raw_no_edge:
            if len(rows) >= capped_limit:
                return rows
            if not isinstance(raw, Mapping):
                continue
            reason = _strict_text(raw.get("reason")) or "true_no_constraint_violation_after_costs"
            rows.append(
                {
                    "event_id": _strict_text(raw.get("event_id")),
                    "relation_group": _strict_text(raw.get("relation_group")),
                    "constraint_type": _strict_text(raw.get("constraint_type")),
                    "blockers": [reason],
                    "primary_blocker": reason,
                    "required_next_action": _constraint_graph_frontier_next_action(reason),
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )
    return rows


def _safe_constraint_graph_blocked_rows(raw_rows: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        return []
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        if not isinstance(raw, Mapping):
            continue
        blockers = [str(blocker) for blocker in raw.get("blockers", []) if isinstance(blocker, str) and blocker.strip()]
        primary = blockers[0] if blockers else _strict_text(raw.get("blocker")) or "unknown"
        rows.append(
            _constraint_graph_source_diagnostics(raw)
            | {
                "event_id": _strict_text(raw.get("event_id")),
                "relation_group": _strict_text(raw.get("relation_group")),
                "constraint_type": _strict_text(raw.get("constraint_type")),
                "blocker": primary,
                "blockers": blockers or [primary],
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    return rows


def _constraint_graph_source_diagnostics(raw: Mapping[str, Any]) -> dict[str, Any]:
    diagnostics: dict[str, Any] = {}
    source_row_count = _as_int(raw, "source_row_count")
    if source_row_count > 0:
        diagnostics["source_row_count"] = source_row_count
    rules_source_status_counts = _as_dict(raw, "rules_source_status_counts")
    if rules_source_status_counts:
        diagnostics["rules_source_status_counts"] = rules_source_status_counts
    rules_text_available_count = _as_int(raw, "rules_text_available_count")
    if rules_text_available_count > 0:
        diagnostics["rules_text_available_count"] = rules_text_available_count
    public_source_provenance_values = raw.get("public_source_provenance_values")
    if isinstance(public_source_provenance_values, Sequence) and not isinstance(
        public_source_provenance_values,
        (str, bytes, bytearray),
    ):
        values = [
            str(value)
            for value in public_source_provenance_values
            if isinstance(value, str) and value.strip()
        ]
        if values:
            diagnostics["public_source_provenance_values"] = values[:5]
    return diagnostics


def _safe_constraint_graph_no_edge_rows(raw_rows: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_rows, Sequence) or isinstance(raw_rows, (str, bytes, bytearray)):
        return []
    rows: list[dict[str, Any]] = []
    for raw in raw_rows:
        if not isinstance(raw, Mapping):
            continue
        rows.append(
            {
                "event_id": _strict_text(raw.get("event_id")),
                "relation_group": _strict_text(raw.get("relation_group")),
                "constraint_type": _strict_text(raw.get("constraint_type")),
                "reason": _strict_text(raw.get("reason")) or "true_no_constraint_violation_after_costs",
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    return rows


def _generic_constraint_graph_resolution_source(source: str) -> bool:
    normalized = " ".join(source.casefold().replace("_", " ").replace("-", " ").split())
    generic_values = {
        "public",
        "public reporting",
        "public api",
        "official",
        "official source",
        "credible reporting",
        "polymarket gamma market rules",
        "polymarket gamma placeholder",
        "polymarket placeholder",
    }
    return normalized in generic_values


def _constraint_graph_resolution_source_value(row: Mapping[str, Any]) -> str:
    for key in ("resolution_source", "resolutionSource", "rules_source"):
        value = _strict_text(row.get(key))
        if value:
            return value
    return ""


def _constraint_graph_resolution_source_materialization_status(row: Mapping[str, Any]) -> str:
    source = _constraint_graph_resolution_source_value(row)
    if not source:
        return "missing_named_resolution_source"
    if _generic_constraint_graph_resolution_source(source):
        return "generic_resolution_source"
    return "named_resolution_source"


def _constraint_graph_source_row_repair_status(status_counts: Mapping[str, Any]) -> str:
    if _as_int(status_counts, "missing_named_resolution_source") > 0:
        return "blocked_missing_named_resolution_source"
    if _as_int(status_counts, "generic_resolution_source") > 0:
        return "blocked_generic_resolution_source"
    if _as_int(status_counts, "named_resolution_source") > 0:
        return "inspect_inconsistent_named_source_graph_blocker"
    return "blocked_source_rows_missing"


def _source_row_status_counts(rows: list[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        status = _strict_text(row.get("rules_source_status")) or "missing_named_resolution_source"
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def _source_row_materialization_status_counts(rows: list[Mapping[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        status = _constraint_graph_resolution_source_materialization_status(row)
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def _build_constraint_graph_resolution_source_provenance_repair_package(
    *,
    polymarket_constraint_graph: Mapping[str, Any],
    polymarket_constraint_graph_source_rows: Mapping[str, Any],
    limit: int = 10,
) -> dict[str, Any]:
    graph_blocker_counts = _int_count_dict(polymarket_constraint_graph, "blocker_counts")
    missing_count = int(graph_blocker_counts.get("missing_rules_provenance", 0))
    generic_count = int(graph_blocker_counts.get("generic_rules_provenance", 0))
    provenance_blocked_count = missing_count + generic_count
    raw_blocked_rows = polymarket_constraint_graph.get("blocked_rows", [])
    blocked_rows = _safe_constraint_graph_blocked_rows(raw_blocked_rows)
    provenance_blockers = {"missing_rules_provenance", "generic_rules_provenance"}
    missing_blocked_rows = [
        row for row in blocked_rows if provenance_blockers.intersection(_string_list(row.get("blockers", [])))
    ]
    grouped_missing_blocked_rows: dict[tuple[str, str], dict[str, Any]] = {}
    for row in missing_blocked_rows:
        event_id = _strict_text(row.get("event_id"))
        relation_group = _strict_text(row.get("relation_group")) or event_id
        if not event_id or not relation_group:
            continue
        identity = (event_id, relation_group)
        existing = grouped_missing_blocked_rows.get(identity)
        if existing is None:
            grouped_missing_blocked_rows[identity] = dict(row)
            continue
        existing_blockers = _string_list(existing.get("blockers", []))
        row_blockers = _string_list(row.get("blockers", []))
        existing["blockers"] = list(dict.fromkeys(existing_blockers + row_blockers))
    raw_source_rows = polymarket_constraint_graph_source_rows.get("rows", [])
    source_rows: list[Mapping[str, Any]] = [
        row
        for row in raw_source_rows
        if isinstance(raw_source_rows, Sequence)
        and not isinstance(raw_source_rows, (str, bytes, bytearray))
        and isinstance(row, Mapping)
    ]
    source_rows_by_identity: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for row in source_rows:
        event_id = _strict_text(row.get("event_id"))
        relation_group = _strict_text(row.get("relation_group")) or event_id
        if event_id and relation_group:
            source_rows_by_identity.setdefault((event_id, relation_group), []).append(row)

    repair_rows: list[dict[str, Any]] = []
    repair_status_counts: dict[str, int] = {}
    materialization_status_counts: dict[str, int] = {}
    materialized_named_source_group_count = 0
    falsification_required_group_count = 0
    materialized_source_row_count = 0
    falsified_source_row_count = 0
    for blocked in grouped_missing_blocked_rows.values():
        event_id = _strict_text(blocked.get("event_id"))
        relation_group = _strict_text(blocked.get("relation_group")) or event_id
        matching_sources = source_rows_by_identity.get((event_id, relation_group), [])
        status_counts = _source_row_status_counts(matching_sources)
        materialization_counts = _source_row_materialization_status_counts(matching_sources)
        named_sources = list(
            dict.fromkeys(
                _constraint_graph_resolution_source_value(source)
                for source in matching_sources
                if _constraint_graph_resolution_source_materialization_status(source) == "named_resolution_source"
            )
        )
        falsification_reasons = [
            status
            for status in ("missing_named_resolution_source", "generic_resolution_source")
            if materialization_counts.get(status, 0) > 0
        ]
        if matching_sources and not falsification_reasons and materialization_counts.get("named_resolution_source", 0) == len(
            matching_sources
        ):
            repair_status = "ready_for_constraint_graph_rebuild_after_named_resolution_source_materialization"
            row_next_action = "rebuild_constraint_graph_with_materialized_named_resolution_sources"
            materialized_named_source_group_count += 1
        elif "missing_named_resolution_source" in falsification_reasons:
            repair_status = "falsify_or_drop_missing_named_resolution_source_rows"
            row_next_action = "falsify_or_drop_constraint_graph_rows_without_named_resolution_source"
            falsification_required_group_count += 1
        elif "generic_resolution_source" in falsification_reasons:
            repair_status = "falsify_or_drop_generic_resolution_source_rows"
            row_next_action = "falsify_or_drop_constraint_graph_rows_with_generic_resolution_source"
            falsification_required_group_count += 1
        else:
            repair_status = _constraint_graph_source_row_repair_status(status_counts)
            row_next_action = "materialize_named_resolution_source_for_constraint_graph_or_falsify_rows"
            falsification_required_group_count += 1
        for source_status, source_count in materialization_counts.items():
            materialization_status_counts[source_status] = materialization_status_counts.get(source_status, 0) + source_count
            if source_status == "named_resolution_source":
                materialized_source_row_count += source_count
            else:
                falsified_source_row_count += source_count
        if materialization_counts:
            for source_status, source_count in materialization_counts.items():
                source_repair_status = {
                    "named_resolution_source": "ready_for_constraint_graph_rebuild_after_named_resolution_source_materialization",
                    "missing_named_resolution_source": "falsify_or_drop_missing_named_resolution_source_rows",
                    "generic_resolution_source": "falsify_or_drop_generic_resolution_source_rows",
                }.get(source_status, repair_status)
                repair_status_counts[source_repair_status] = repair_status_counts.get(source_repair_status, 0) + source_count
        else:
            repair_status_counts[repair_status] = repair_status_counts.get(repair_status, 0) + 1
        public_values = sorted(
            {
                str(row.get("public_source_provenance"))
                for row in matching_sources
                if isinstance(row.get("public_source_provenance"), str) and str(row.get("public_source_provenance")).strip()
            }
        )
        source_samples: list[dict[str, Any]] = []
        for source in matching_sources[:3]:
            materialized_source = _constraint_graph_resolution_source_value(source)
            source_samples.append(
                {
                    "market_id": _strict_text(source.get("market_id")),
                    "outcome_id": _strict_text(source.get("outcome_id")),
                    "outcome_label": _strict_text(source.get("outcome_label")),
                    "rules_source_status": _strict_text(source.get("rules_source_status"))
                    or "missing_named_resolution_source",
                    "materialization_status": _constraint_graph_resolution_source_materialization_status(source),
                    "materialized_resolution_source": materialized_source,
                    "rules_source": _strict_text(source.get("rules_source")),
                    "rules_text_available": source.get("rules_text_available") is True,
                    "rules_text_excerpt": _strict_text(source.get("rules_text_excerpt")),
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "runtime_policy_eligible": False,
                }
            )
        repair_rows.append(
            {
                "event_id": event_id,
                "relation_group": relation_group,
                "constraint_type": _strict_text(blocked.get("constraint_type")),
                "blockers": _string_list(blocked.get("blockers", [])),
                "repair_status": repair_status,
                "required_next_action": row_next_action,
                "source_row_count": len(matching_sources),
                "source_row_status_counts": status_counts,
                "materialization_status_counts": materialization_counts,
                "materialized_named_resolution_source_names": named_sources,
                "falsification_reasons": falsification_reasons,
                "rules_text_available_count": sum(1 for row in matching_sources if row.get("rules_text_available") is True),
                "rules_text_is_admissible_proof": False,
                "public_source_provenance_values": public_values[:5],
                "accepted_source_fields": ["resolution_source", "resolutionSource", "rules_source"],
                "rejected_source_fields": ["rules_text", "rules", "question", "title", "public_source_provenance"],
                "source_row_samples": source_samples,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "ready_for_live_submit": False,
                "ready_to_load_funds": False,
                "runtime_policy_eligible": False,
            }
        )

    bounded_limit = max(0, int(limit))
    source_schema = _strict_text(polymarket_constraint_graph_source_rows.get("schema"))
    provenance_exhausted_by_v2_source_artifact = (
        source_schema == "polymarket_constraint_graph_source_rows_v2"
        and bool(repair_rows)
        and materialized_named_source_group_count == 0
        and falsification_required_group_count == len(repair_rows)
        and bool(source_rows)
    )
    if provenance_blocked_count <= 0:
        status = "not_applicable_no_resolution_source_provenance_blocker"
        required_next_action = "continue_constraint_graph_exactness_or_alpha_generation"
    elif not source_rows:
        status = "blocked_constraint_graph_source_rows_missing"
        required_next_action = "materialize_constraint_graph_source_rows_before_resolution_source_repair"
    elif repair_rows and materialized_named_source_group_count == len(repair_rows):
        status = "ready_to_rebuild_constraint_graph_after_resolution_source_repair"
        required_next_action = "rebuild_constraint_graph_with_materialized_named_resolution_sources"
    elif materialized_named_source_group_count > 0:
        status = "partial_named_resolution_source_materialization_requires_falsification"
        required_next_action = "materialize_remaining_named_resolution_sources_or_falsify_unrepairable_constraint_graph_rows"
    elif provenance_exhausted_by_v2_source_artifact:
        status = "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
        required_next_action = "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source"
    else:
        status = "blocked_pending_named_resolution_source_provenance_repair"
        required_next_action = "materialize_named_resolution_source_for_constraint_graph_or_falsify_rows"

    return {
        "version": 2,
        "schema_version": "constraint_graph_resolution_source_provenance_repair_package_v2",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "source_schema": source_schema,
        "missing_rules_provenance_blocked_count": missing_count,
        "generic_rules_provenance_blocked_count": generic_count,
        "resolution_source_provenance_blocked_count": provenance_blocked_count,
        "constraint_graph_blocker_counts": graph_blocker_counts,
        "source_artifact_row_count": _as_int(polymarket_constraint_graph_source_rows, "source_row_count"),
        "source_artifact_rules_source_status_counts": _int_count_dict(
            polymarket_constraint_graph_source_rows,
            "rules_source_status_counts",
        ),
        "source_artifact_materialization_counts": _int_count_dict(
            polymarket_constraint_graph_source_rows,
            "source_materialization_counts",
        ),
        "repair_row_count": len(repair_rows),
        "repair_status_counts": dict(sorted(repair_status_counts.items())),
        "materialization_status_counts": dict(sorted(materialization_status_counts.items())),
        "materialized_named_source_group_count": materialized_named_source_group_count,
        "falsification_required_group_count": falsification_required_group_count,
        "materialized_source_row_count": materialized_source_row_count,
        "falsified_source_row_count": falsified_source_row_count,
        "repair_rows": repair_rows[:bounded_limit],
        "pass_condition": "all blocked constraint graph source rows have named non-generic resolution_source evidence and still show positive after-cost constraint edge",
        "kill_condition": "named-source repair is unavailable or repaired rows fail exactness/after-cost/freshness/fill proof",
        "rules_text_is_admissible_proof": False,
    }



def _build_bounded_prediction_market_alpha_map_generation_package(
    *,
    bounded_alternate_family_discovery_experiment_package: Mapping[str, Any],
    prediction_market_alpha_map: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    polymarket_constraint_graph: Mapping[str, Any] | None = None,
    constraint_graph_resolution_source_provenance_repair_package: Mapping[str, Any] | None = None,
    broad_same_venue_reprobe: Mapping[str, Any],
    same_venue_reprobe_strict_fv_notional_spread_repair_package: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    alpha_artifact_present = prediction_market_alpha_map.get("artifact_present") is True
    alternate_requires_generation = (
        bounded_alternate_family_discovery_experiment_package.get("required_next_action")
        == "generate_bounded_prediction_market_alpha_map_candidate_families_offline"
    )
    graph = polymarket_constraint_graph if isinstance(polymarket_constraint_graph, Mapping) else {}
    cross_rows = cross_venue_ev.get("rows")
    cross_source_present = isinstance(cross_rows, list)
    cross_source_row_count = len(cross_rows) if isinstance(cross_rows, list) else 0
    graph_candidate_count = _as_int(graph, "candidate_count")
    graph_no_edge_count = _as_int(graph, "no_edge_count")
    graph_blocked_count = _as_int(graph, "blocked_count")
    graph_blocker_counts = _as_dict(graph, "blocker_counts")
    graph_repair_frontier = _constraint_graph_repair_frontier(graph)
    graph_resolution_repair = (
        constraint_graph_resolution_source_provenance_repair_package
        if isinstance(constraint_graph_resolution_source_provenance_repair_package, Mapping)
        else {}
    )
    graph_provenance_exhausted = (
        graph_resolution_repair.get("status")
        == "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
        and str(graph_resolution_repair.get("required_next_action") or "")
        == "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source"
        and _as_int(graph_resolution_repair, "repair_row_count") > 0
        and _as_int(graph_resolution_repair, "materialized_named_source_group_count") == 0
    )
    next_candidate_family_lanes = _bounded_next_candidate_family_lanes(
        broad_same_venue_reprobe=broad_same_venue_reprobe,
        graph_provenance_exhausted=graph_provenance_exhausted,
        graph_resolution_repair=graph_resolution_repair,
        same_venue_reprobe_strict_fv_notional_spread_repair_package=(
            same_venue_reprobe_strict_fv_notional_spread_repair_package
        ),
    )
    next_candidate_family_lane = (
        _strict_text(next_candidate_family_lanes[0].get("lane_id"))
        if next_candidate_family_lanes
        else "polymarket_constraint_graph"
    )
    graph_source_row_count = _as_int(graph, "source_row_count")
    graph_source_present = (
        graph.get("artifact_present") is True
        or graph_candidate_count > 0
        or graph_no_edge_count > 0
        or graph_blocked_count > 0
        or graph_source_row_count > 0
    )
    source_artifact_count = (1 if cross_source_present else 0) + (1 if graph_source_present else 0)
    source_row_count = graph_source_row_count if graph_source_present else cross_source_row_count
    usable_source_rows = graph_candidate_count if graph_source_present else _cross_venue_ev_usable_alpha_source_rows(cross_venue_ev)
    minimum_count = _as_int(bounded_alternate_family_discovery_experiment_package, "minimum_new_family_candidate_count")
    if minimum_count <= 0:
        minimum_count = 5
    ready_count = _as_int(prediction_market_alpha_map, "paper_review_candidate_count") if alpha_artifact_present else 0
    positive_edge_count = _as_int(prediction_market_alpha_map, "positive_edge_candidate_count") if alpha_artifact_present else 0
    alpha_edge_proof_state = _as_dict(prediction_market_alpha_map, "edge_proof_state") if alpha_artifact_present else {}
    alpha_edge_proof_status = _strict_text(alpha_edge_proof_state.get("status"))
    alpha_edge_proof_blocker_counts = _as_dict(alpha_edge_proof_state, "positive_edge_blocker_counts")
    alpha_edge_proof_required_terms = [
        str(term)
        for term in alpha_edge_proof_state.get("required_proof_terms", [])
        if isinstance(term, str) and term.strip()
    ]
    alpha_edge_proof_frontier_candidates = _alpha_map_edge_proof_frontier_candidates(alpha_edge_proof_state)
    shortfall = max(0, minimum_count - ready_count)
    blockers: list[str] = []
    if not alternate_requires_generation and not alpha_artifact_present:
        blockers.append("alpha_map_generation_not_selected")
    if not alpha_artifact_present:
        blockers.append("prediction_market_alpha_map_artifact_missing")
    if source_artifact_count <= 0:
        blockers.append("alpha_source_artifacts_missing")
    if graph_source_present and graph_no_edge_count > 0 and graph_candidate_count <= 0:
        blockers.append("constraint_graph_no_edge_candidates")
    if graph_source_present and graph_blocked_count > 0 and graph_candidate_count <= 0 and not graph_provenance_exhausted:
        blockers.append("constraint_graph_blocked_candidates")
    if graph_source_present and graph_blocked_count > 0 and graph_candidate_count <= 0 and graph_provenance_exhausted:
        blockers.append("constraint_graph_provenance_exhausted_current_lane_falsified")
    same_venue_repair = (
        same_venue_reprobe_strict_fv_notional_spread_repair_package
        if isinstance(same_venue_reprobe_strict_fv_notional_spread_repair_package, Mapping)
        else {}
    )
    same_venue_spread_falsified = (
        same_venue_repair.get("status") == "failed_fresh_same_venue_reprobe_zero_spread_survivors"
        and same_venue_repair.get("spread_viability_decision") == "kill_same_venue_family_or_expand_next_alpha_family"
    )
    same_venue_strict_fv_falsified = (
        same_venue_repair.get("status") == "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families"
        and same_venue_repair.get("strict_fv_linkage_decision") == "kill_unlinked_family_or_expand_next_alpha_family"
    )
    if same_venue_spread_falsified:
        blockers.append("same_venue_spread_family_falsified")
    if same_venue_strict_fv_falsified:
        blockers.append("same_venue_strict_fv_linkage_family_falsified")
    if source_artifact_count > 0 and usable_source_rows <= 0 and not graph_no_edge_count and not graph_blocked_count:
        blockers.append("no_usable_alpha_source_rows")
    if _as_int(broad_same_venue_reprobe, "candidate_count") <= 0:
        blockers.append("same_venue_reprobe_candidate_context_missing")
    if shortfall > 0:
        blockers.append("alpha_map_candidate_pool_shortfall")

    if alpha_artifact_present and ready_count >= minimum_count:
        status = "alpha_map_artifact_ready_for_bounded_discovery"
        required_next_action = "review_alpha_map_candidates_against_alternate_family_gate"
    elif alpha_artifact_present and positive_edge_count > 0 and ready_count < minimum_count:
        status = "blocked_alpha_map_edge_candidates_need_risk_fill_proof"
        required_next_action = "prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline"
    elif alpha_artifact_present and ready_count < minimum_count:
        status = "blocked_alpha_map_candidate_pool_shortfall"
        required_next_action = "expand_or_falsify_next_prediction_market_alpha_family_offline"
    elif graph_source_present and graph_candidate_count > 0:
        status = "blocked_alpha_map_artifact_not_materialized"
        required_next_action = "build_prediction_market_alpha_map_artifact_from_constraint_graph_candidates_offline"
    elif graph_source_present and graph_blocked_count > 0 and graph_candidate_count <= 0 and graph_provenance_exhausted:
        status = (
            "blocked_current_candidate_lanes_falsified"
            if (same_venue_spread_falsified or same_venue_strict_fv_falsified)
            and next_candidate_family_lane == "prediction_market_alpha_family_expansion"
            else "blocked_constraint_graph_provenance_exhausted_current_lane_falsified"
        )
        required_next_action = (
            "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline"
            if next_candidate_family_lane == "same_venue_reprobe_strict_fv_repair"
            else "expand_or_falsify_next_prediction_market_alpha_family_offline"
        )
    elif graph_source_present and graph_blocked_count > 0 and graph_candidate_count <= 0:
        status = "blocked_constraint_graph_rows_need_repair"
        required_next_action = "repair_constraint_graph_source_row_metadata_or_expand_family_offline"
    elif graph_source_present and graph_no_edge_count > 0 and graph_candidate_count <= 0:
        status = "blocked_constraint_graph_no_edge_candidates"
        required_next_action = "expand_or_falsify_next_prediction_market_alpha_family_offline"
    elif source_artifact_count <= 0:
        status = "blocked_no_alpha_source_artifacts"
        required_next_action = "collect_bounded_alpha_source_artifacts_offline"
    elif usable_source_rows <= 0:
        status = "blocked_no_usable_alpha_source_rows"
        required_next_action = "materialize_constraint_graph_source_rows_from_polymarket_events_offline"
    else:
        status = "blocked_alpha_map_artifact_not_materialized"
        required_next_action = "build_prediction_market_alpha_map_artifact_from_usable_source_rows_offline"

    final_bounded_proof_disproof_attempted = status == "blocked_current_candidate_lanes_falsified"
    kill_criteria_triggered: list[str] = []
    if final_bounded_proof_disproof_attempted and usable_source_rows <= 0:
        kill_criteria_triggered.append("zero_usable_candidate_rows_after_final_family_expansion")
    if final_bounded_proof_disproof_attempted and positive_edge_count <= 0:
        kill_criteria_triggered.append("zero_positive_edge_candidates_after_final_family_expansion")
    if final_bounded_proof_disproof_attempted and shortfall > 0:
        kill_criteria_triggered.append("candidate_pool_shortfall_after_final_family_expansion")
    if final_bounded_proof_disproof_attempted and graph_provenance_exhausted:
        kill_criteria_triggered.append("constraint_graph_lane_falsified")
    if final_bounded_proof_disproof_attempted and same_venue_spread_falsified:
        kill_criteria_triggered.append("same_venue_spread_lane_falsified")
    if final_bounded_proof_disproof_attempted and same_venue_strict_fv_falsified:
        kill_criteria_triggered.append("same_venue_strict_fv_lane_falsified")
    project_closeout_review_recommended = (
        final_bounded_proof_disproof_attempted
        and "zero_usable_candidate_rows_after_final_family_expansion" in kill_criteria_triggered
        and "zero_positive_edge_candidates_after_final_family_expansion" in kill_criteria_triggered
        and "candidate_pool_shortfall_after_final_family_expansion" in kill_criteria_triggered
        and (
            "constraint_graph_lane_falsified" in kill_criteria_triggered
            or "same_venue_spread_lane_falsified" in kill_criteria_triggered
            or "same_venue_strict_fv_lane_falsified" in kill_criteria_triggered
        )
    )
    recommended_operator_decision = (
        "close_or_radically_pivot_project_before_more_engineering"
        if project_closeout_review_recommended
        else "continue_bounded_offline_proof_disproof"
    )

    return {
        "version": 1,
        "schema_version": "bounded_prediction_market_alpha_map_generation_package_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": required_next_action,
        "alpha_map_artifact_present": alpha_artifact_present,
        "alternate_family_discovery_status": bounded_alternate_family_discovery_experiment_package.get("status"),
        "source_artifact_count": source_artifact_count,
        "source_row_count": source_row_count,
        "usable_source_candidate_row_count": usable_source_rows,
        "constraint_graph_candidate_count": graph_candidate_count,
        "constraint_graph_no_edge_count": graph_no_edge_count,
        "constraint_graph_blocked_count": graph_blocked_count,
        "constraint_graph_blocker_counts": graph_blocker_counts,
        "constraint_graph_repair_frontier": graph_repair_frontier,
        "constraint_graph_exhausted_repair_status": _strict_text(graph_resolution_repair.get("status")),
        "constraint_graph_falsified_repair_row_count": (
            _as_int(graph_resolution_repair, "repair_row_count") if graph_provenance_exhausted else 0
        ),
        "paper_candidate_pool_additions_ready_count": ready_count,
        "alpha_map_positive_edge_candidate_count": positive_edge_count,
        "alpha_map_edge_proof_status": alpha_edge_proof_status,
        "alpha_map_edge_proof_blocker_counts": alpha_edge_proof_blocker_counts,
        "alpha_map_edge_proof_required_terms": alpha_edge_proof_required_terms,
        "alpha_map_edge_proof_frontier_candidates": alpha_edge_proof_frontier_candidates,
        "candidate_shortfall_after_generation": shortfall,
        "final_bounded_proof_disproof_attempted": final_bounded_proof_disproof_attempted,
        "project_closeout_review_recommended": project_closeout_review_recommended,
        "recommended_operator_decision": recommended_operator_decision,
        "kill_criteria_triggered": kill_criteria_triggered,
        "blockers": list(dict.fromkeys(blockers)),
        "next_candidate_family_lane": next_candidate_family_lane,
        "next_candidate_family_lanes": next_candidate_family_lanes,
    }


def _paper_canary_row(row: Any) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        return {
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
            "row_valid": False,
            "missing_order_fields": ["row"],
        }
    sanitized = dict(row)
    sanitized["paper_execution_authorized"] = False
    sanitized["live_execution_authorized"] = False
    sanitized["runtime_policy_eligible"] = False
    sanitized["runtime_policy_changed"] = False
    missing_fields = [str(item) for item in row.get("missing_order_fields", []) if isinstance(item, str)]
    required = [
        "candidate_key",
        "segment",
        "decision_timestamp_utc",
        "paper_order_intent",
        "token_id",
        "side",
        "limit_price",
        "notional_usd",
        "stop_condition_triggered",
        "post_run_review_status",
    ]
    for key in required:
        if key not in row or row.get(key) in (None, ""):
            missing_fields.append(key)
    limit_price = _snapshot_finite_float(row.get("limit_price"))
    if limit_price is None or limit_price <= 0.0 or limit_price >= 1.0:
        missing_fields.append("limit_price")
    notional = _snapshot_finite_float(row.get("notional_usd"))
    if notional is None or notional <= 0.0:
        missing_fields.append("notional_usd")
    sanitized["missing_order_fields"] = sorted(set(missing_fields))
    sanitized["row_valid"] = not sanitized["missing_order_fields"]
    return sanitized


def _parse_utc_epoch_seconds(value: Any) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).timestamp()


def _markout_cycle_index(markout_cycle_payload: Mapping[str, Any]) -> tuple[float | None, dict[tuple[str, str, str], dict[str, float]]]:
    cycle_epoch = _snapshot_finite_float(markout_cycle_payload.get("cycle_id"))
    raw_rows = markout_cycle_payload.get("monetization_candidate_distribution_rows", [])
    index: dict[tuple[str, str, str], dict[str, float]] = {}
    if not isinstance(raw_rows, list):
        return cycle_epoch, index
    for raw in raw_rows:
        if not isinstance(raw, Mapping):
            continue
        token_id = str(raw.get("token_id") or "").strip()
        market_id = str(raw.get("market_id") or "").strip()
        side = str(raw.get("trade_side") or raw.get("side") or "").strip().lower()
        row_evidence: dict[str, float] = {}
        markout_price = _snapshot_finite_float(raw.get("reference_price"))
        if markout_price is None:
            markout_price = _snapshot_finite_float(raw.get("entry_price"))
        if markout_price is not None:
            row_evidence["markout_price"] = markout_price
        for capacity_key in ("capacity_notional_p10", "max_safe_order_size", "capacity_divergence_bps"):
            value = _snapshot_finite_float(raw.get(capacity_key))
            if value is not None:
                row_evidence[capacity_key] = value
        if token_id and market_id and side in {"buy", "sell"} and row_evidence:
            index[(market_id, token_id, side)] = row_evidence
    return cycle_epoch, index


def _enrich_rows_with_later_cycle_markouts(
    rows: list[dict[str, Any]], markout_cycle_payload: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    if not markout_cycle_payload:
        return rows
    cycle_epoch, index = _markout_cycle_index(markout_cycle_payload)
    if cycle_epoch is None or not index:
        return rows
    enriched: list[dict[str, Any]] = []
    for row in rows:
        updated = dict(row)
        decision_epoch = _parse_utc_epoch_seconds(updated.get("decision_timestamp_utc"))
        if decision_epoch is not None and cycle_epoch > decision_epoch:
            key = (
                str(updated.get("market_id") or "").strip(),
                str(updated.get("token_id") or "").strip(),
                str(updated.get("side") or "").strip().lower(),
            )
            cycle_evidence = index.get(key)
            if cycle_evidence is not None:
                markout_price = cycle_evidence.get("markout_price")
                if _snapshot_finite_float(updated.get("markout_price")) is None and markout_price is not None:
                    updated["markout_price"] = markout_price
                    updated["post_trade_markout_price"] = markout_price
                    updated["markout_window_seconds"] = float(cycle_epoch - decision_epoch)
                    updated["markout_source"] = "later_cycle_reference_price"
                for capacity_key in ("capacity_notional_p10", "max_safe_order_size", "capacity_divergence_bps"):
                    if _snapshot_finite_float(updated.get(capacity_key)) is None and capacity_key in cycle_evidence:
                        updated[capacity_key] = cycle_evidence[capacity_key]
        enriched.append(updated)
    return enriched


def _build_paper_canary_execution_evidence_package(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    paper_canary_execution_artifact: Mapping[str, Any],
    markout_cycle_payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    explicit_auth = paper_canary_execution_artifact.get("explicit_user_paper_authorization_recorded") is True
    source_canary_ready = paper_canary_execution_artifact.get("canary_package_ready") is True
    canary_ready = (
        paper_only_canary_authorization_package.get("paper_canary_authorization_package_ready") is True
        or source_canary_ready
    )
    raw_rows = paper_canary_execution_artifact.get("rows", [])
    raw_skipped_rows = paper_canary_execution_artifact.get("skipped_rows", [])
    combined_raw_rows: list[Any] = []
    if isinstance(raw_rows, list):
        combined_raw_rows.extend(raw_rows)
    if isinstance(raw_skipped_rows, list):
        combined_raw_rows.extend(raw_skipped_rows)
    rows = _enrich_rows_with_later_cycle_markouts(
        [_paper_canary_row(row) for row in combined_raw_rows], markout_cycle_payload
    )
    source_artifact_blockers = [
        str(item)
        for item in paper_canary_execution_artifact.get("blockers", [])
        if isinstance(item, str)
    ]
    source_live_submit_attempts = _as_int(paper_canary_execution_artifact, "live_submit_attempts")
    source_executions_submitted = _as_int(paper_canary_execution_artifact, "executions_submitted")
    authorized_plan_ready_count = _as_int(paper_only_canary_authorization_package, "paper_canary_plan_ready_count")
    if authorized_plan_ready_count <= 0:
        authorized_plan_ready_count = _as_int(paper_only_canary_authorization_package, "positive_expectation_candidate_count")
    if authorized_plan_ready_count <= 0:
        authorized_plan_ready_count = _as_int(paper_canary_execution_artifact, "source_positive_expectation_candidate_count")
    caps = paper_only_canary_authorization_package.get("caps", {})
    if isinstance(caps, Mapping):
        cap_count = _as_int(caps, "max_candidate_count")
        if cap_count > 0 and authorized_plan_ready_count > 0:
            authorized_plan_ready_count = min(authorized_plan_ready_count, cap_count)
    blockers: list[str] = []
    blockers.extend(source_artifact_blockers)
    if source_live_submit_attempts > 0:
        blockers.append("source_live_submit_attempts_nonzero_safety_incident")
    if source_executions_submitted > 0:
        blockers.append("source_executions_submitted_nonzero_safety_incident")
    if not explicit_auth:
        blockers.append("explicit_user_paper_authorization_record_missing")
    if not canary_ready:
        blockers.append("paper_canary_authorization_package_not_ready")
    if not rows:
        blockers.append("paper_canary_execution_rows_missing")
    if authorized_plan_ready_count > 0 and len(rows) < authorized_plan_ready_count:
        blockers.append("paper_canary_execution_row_count_below_authorized_plan")
    if any(row.get("missing_order_fields") for row in rows):
        blockers.append("paper_order_payload_missing_or_incomplete")
    if any(row.get("stop_condition_triggered") is True for row in rows):
        blockers.append("paper_canary_rows_triggered_stop_conditions")

    blockers = list(dict.fromkeys(blockers))
    submitted_order_count = sum(1 for row in rows if row.get("post_run_review_status") == "paper_fill_simulated")
    evidence_ready = bool(explicit_auth and canary_ready and rows and not blockers and submitted_order_count > 0)
    return {
        "version": 1,
        "schema_version": "paper_canary_execution_evidence_package_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "paper_canary_execution_attempted": explicit_auth and bool(rows),
        "bounded_paper_canary_evidence_ready": evidence_ready,
        "row_count": len(rows),
        "authorized_plan_ready_count": authorized_plan_ready_count,
        "submitted_order_count": submitted_order_count if evidence_ready else 0,
        "live_submit_attempts": 0,
        "executions_submitted": 0,
        "source_live_submit_attempts": source_live_submit_attempts,
        "source_executions_submitted": source_executions_submitted,
        "source_safety_counters": {
            "source_live_submit_attempts": source_live_submit_attempts,
            "source_executions_submitted": source_executions_submitted,
        },
        "blockers": blockers,
        "required_next_action": "review_bounded_paper_canary_pnl_lcb_drawdown_capacity_divergence"
        if evidence_ready
        else (
            "materialize_executable_paper_order_payloads_before_canary_rerun"
            if "paper_order_payload_missing_or_incomplete" in blockers
            else (
                "rerun_paper_canary_with_full_authorized_candidate_batch"
                if "paper_canary_execution_row_count_below_authorized_plan" in blockers
                else "record_explicit_paper_authorization_before_canary_execution"
            )
        ),
        "rows": rows,
    }


def _paper_payload_identity(row: Mapping[str, Any]) -> str:
    candidate_key = str(row.get("candidate_key") or "").strip()
    if candidate_key:
        return candidate_key
    identity = "|".join(str(row.get(key) or "").strip() for key in ("market_id", "token_id", "side", "limit_price"))
    return identity if identity.strip("|") else ""


def _paper_artifact_payload_identities(payload: Mapping[str, Any]) -> set[str]:
    identities: set[str] = set()
    for collection_key in ("rows", "skipped_rows", "omitted_missing_payload_authorization_rows"):
        rows = payload.get(collection_key, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            identity = _paper_payload_identity(row)
            if identity:
                identities.add(identity)
    return identities


def _paper_pending_evidence_field_diagnostics(
    paper_canary_execution_evidence_package: Mapping[str, Any],
) -> dict[str, Any]:
    rows = paper_canary_execution_evidence_package.get("rows", [])
    if not isinstance(rows, list):
        rows = []
    missing_markout_count = 0
    missing_capacity_count = 0
    missing_capacity_fields: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        markout_window = _snapshot_finite_float(row.get("markout_window_seconds"))
        if _snapshot_finite_float(row.get("markout_price")) is None or markout_window is None or markout_window <= 0.0:
            missing_markout_count += 1
        if _snapshot_finite_float(row.get("capacity_notional_p10")) is None:
            missing_capacity_fields.add("capacity_notional_p10")
        if _snapshot_finite_float(row.get("max_safe_order_size")) is None:
            missing_capacity_fields.add("max_safe_order_size")
        if missing_capacity_fields and (
            _snapshot_finite_float(row.get("capacity_notional_p10")) is None
            or _snapshot_finite_float(row.get("max_safe_order_size")) is None
        ):
            missing_capacity_count += 1
    return {
        "paper_rows_missing_markout_count": missing_markout_count,
        "paper_rows_missing_capacity_count": missing_capacity_count,
        "paper_rows_missing_capacity_fields": sorted(missing_capacity_fields),
    }


def _paper_history_identity_diagnostics(
    *,
    latest_artifact: Mapping[str, Any],
    history: list[Mapping[str, Any]] | None,
) -> dict[str, int]:
    history_payloads = [payload for payload in (history or []) if isinstance(payload, Mapping)]
    latest_identities = _paper_artifact_payload_identities(latest_artifact)
    previous_payloads = history_payloads[:-1] if len(history_payloads) > 1 else []
    previous_identities: set[str] = set()
    for payload in previous_payloads:
        previous_identities.update(_paper_artifact_payload_identities(payload))
    reused = latest_identities & previous_identities
    fresh = latest_identities - previous_identities
    all_identities = set(previous_identities) | set(latest_identities)
    return {
        "historical_paper_sample_artifact_count": len(history_payloads),
        "historical_unique_payload_identity_count": len(all_identities),
        "latest_batch_payload_identity_count": len(latest_identities),
        "latest_batch_reused_identity_count": len(reused),
        "latest_batch_fresh_identity_count": len(fresh),
    }


def _read_paper_canary_execution_history(artifacts_dir: Path) -> list[Mapping[str, Any]]:
    paths = sorted(
        [path for path in artifacts_dir.glob("paper-only-canary-execution-*.json") if path.is_file()],
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    )
    payloads: list[Mapping[str, Any]] = []
    for path in paths:
        payload = dict(_read_json(path))
        payload["_artifact_name"] = path.name
        payloads.append(payload)
    return payloads


def _read_paper_markout_reprobe_history(artifacts_dir: Path) -> list[Mapping[str, Any]]:
    paths = sorted(
        [path for path in artifacts_dir.glob("paper-markout-reprobe-*.json") if path.is_file()],
        key=lambda path: (path.stat().st_mtime_ns, path.name),
    )
    payloads: list[Mapping[str, Any]] = []
    for path in paths:
        payload = dict(_read_json(path))
        payload["_artifact_name"] = path.name
        payloads.append(payload)
    return payloads


def _build_fresh_paper_sample_expansion_diagnostics(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    paper_canary_execution_artifact: Mapping[str, Any],
    paper_canary_execution_evidence_package: Mapping[str, Any],
    paper_pnl_lcb_review_package: Mapping[str, Any] | None = None,
    paper_canary_execution_history: list[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    source_blockers = _string_list(paper_canary_execution_artifact.get("blockers", []))
    evidence_blockers = _string_list(paper_canary_execution_evidence_package.get("blockers", []))
    pnl_review = paper_pnl_lcb_review_package if isinstance(paper_pnl_lcb_review_package, Mapping) else {}
    pnl_blockers = _string_list(pnl_review.get("blockers", []))
    blockers = list(dict.fromkeys(source_blockers + evidence_blockers))
    evidence_ready = paper_canary_execution_evidence_package.get("bounded_paper_canary_evidence_ready") is True
    explicit_auth = paper_canary_execution_artifact.get("explicit_user_paper_authorization_recorded") is True
    current_canary_ready = paper_only_canary_authorization_package.get("paper_canary_authorization_package_ready") is True
    canary_ready = current_canary_ready or paper_canary_execution_artifact.get("canary_package_ready") is True
    current_positive_count = _as_int(paper_only_canary_authorization_package, "positive_expectation_candidate_count")
    minimum_positive_count = max(_as_int(paper_only_canary_authorization_package, "minimum_positive_expectation_candidate_count"), 5)
    selected_count = _as_int(paper_canary_execution_artifact, "selected_candidate_count")
    row_count = _as_int(paper_canary_execution_evidence_package, "row_count")
    if selected_count <= 0:
        selected_count = row_count
    submitted_count = _as_int(paper_canary_execution_evidence_package, "submitted_order_count")
    if submitted_count <= 0:
        submitted_count = _as_int(paper_canary_execution_artifact, "submitted_order_count")
    authorized_plan_ready_count = _as_int(paper_canary_execution_evidence_package, "authorized_plan_ready_count")
    if authorized_plan_ready_count <= 0:
        authorized_plan_ready_count = _as_int(paper_only_canary_authorization_package, "paper_canary_plan_ready_count")
    max_candidate_count = _as_int(paper_canary_execution_artifact, "max_candidate_count")
    if max_candidate_count <= 0:
        caps = paper_only_canary_authorization_package.get("caps", {})
        max_candidate_count = _as_int(caps, "max_candidate_count") if isinstance(caps, Mapping) else 0

    pnl_review_ready = pnl_review.get("review_ready") is True
    pnl_lcb_passed = pnl_review.get("pnl_lcb_passed") is True
    pnl_review_failed = bool(evidence_ready and pnl_review_ready and not pnl_lcb_passed)
    history_identity_diagnostics = _paper_history_identity_diagnostics(
        latest_artifact=paper_canary_execution_artifact,
        history=paper_canary_execution_history,
    )
    pending_field_diagnostics = _paper_pending_evidence_field_diagnostics(
        paper_canary_execution_evidence_package
    )
    capacity_collection_missing = bool(
        pending_field_diagnostics["paper_rows_missing_capacity_count"] > 0
        and (
            "capacity_p10_below_intended_size" in pnl_blockers
            or "drawdown_capacity_divergence_review_missing" in pnl_blockers
        )
    )
    reused_sample_history_exhausted = bool(
        pnl_review_failed
        and history_identity_diagnostics["historical_paper_sample_artifact_count"] >= 2
        and history_identity_diagnostics["latest_batch_payload_identity_count"] >= minimum_positive_count
        and history_identity_diagnostics["latest_batch_reused_identity_count"]
        >= history_identity_diagnostics["latest_batch_payload_identity_count"]
        and history_identity_diagnostics["latest_batch_fresh_identity_count"] == 0
    )
    current_candidate_pool_below_lcb_floor = bool(
        pnl_review_failed and not current_canary_ready and current_positive_count < minimum_positive_count
    )
    markout_pending = bool(
        evidence_ready
        and not pnl_review_ready
        and (
            "paper_markout_window_missing" in pnl_blockers
            or "paper_pnl_rows_missing" in pnl_blockers
        )
    )

    if "paper_canary_fresh_payload_candidates_missing" in blockers:
        status = "blocked_fresh_payload_candidates_missing"
        next_action = "expand_fresh_payload_candidate_pool_before_next_paper_batch"
    elif not canary_ready or "paper_canary_authorization_package_not_ready" in blockers:
        status = "blocked_authorization_package_not_ready"
        next_action = "refresh_paper_canary_authorization_package_before_next_batch"
    elif not explicit_auth or "explicit_user_paper_authorization_record_missing" in blockers:
        status = "blocked_explicit_paper_authorization_missing"
        next_action = "record_explicit_paper_authorization_before_canary_execution"
    elif "paper_order_payload_missing_or_incomplete" in blockers:
        status = "blocked_payload_missing_or_incomplete"
        next_action = "materialize_executable_paper_order_payloads_before_canary_rerun"
    elif "paper_canary_execution_row_count_below_authorized_plan" in blockers:
        status = "blocked_incomplete_authorized_batch"
        next_action = "rerun_paper_canary_with_full_authorized_candidate_batch"
    elif markout_pending:
        status = "blocked_pending_post_paper_markout"
        next_action = (
            "collect_later_observe_cycle_markouts_and_capacity_evidence_before_lcb_review"
            if capacity_collection_missing
            else "collect_later_observe_cycle_markouts_before_lcb_review"
        )
        blockers = list(dict.fromkeys(blockers + pnl_blockers))
    elif "paper_pnl_lcb_persistent_negative_across_fresh_samples" in pnl_blockers:
        status = "blocked_persistent_negative_paper_pnl_lcb_requires_candidate_quality_repair"
        next_action = "repair_candidate_quality_before_more_paper_sampling"
        blockers = list(dict.fromkeys(blockers + pnl_blockers))
    elif current_candidate_pool_below_lcb_floor:
        status = "blocked_current_paper_canary_pool_below_lcb_minimum"
        next_action = "expand_positive_expectation_candidate_pool_offline_before_next_paper_batch"
        blockers = list(
            dict.fromkeys(blockers + pnl_blockers + ["current_paper_canary_candidate_pool_below_lcb_minimum"])
        )
    elif reused_sample_history_exhausted:
        status = "blocked_reused_paper_sample_identities_need_candidate_expansion"
        next_action = "expand_fresh_payload_candidate_pool_before_next_paper_batch"
        blockers = list(dict.fromkeys(blockers + pnl_blockers + ["reused_paper_sample_identities_exhausted"]))
    elif pnl_review_failed:
        status = "blocked_paper_pnl_lcb_requires_fresh_samples"
        next_action = "collect_additional_fresh_paper_samples_until_lcb_passes"
        blockers = list(dict.fromkeys(blockers + pnl_blockers))
    elif evidence_ready:
        status = "ready_for_paper_pnl_lcb_review"
        next_action = "review_bounded_paper_canary_pnl_lcb_drawdown_capacity_divergence"
    else:
        status = "blocked_pending_paper_sample_execution"
        next_action = "rerun_paper_canary_with_full_authorized_candidate_batch"

    return {
        "version": 1,
        "schema_version": "fresh_paper_sample_expansion_diagnostics_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_to_load_funds": False,
        "ready_for_live_submit": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": next_action,
        "canary_authorization_package_ready": canary_ready,
        "current_authorization_package_ready": current_canary_ready,
        "current_positive_expectation_candidate_count": current_positive_count,
        "minimum_positive_expectation_candidate_count": minimum_positive_count,
        "explicit_user_paper_authorization_recorded": explicit_auth,
        "bounded_paper_canary_evidence_ready": evidence_ready,
        "paper_pnl_lcb_review_ready": pnl_review_ready,
        "paper_pnl_lcb_passed": pnl_lcb_passed,
        "paper_pnl_lcb_blockers": pnl_blockers,
        "paper_pnl_sample_count": _as_int(pnl_review, "paper_pnl_sample_count"),
        "markout_ready_count": _as_int(pnl_review, "markout_ready_count"),
        "capacity_ready_count": _as_int(pnl_review, "capacity_ready_count"),
        "mean_paper_pnl": _snapshot_finite_float(pnl_review.get("mean_paper_pnl")),
        "median_paper_pnl": _snapshot_finite_float(pnl_review.get("median_paper_pnl")),
        "lower_confidence_bound": _snapshot_finite_float(pnl_review.get("lower_confidence_bound")),
        **pending_field_diagnostics,
        "fresh_payload_candidate_reuse_guard_enabled": paper_canary_execution_artifact.get(
            "fresh_payload_candidate_reuse_guard_enabled"
        )
        is True,
        **history_identity_diagnostics,
        "excluded_reused_candidate_count": _as_int(paper_canary_execution_artifact, "excluded_reused_candidate_count"),
        "selected_candidate_count": selected_count,
        "skipped_candidate_count": _as_int(paper_canary_execution_artifact, "skipped_candidate_count"),
        "omitted_missing_payload_authorization_count": _as_int(
            paper_canary_execution_artifact,
            "omitted_missing_payload_authorization_count",
        ),
        "skipped_missing_payload_fields": sorted(set(_string_list(paper_canary_execution_artifact.get("skipped_missing_payload_fields", [])))),
        "max_candidate_count": max_candidate_count,
        "authorized_plan_ready_count": authorized_plan_ready_count,
        "row_count": row_count,
        "submitted_order_count": submitted_count if evidence_ready else 0,
        "blockers": blockers,
    }


def _family_counts(rows: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not isinstance(rows, list):
        return counts
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        family = _strict_text(row.get("family"))
        if not family:
            continue
        counts[family] = counts.get(family, 0) + 1
    return counts


def _build_fresh_payload_candidate_expansion_plan(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    paper_canary_execution_artifact: Mapping[str, Any],
    fresh_paper_sample_expansion_diagnostics: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    diagnostics = (
        fresh_paper_sample_expansion_diagnostics
        if isinstance(fresh_paper_sample_expansion_diagnostics, Mapping)
        else {}
    )
    authorized_counts = _family_counts(paper_only_canary_authorization_package.get("rows", []))
    materialized_counts = _family_counts(paper_canary_execution_artifact.get("rows", []))
    omitted_rows = paper_canary_execution_artifact.get("omitted_missing_payload_authorization_rows", [])
    omitted_counts = _family_counts(omitted_rows)
    missing_fields_by_family: dict[str, set[str]] = {}
    if isinstance(omitted_rows, list):
        for row in omitted_rows:
            if not isinstance(row, Mapping):
                continue
            family = _strict_text(row.get("family"))
            if not family:
                continue
            missing_fields_by_family.setdefault(family, set()).update(_string_list(row.get("missing_order_fields", [])))

    families = sorted(set(authorized_counts) | set(materialized_counts) | set(omitted_counts))
    family_rows = []
    for family in families:
        missing_count = omitted_counts.get(family, 0)
        family_rows.append(
            {
                "family": family,
                "authorized_count": authorized_counts.get(family, 0),
                "latest_materialized_count": materialized_counts.get(family, 0),
                "missing_executable_payload_count": missing_count,
                "missing_order_fields": sorted(missing_fields_by_family.get(family, set())),
                "required_repair": "materialize_executable_payload_fields_offline" if missing_count > 0 else "none",
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
        )

    missing_executable_payload_count = sum(omitted_counts.values())
    missing_payload_family_count = sum(1 for count in omitted_counts.values() if count > 0)
    reused_all_latest = bool(
        _as_int(diagnostics, "latest_batch_reused_identity_count") > 0
        and _as_int(diagnostics, "latest_batch_fresh_identity_count") == 0
    )
    blockers: list[str] = []
    if missing_executable_payload_count > 0:
        blockers.append("authorized_family_executable_payloads_missing")
    if reused_all_latest:
        blockers.append("latest_paper_batch_reused_all_payload_identities")
    status = (
        "blocked_authorized_family_payload_materialization_missing"
        if missing_executable_payload_count > 0
        else (
            "blocked_fresh_payload_identity_pool_exhausted" if reused_all_latest else "ready_for_fresh_payload_candidate_review"
        )
    )
    next_action = (
        "materialize_executable_payloads_for_authorized_families_before_next_paper_batch"
        if missing_executable_payload_count > 0
        else (
            "expand_fresh_payload_candidate_pool_before_next_paper_batch"
            if reused_all_latest
            else "review_fresh_payload_candidate_pool_before_next_paper_batch"
        )
    )
    return {
        "version": 1,
        "schema_version": "fresh_payload_candidate_expansion_plan_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_to_load_funds": False,
        "ready_for_live_submit": False,
        "trading_ready": False,
        "status": status,
        "required_next_action": next_action,
        "authorized_family_count": len(authorized_counts),
        "materialized_family_count": len(materialized_counts),
        "missing_payload_family_count": missing_payload_family_count,
        "missing_executable_payload_count": missing_executable_payload_count,
        "latest_batch_reused_identity_count": _as_int(diagnostics, "latest_batch_reused_identity_count"),
        "latest_batch_fresh_identity_count": _as_int(diagnostics, "latest_batch_fresh_identity_count"),
        "blockers": blockers,
        "family_rows": family_rows,
    }


def _paper_row_pnl(row: Mapping[str, Any]) -> float | None:
    if row.get("post_run_review_status") != "paper_fill_simulated":
        return None
    price = _snapshot_finite_float(row.get("simulated_fill_price")) or _snapshot_finite_float(row.get("limit_price"))
    markout = _snapshot_finite_float(row.get("markout_price"))
    notional = _snapshot_finite_float(row.get("notional_usd"))
    side = str(row.get("side") or "").strip().lower()
    if price is None or markout is None or notional is None or price <= 0.0 or notional <= 0.0:
        return None
    if side not in {"buy", "sell"}:
        return None
    shares = notional / price
    pnl = (markout - price) * shares if side == "buy" else (price - markout) * shares
    return pnl if math.isfinite(pnl) else None


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _sample_stddev(values: list[float], mean: float) -> float:
    if len(values) < 2:
        return 0.0
    return math.sqrt(sum((value - mean) ** 2 for value in values) / (len(values) - 1))


def _max_drawdown(values: list[float]) -> float | None:
    if not values:
        return None
    equity = 0.0
    peak = 0.0
    drawdown = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return drawdown


def _paper_capacity_review(row: Mapping[str, Any]) -> bool:
    notional = _snapshot_finite_float(row.get("notional_usd"))
    if notional is None or notional <= 0.0:
        return False
    if "capacity_notional_p10" in row and row.get("capacity_notional_p10") is not None:
        capacity = _snapshot_finite_float(row.get("capacity_notional_p10"))
    else:
        capacity = _snapshot_finite_float(row.get("max_safe_order_size"))
    capacity_supports_notional = capacity is not None and capacity > 0.0 and notional <= capacity
    explicit_divergence = _snapshot_finite_float(row.get("capacity_divergence_bps"))
    divergence_ok = explicit_divergence is None or 0.0 <= explicit_divergence <= 1_000.0
    return bool(capacity_supports_notional and divergence_ok)


def _paper_identity_key(row: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return str(value)
    fallback = "|".join(str(row.get(key) or "") for key in ("segment", "token_id", "side", "limit_price"))
    return fallback.strip("|")


def _paper_pnl_stats(pnls: list[float]) -> dict[str, float | None]:
    mean_pnl = sum(pnls) / len(pnls) if pnls else None
    median_pnl = _median(pnls)
    stddev = _sample_stddev(pnls, mean_pnl) if mean_pnl is not None else None
    lower_confidence_bound = (
        mean_pnl - 1.96 * (stddev / math.sqrt(len(pnls)))
        if mean_pnl is not None and stddev is not None and pnls
        else None
    )
    return {
        "mean_pnl": mean_pnl,
        "median_pnl": median_pnl,
        "stddev": stddev,
        "lower_confidence_bound": lower_confidence_bound,
    }



def _top_identity_share(rows: list[tuple[Mapping[str, Any], float]], *fields: str) -> float | None:
    if not rows:
        return None
    counts: dict[str, int] = {}
    for row, _pnl in rows:
        key = _paper_identity_key(row, *fields)
        if key:
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    return max(counts.values()) / len(rows)

def _paper_markout_ready(row: Mapping[str, Any]) -> bool:
    markout_window_seconds = _snapshot_finite_float(row.get("markout_window_seconds"))
    return _paper_row_pnl(row) is not None and markout_window_seconds is not None and markout_window_seconds > 0.0


def _build_paper_pnl_lcb_review_package(
    *,
    paper_canary_execution_evidence_package: Mapping[str, Any],
) -> dict[str, Any]:
    evidence_ready = paper_canary_execution_evidence_package.get("bounded_paper_canary_evidence_ready") is True
    raw_rows = paper_canary_execution_evidence_package.get("rows", [])
    rows = [row for row in raw_rows if isinstance(raw_rows, list) and isinstance(row, Mapping)]
    pnl_rows = [(row, _paper_row_pnl(row)) for row in rows]
    valid_pnl_rows = [(row, pnl) for row, pnl in pnl_rows if pnl is not None]
    pnls = [pnl for _row, pnl in valid_pnl_rows]
    stats = _paper_pnl_stats(pnls)
    mean_pnl = stats["mean_pnl"]
    median_pnl = stats["median_pnl"]
    stddev = stats["stddev"]
    lower_confidence_bound = stats["lower_confidence_bound"]
    max_drawdown = _max_drawdown(pnls)
    min_sample_count = 5
    max_drawdown_allowed_usd = 0.25
    markout_ready_count = sum(1 for row in rows if _paper_markout_ready(row))
    capacity_ready_count = sum(1 for row in rows if _paper_capacity_review(row))
    capacity_review_passed = bool(rows and capacity_ready_count == len(rows))
    capacity_p10_supports_intended_size = capacity_review_passed
    candidate_keys = {
        _paper_identity_key(row, "candidate_key", "token_id") for row, _pnl in valid_pnl_rows
    }
    market_keys = {
        _paper_identity_key(row, "market_id", "condition_id", "token_id") for row, _pnl in valid_pnl_rows
    }
    unique_candidate_count = len({key for key in candidate_keys if key})
    unique_market_count = len({key for key in market_keys if key})
    max_allowed_sample_concentration_share = 0.60
    top_candidate_sample_share = _top_identity_share(valid_pnl_rows, "candidate_key", "token_id")
    top_market_sample_share = _top_identity_share(valid_pnl_rows, "market_id", "condition_id", "token_id")
    candidate_domination_detected = bool(len(pnls) >= min_sample_count and unique_candidate_count < 2)
    market_domination_detected = bool(len(pnls) >= min_sample_count and unique_market_count < 2)
    candidate_concentration_detected = bool(
        len(pnls) >= min_sample_count
        and top_candidate_sample_share is not None
        and top_candidate_sample_share > max_allowed_sample_concentration_share
    )
    market_concentration_detected = bool(
        len(pnls) >= min_sample_count
        and top_market_sample_share is not None
        and top_market_sample_share > max_allowed_sample_concentration_share
    )
    outlier_dependency_detected = bool(
        len(pnls) >= 3
        and mean_pnl is not None
        and mean_pnl > 0.0
        and (median_pnl is None or median_pnl < 0.0 or lower_confidence_bound is None or lower_confidence_bound < 0.0)
    )
    segment_reviews: list[dict[str, Any]] = []
    by_segment: dict[str, list[tuple[Mapping[str, Any], float]]] = {}
    for row, pnl in valid_pnl_rows:
        segment = str(row.get("segment") or row.get("family") or "unknown")
        by_segment.setdefault(segment, []).append((row, pnl))
    for segment, segment_rows in sorted(by_segment.items()):
        segment_pnls = [pnl for _row, pnl in segment_rows]
        segment_stats = _paper_pnl_stats(segment_pnls)
        segment_candidate_count = len({
            _paper_identity_key(row, "candidate_key", "token_id") for row, _pnl in segment_rows
        })
        segment_market_count = len({
            _paper_identity_key(row, "market_id", "condition_id", "token_id") for row, _pnl in segment_rows
        })
        segment_lcb = segment_stats["lower_confidence_bound"]
        segment_reviews.append(
            {
                "segment": segment,
                "row_count": len(segment_pnls),
                "unique_candidate_count": segment_candidate_count,
                "unique_market_count": segment_market_count,
                "mean_paper_pnl": round(segment_stats["mean_pnl"], 8) if segment_stats["mean_pnl"] is not None else None,
                "median_paper_pnl": round(segment_stats["median_pnl"], 8) if segment_stats["median_pnl"] is not None else None,
                "lower_confidence_bound": round(segment_lcb, 8) if segment_lcb is not None else None,
                "pnl_lcb_passed": bool(
                    len(segment_pnls) >= min_sample_count
                    and segment_stats["mean_pnl"] is not None
                    and segment_stats["mean_pnl"] > 0.0
                    and segment_stats["median_pnl"] is not None
                    and segment_stats["median_pnl"] >= 0.0
                    and segment_lcb is not None
                    and segment_lcb >= 0.0
                    and segment_candidate_count >= 2
                    and segment_market_count >= 2
                ),
            }
        )

    blockers: list[str] = []
    if not evidence_ready:
        blockers.append("bounded_paper_canary_evidence_missing")
    if len(pnls) < min_sample_count:
        blockers.append("paper_pnl_sample_count_below_minimum")
    if not pnls:
        blockers.append("paper_pnl_rows_missing")
    if markout_ready_count < len(rows) or not rows:
        blockers.append("paper_markout_window_missing")
    if mean_pnl is None or mean_pnl <= 0.0:
        blockers.append("paper_pnl_mean_nonpositive")
    if median_pnl is None or median_pnl < 0.0:
        blockers.append("paper_pnl_median_negative")
    if lower_confidence_bound is None or lower_confidence_bound < 0.0:
        blockers.append("paper_pnl_lcb_negative")
    if max_drawdown is None or max_drawdown > max_drawdown_allowed_usd:
        blockers.append("paper_drawdown_proxy_exceeds_cap")
    if not capacity_p10_supports_intended_size:
        blockers.append("capacity_p10_below_intended_size")
    if not capacity_review_passed:
        blockers.append("drawdown_capacity_divergence_review_missing")
    if candidate_domination_detected:
        blockers.append("paper_pnl_one_candidate_domination")
    elif candidate_concentration_detected:
        blockers.append("paper_pnl_candidate_concentration_too_high")
    if market_domination_detected:
        blockers.append("paper_pnl_one_market_domination")
    elif market_concentration_detected:
        blockers.append("paper_pnl_market_concentration_too_high")
    if outlier_dependency_detected:
        blockers.append("paper_pnl_outlier_dependency_detected")
    pnl_lcb_passed = bool(evidence_ready and pnls and not blockers)
    review_ready = bool(evidence_ready and pnls)
    markout_and_capacity_review_ready = bool(
        review_ready
        and len(pnls) >= min_sample_count
        and rows
        and markout_ready_count == len(rows)
        and capacity_review_passed
    )
    required_next_action = (
        "prepare_tiny_live_manifest_and_separate_funding_approval_without_runtime_authorization"
        if pnl_lcb_passed
        else (
            "collect_additional_fresh_paper_samples_until_lcb_passes"
            if markout_and_capacity_review_ready
            else "collect_markout_and_drawdown_capacity_evidence_before_lcb_pass"
        )
    )
    return {
        "version": 1,
        "schema_version": "paper_pnl_lcb_review_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "review_ready": review_ready,
        "pnl_lcb_passed": pnl_lcb_passed,
        "minimum_sample_count": min_sample_count,
        "row_count": len(pnls),
        "paper_pnl_sample_count": len(pnls),
        "markout_ready_count": markout_ready_count,
        "capacity_ready_count": capacity_ready_count,
        "capacity_p10_supports_intended_size": capacity_p10_supports_intended_size,
        "unique_candidate_count": unique_candidate_count,
        "unique_market_count": unique_market_count,
        "max_allowed_sample_concentration_share": max_allowed_sample_concentration_share,
        "top_candidate_sample_share": round(top_candidate_sample_share, 8) if top_candidate_sample_share is not None else None,
        "top_market_sample_share": round(top_market_sample_share, 8) if top_market_sample_share is not None else None,
        "candidate_concentration_detected": candidate_concentration_detected,
        "market_concentration_detected": market_concentration_detected,
        "mean_paper_pnl": round(mean_pnl, 8) if mean_pnl is not None else None,
        "median_paper_pnl": round(median_pnl, 8) if median_pnl is not None else None,
        "paper_pnl_stddev": round(stddev, 8) if stddev is not None else None,
        "lower_confidence_bound": round(lower_confidence_bound, 8) if lower_confidence_bound is not None else None,
        "max_drawdown_proxy": round(max_drawdown, 8) if max_drawdown is not None else None,
        "max_drawdown_allowed_usd": max_drawdown_allowed_usd,
        "capacity_divergence_review_passed": capacity_review_passed,
        "outlier_dependency_detected": outlier_dependency_detected,
        "candidate_domination_detected": candidate_domination_detected,
        "market_domination_detected": market_domination_detected,
        "segment_reviews": segment_reviews,
        "blockers": blockers,
        "required_next_action": required_next_action,
    }


def _build_paper_pnl_lcb_history_review_package(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    paper_canary_execution_history: list[Mapping[str, Any]],
    paper_markout_reprobe_history: list[Mapping[str, Any]],
) -> dict[str, Any]:
    reprobes_by_source = {
        str(payload.get("source_artifact") or ""): payload
        for payload in paper_markout_reprobe_history
        if isinstance(payload, Mapping) and payload.get("schema_version") == "paper_markout_reprobe_v1"
    }
    combined_rows: list[Mapping[str, Any]] = []
    seen_identities: set[str] = set()
    duplicate_identity_count = 0
    eligible_artifact_count = 0
    missing_reprobe_count = 0
    source_artifact_names: list[str] = []
    for paper_artifact in paper_canary_execution_history:
        if not isinstance(paper_artifact, Mapping):
            continue
        artifact_name = str(paper_artifact.get("_artifact_name") or "")
        if not artifact_name:
            continue
        reprobe_payload = reprobes_by_source.get(artifact_name)
        if reprobe_payload is None:
            missing_reprobe_count += 1
            continue
        evidence = _build_paper_canary_execution_evidence_package(
            paper_only_canary_authorization_package=paper_only_canary_authorization_package,
            paper_canary_execution_artifact=paper_artifact,
            markout_cycle_payload=reprobe_payload,
        )
        if evidence.get("bounded_paper_canary_evidence_ready") is not True:
            continue
        eligible_artifact_count += 1
        source_artifact_names.append(artifact_name)
        rows = evidence.get("rows", [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            identity = _paper_payload_identity(row)
            if identity and identity in seen_identities:
                duplicate_identity_count += 1
                continue
            if identity:
                seen_identities.add(identity)
            combined_rows.append(row)

    review = dict(
        _build_paper_pnl_lcb_review_package(
            paper_canary_execution_evidence_package={
                "bounded_paper_canary_evidence_ready": bool(combined_rows),
                "rows": combined_rows,
            }
        )
    )
    blockers = _string_list(review.get("blockers", []))
    mean_paper_pnl = _snapshot_finite_float(review.get("mean_paper_pnl"))
    persistent_negative = bool(
        _as_int(review, "paper_pnl_sample_count") >= 10
        and review.get("pnl_lcb_passed") is not True
        and mean_paper_pnl is not None
        and mean_paper_pnl <= 0.0
        and "paper_pnl_lcb_negative" in blockers
    )
    if persistent_negative:
        blockers = list(dict.fromkeys(blockers + ["paper_pnl_lcb_persistent_negative_across_fresh_samples"]))
        review["required_next_action"] = "repair_candidate_quality_before_more_paper_sampling"
    review.update(
        {
            "schema_version": "paper_pnl_lcb_history_review_v1",
            "source_paper_artifact_count": len(paper_canary_execution_history),
            "source_markout_reprobe_artifact_count": len(paper_markout_reprobe_history),
            "eligible_paper_artifact_count": eligible_artifact_count,
            "paper_artifacts_missing_reprobe_count": missing_reprobe_count,
            "deduped_duplicate_payload_identity_count": duplicate_identity_count,
            "source_artifacts": source_artifact_names,
            "persistent_negative_fresh_sample_evidence": persistent_negative,
            "blockers": blockers,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
            "runtime_policy_changed": False,
            "ready_to_load_funds": False,
            "ready_for_live_submit": False,
            "trading_ready": False,
        }
    )
    return review


def _build_paper_candidate_quality_repair_plan(
    paper_pnl_lcb_review_package: Mapping[str, Any],
) -> dict[str, Any]:
    blockers = _string_list(paper_pnl_lcb_review_package.get("blockers", []))
    persistent_negative = "paper_pnl_lcb_persistent_negative_across_fresh_samples" in blockers
    segment_reviews = paper_pnl_lcb_review_package.get("segment_reviews", [])
    if not isinstance(segment_reviews, list):
        segment_reviews = []

    segment_repair_rows: list[dict[str, Any]] = []
    negative_segment_quarantine_keys: set[str] = set()
    family_pnl_buckets: dict[str, set[str]] = {}
    negative_segment_count = 0
    non_positive_segment_count = 0
    positive_segment_count = 0
    for segment in segment_reviews:
        if not isinstance(segment, Mapping):
            continue
        mean_pnl = _snapshot_finite_float(segment.get("mean_paper_pnl"))
        family = _repair_family_from_segment(segment)
        if mean_pnl is None:
            repair_bucket = "segment_pnl_unavailable"
        elif mean_pnl < 0.0:
            negative_segment_count += 1
            non_positive_segment_count += 1
            repair_bucket = "negative_paper_pnl_segment"
            negative_segment_quarantine_keys.add(str(segment.get("segment") or "unknown"))
            if family:
                family_pnl_buckets.setdefault(family, set()).add("negative")
        elif mean_pnl == 0.0:
            non_positive_segment_count += 1
            repair_bucket = "flat_paper_pnl_segment"
            if family:
                family_pnl_buckets.setdefault(family, set()).add("flat")
        else:
            positive_segment_count += 1
            repair_bucket = "positive_paper_pnl_segment"
            if family:
                family_pnl_buckets.setdefault(family, set()).add("positive")
        required_repair = (
            "disable_or_recalibrate_segment_before_more_paper"
            if repair_bucket in {"negative_paper_pnl_segment", "flat_paper_pnl_segment"}
            else (
                "collect_segment_pnl_evidence_before_more_paper"
                if repair_bucket == "segment_pnl_unavailable"
                else "none"
            )
        )
        segment_repair_rows.append(
            {
                "segment": str(segment.get("segment") or "unknown"),
                "row_count": _as_int(segment, "row_count"),
                "unique_candidate_count": _as_int(segment, "unique_candidate_count"),
                "unique_market_count": _as_int(segment, "unique_market_count"),
                "mean_paper_pnl": mean_pnl,
                "median_paper_pnl": _snapshot_finite_float(segment.get("median_paper_pnl")),
                "lower_confidence_bound": _snapshot_finite_float(segment.get("lower_confidence_bound")),
                "pnl_lcb_passed": segment.get("pnl_lcb_passed") is True,
                "repair_bucket": repair_bucket,
                "required_repair": required_repair,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "runtime_policy_eligible": False,
            }
        )
    segment_repair_rows.sort(
        key=lambda row: (
            row["mean_paper_pnl"] is None,
            row["mean_paper_pnl"] if row["mean_paper_pnl"] is not None else 0.0,
            row["segment"],
        )
    )
    worst_segment_row = segment_repair_rows[0] if segment_repair_rows else {}
    negative_family_quarantine_keys = sorted(
        family
        for family, buckets in family_pnl_buckets.items()
        if "negative" in buckets and "positive" not in buckets
    )
    repair_required = bool(persistent_negative and non_positive_segment_count > 0)
    plan_blockers = list(blockers)
    if persistent_negative and negative_segment_count > 0:
        plan_blockers.append("negative_candidate_segments_detected")
    if persistent_negative and segment_repair_rows and positive_segment_count == 0:
        plan_blockers.append("all_paper_segments_non_positive")
    plan_blockers = list(dict.fromkeys(plan_blockers))
    status = (
        "blocked_persistent_negative_paper_pnl_requires_candidate_quality_repair"
        if repair_required
        else (
            "ready_for_next_paper_sampling"
            if paper_pnl_lcb_review_package.get("pnl_lcb_passed") is True
            else "blocked_paper_pnl_without_segment_repair_plan"
        )
    )
    required_next_action = (
        "repair_or_disable_negative_candidate_segments_before_more_paper_sampling"
        if repair_required
        else (
            "continue_to_tiny_live_prep_without_runtime_authorization"
            if paper_pnl_lcb_review_package.get("pnl_lcb_passed") is True
            else "collect_segment_level_paper_pnl_before_candidate_quality_repair"
        )
    )
    return {
        "version": 1,
        "schema_version": "paper_candidate_quality_repair_plan_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_to_load_funds": False,
        "ready_for_live_submit": False,
        "trading_ready": False,
        "candidate_quality_repair_required": repair_required,
        "status": status,
        "required_next_action": required_next_action,
        "paper_pnl_sample_count": _as_int(paper_pnl_lcb_review_package, "paper_pnl_sample_count"),
        "mean_paper_pnl": _snapshot_finite_float(paper_pnl_lcb_review_package.get("mean_paper_pnl")),
        "median_paper_pnl": _snapshot_finite_float(paper_pnl_lcb_review_package.get("median_paper_pnl")),
        "lower_confidence_bound": _snapshot_finite_float(
            paper_pnl_lcb_review_package.get("lower_confidence_bound")
        ),
        "negative_segment_count": negative_segment_count,
        "negative_family_count": len(negative_family_quarantine_keys),
        "non_positive_segment_count": non_positive_segment_count,
        "positive_segment_count": positive_segment_count,
        "worst_segment": worst_segment_row.get("segment"),
        "worst_segment_mean_paper_pnl": worst_segment_row.get("mean_paper_pnl"),
        "repair_actions": [
            "disable_or_penalize_negative_segments_in_offline_candidate_selection",
            "raise_or_recalibrate_candidate_quality_thresholds_before_next_paper_batch",
            "require_revalidated_strict_fv_and_positive_after_cost_evidence_before_resampling",
        ]
        if repair_required
        else [],
        "blockers": plan_blockers,
        "negative_segment_quarantine_keys": sorted(negative_segment_quarantine_keys),
        "negative_family_quarantine_keys": negative_family_quarantine_keys,
        "segment_repair_rows": segment_repair_rows[:20],
    }


def _valid_intended_order_size_usd(value: Any) -> float | None:
    size = _snapshot_finite_float(value)
    return size if size is not None and size > 0.0 else None



def _live_vs_shadow_divergence_telemetry(row: Mapping[str, Any]) -> dict[str, Any]:
    finite_fields = [
        "expected_limit_price",
        "shadow_expected_fill_price",
        "paper_simulated_fill_price",
        "spread_at_decision_bps",
        "spread_at_submit_bps",
        "quote_age_seconds",
        "slippage_delta_bps",
        "adverse_selection_delta_bps",
        "post_trade_markout_price",
    ]
    max_quote_age_seconds = 300.0
    missing: list[str] = []
    stale: list[str] = []
    finite_values: dict[str, float | None] = {}
    for field in finite_fields:
        value = _snapshot_finite_float(row.get(field))
        finite_values[field] = value
        if value is None:
            missing.append(field)
    quote_age_seconds = finite_values.get("quote_age_seconds")
    if quote_age_seconds is not None and (quote_age_seconds < 0.0 or quote_age_seconds > max_quote_age_seconds):
        stale.append("quote_age_seconds")
    if "live_observed_fill_price" not in row:
        missing.append("live_observed_fill_price")
    elif row.get("live_observed_fill_price") is not None and _snapshot_finite_float(row.get("live_observed_fill_price")) is None:
        missing.append("live_observed_fill_price")
    rejection_reason = row.get("rejection_reason")
    if rejection_reason is not None and not isinstance(rejection_reason, str):
        missing.append("rejection_reason")
    cancel_replace_status = row.get("cancel_replace_status")
    if not isinstance(cancel_replace_status, str) or not cancel_replace_status.strip():
        missing.append("cancel_replace_status")
    mode = row.get("live_vs_shadow_mode")
    if not isinstance(mode, str) or not mode.strip():
        missing.append("live_vs_shadow_mode")
    capacity_divergence_bps = _snapshot_finite_float(row.get("capacity_divergence_bps"))
    if capacity_divergence_bps is None or not (0.0 <= capacity_divergence_bps <= 1_000.0):
        missing.append("capacity_divergence_bps")
    return {
        "ready": not missing and not stale,
        "missing_fields": sorted(set(missing)),
        "stale_fields": sorted(set(stale)),
        "max_quote_age_seconds": max_quote_age_seconds,
        "mode": mode if isinstance(mode, str) and mode.strip() else None,
    }

def _tiny_live_candidate_from_paper_row(row: Mapping[str, Any], *, intended_order_size_usd: float | None) -> dict[str, Any]:
    telemetry = _live_vs_shadow_divergence_telemetry(row)
    candidate = {
        "candidate_key": str(row.get("candidate_key", "")),
        "segment": str(row.get("segment", "")),
        "token_id": str(row.get("token_id", "")),
        "side": str(row.get("side", "")),
        "limit_price": _snapshot_finite_float(row.get("limit_price")),
        "simulated_fill_price": _snapshot_finite_float(row.get("simulated_fill_price")),
        "markout_price": _snapshot_finite_float(row.get("markout_price")),
        "markout_window_seconds": _snapshot_finite_float(row.get("markout_window_seconds")),
        "notional_usd": _snapshot_finite_float(row.get("notional_usd")),
        "capacity_notional_p10": _reprobe_first_finite(row, "capacity_notional_p10", "max_safe_order_size"),
        "capacity_divergence_bps": _snapshot_finite_float(row.get("capacity_divergence_bps")),
        "expected_limit_price": _snapshot_finite_float(row.get("expected_limit_price")),
        "shadow_expected_fill_price": _snapshot_finite_float(row.get("shadow_expected_fill_price")),
        "paper_simulated_fill_price": _snapshot_finite_float(row.get("paper_simulated_fill_price")),
        "live_observed_fill_price": _snapshot_finite_float(row.get("live_observed_fill_price")),
        "spread_at_decision_bps": _snapshot_finite_float(row.get("spread_at_decision_bps")),
        "spread_at_submit_bps": _snapshot_finite_float(row.get("spread_at_submit_bps")),
        "quote_age_seconds": _snapshot_finite_float(row.get("quote_age_seconds")),
        "max_quote_age_seconds": telemetry["max_quote_age_seconds"],
        "slippage_delta_bps": _snapshot_finite_float(row.get("slippage_delta_bps")),
        "adverse_selection_delta_bps": _snapshot_finite_float(row.get("adverse_selection_delta_bps")),
        "rejection_reason": row.get("rejection_reason") if isinstance(row.get("rejection_reason"), str) else None,
        "cancel_replace_status": row.get("cancel_replace_status") if isinstance(row.get("cancel_replace_status"), str) else None,
        "post_trade_markout_price": _snapshot_finite_float(row.get("post_trade_markout_price")),
        "live_vs_shadow_mode": telemetry["mode"],
        "missing_live_vs_shadow_fields": telemetry["missing_fields"],
        "stale_live_vs_shadow_fields": telemetry["stale_fields"],
        "intended_order_size_usd": intended_order_size_usd,
        "advisory_only": True,
        "operator_review_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
    }
    candidate["capacity_p10_supports_intended_size"] = bool(
        intended_order_size_usd is not None
        and candidate["capacity_notional_p10"] is not None
        and candidate["capacity_notional_p10"] >= intended_order_size_usd
    )
    candidate["live_vs_shadow_divergence_ready"] = telemetry["ready"]
    candidate["markout_ready"] = _paper_markout_ready(row)
    return candidate


def _build_tiny_live_prep_manifest_package(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    paper_canary_execution_evidence_package: Mapping[str, Any],
    paper_pnl_lcb_review_package: Mapping[str, Any],
    explicit_operator_review_approval_recorded: bool = False,
    intended_order_size_usd: Any = 1.0,
) -> dict[str, Any]:
    canary_ready = paper_only_canary_authorization_package.get("paper_canary_authorization_package_ready") is True
    paper_evidence_ready = paper_canary_execution_evidence_package.get("bounded_paper_canary_evidence_ready") is True
    pnl_passed = paper_pnl_lcb_review_package.get("pnl_lcb_passed") is True
    size = _valid_intended_order_size_usd(intended_order_size_usd)
    blockers: list[str] = []
    if not canary_ready:
        blockers.append("paper_canary_authorization_package_not_ready")
    if not paper_evidence_ready:
        blockers.append("bounded_paper_canary_evidence_missing")
    if not pnl_passed:
        blockers.append("paper_pnl_lcb_drawdown_capacity_divergence_review_missing")
    if explicit_operator_review_approval_recorded is not True:
        blockers.append("explicit_operator_review_approval_marker_missing")
    if size is None:
        blockers.append("intended_order_size_invalid")

    rows = paper_canary_execution_evidence_package.get("rows", [])
    valid_rows = [row for row in rows if isinstance(rows, list) and isinstance(row, Mapping) and row.get("row_valid") is True]
    if not valid_rows:
        blockers.append("tiny_live_candidate_missing")
    selected_rows = valid_rows[:1]
    rejected_candidate_count = max(len(valid_rows) - len(selected_rows), 0)
    candidates = [
        _tiny_live_candidate_from_paper_row(row, intended_order_size_usd=size)
        for row in selected_rows
    ]
    live_vs_shadow_divergence_ready_count = sum(1 for candidate in candidates if candidate.get("live_vs_shadow_divergence_ready") is True)
    stale_live_vs_shadow_count = sum(1 for candidate in candidates if candidate.get("stale_live_vs_shadow_fields"))
    live_vs_shadow_missing_field_counts: dict[str, int] = {}
    live_vs_shadow_stale_field_counts: dict[str, int] = {}
    live_vs_shadow_ready_candidate_keys: list[str] = []
    for candidate in candidates:
        if candidate.get("live_vs_shadow_divergence_ready") is True:
            live_vs_shadow_ready_candidate_keys.append(str(candidate.get("candidate_key") or ""))
        for field in _string_list(candidate.get("missing_live_vs_shadow_fields", [])):
            live_vs_shadow_missing_field_counts[field] = live_vs_shadow_missing_field_counts.get(field, 0) + 1
        for field in _string_list(candidate.get("stale_live_vs_shadow_fields", [])):
            live_vs_shadow_stale_field_counts[field] = live_vs_shadow_stale_field_counts.get(field, 0) + 1
    if live_vs_shadow_missing_field_counts:
        telemetry_required_next_action = "repair_missing_live_vs_shadow_telemetry_fields_before_operator_review"
    elif live_vs_shadow_stale_field_counts:
        telemetry_required_next_action = "refresh_stale_live_vs_shadow_quote_or_book_evidence_before_operator_review"
    elif candidates and live_vs_shadow_divergence_ready_count == len(candidates):
        telemetry_required_next_action = "live_vs_shadow_telemetry_complete_continue_manifest_review"
    else:
        telemetry_required_next_action = "collect_live_vs_shadow_telemetry_before_operator_review"
    max_quote_age_seconds = 300.0
    if size is not None and candidates:
        if not candidates[0].get("capacity_p10_supports_intended_size"):
            blockers.append("capacity_p10_below_intended_size")
        if candidates[0].get("stale_live_vs_shadow_fields"):
            blockers.append("quote_or_book_evidence_stale")
        if not candidates[0].get("live_vs_shadow_divergence_ready"):
            blockers.append("live_vs_shadow_divergence_telemetry_missing")
        if not candidates[0].get("markout_ready"):
            blockers.append("paper_markout_window_missing")
    operator_ready = bool(canary_ready and paper_evidence_ready and pnl_passed and explicit_operator_review_approval_recorded is True and size is not None and candidates and not blockers)
    return {
        "version": 1,
        "schema_version": "tiny_live_prep_manifest_v1",
        "advisory_only": True,
        "operator_review_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "readiness_signal_is_authorization": False,
        "operator_review_manifest_ready": operator_ready,
        "ready_for_live_submit": False,
        "intended_order_size_usd": size,
        "candidate_count": len(candidates),
        "max_candidate_count": 1,
        "live_vs_shadow_divergence_ready_count": live_vs_shadow_divergence_ready_count,
        "live_vs_shadow_missing_field_counts": dict(sorted(live_vs_shadow_missing_field_counts.items())),
        "live_vs_shadow_stale_field_counts": dict(sorted(live_vs_shadow_stale_field_counts.items())),
        "live_vs_shadow_ready_candidate_keys": live_vs_shadow_ready_candidate_keys,
        "telemetry_required_next_action": telemetry_required_next_action,
        "stale_live_vs_shadow_count": stale_live_vs_shadow_count,
        "max_quote_age_seconds": max_quote_age_seconds,
        "rejected_candidate_count": rejected_candidate_count,
        "source_evidence": {
            "paper_canary_authorization_package_ready": canary_ready,
            "bounded_paper_canary_evidence_ready": paper_evidence_ready,
            "paper_pnl_lcb_passed": pnl_passed,
            "explicit_operator_review_approval_recorded": explicit_operator_review_approval_recorded is True,
        },
        "approval_contract": {
            "operator_review_marker_is_not_live_submit_approval": True,
            "requires_separate_user_funding_approval": True,
            "requires_separate_live_submit_approval": True,
            "credentials_or_signer_changes_allowed": False,
            "runtime_policy_change_allowed": False,
        },
        "non_goals": [
            "no_credentials_or_signer_changes",
            "no_submit_cancel_replace",
            "no_runtime_policy_change",
            "no_deployment_or_bankroll_change",
            "no_live_environment_change",
        ],
        "stop_conditions": [
            "unexpected_submit_count_nonzero",
            "live_vs_shadow_divergence_detected",
            "quote_or_book_evidence_stale",
            "capacity_p10_below_intended_size",
            "kill_switch_or_runtime_guard_trip",
        ],
        "blockers": blockers,
        "required_next_action": "await_separate_funding_and_live_submit_approval_without_runtime_authorization"
        if operator_ready
        else "repair_tiny_live_prep_manifest_inputs_before_funding_review",
        "candidates": candidates,
    }



def _valid_funding_amount_usd(value: Any) -> float | None:
    amount = _snapshot_finite_float(value)
    return amount if amount is not None and amount > 0.0 else None


def _build_funding_approval_boundary_package(
    *,
    capital_prefunding_readiness_package: Mapping[str, Any],
    tiny_live_prep_manifest_package: Mapping[str, Any],
    explicit_user_funding_approval_recorded: bool = False,
    approved_funding_amount_usd: Any = None,
    max_approval_amount_usd: Any = 5.0,
) -> dict[str, Any]:
    tiny_ready = tiny_live_prep_manifest_package.get("operator_review_manifest_ready") is True
    prefunding_source = capital_prefunding_readiness_package.get("source_evidence", {})
    prefunding_sources_ready = bool(
        isinstance(prefunding_source, Mapping)
        and prefunding_source.get("paper_canary_authorization_package_ready") is True
        and prefunding_source.get("bounded_paper_canary_evidence_ready") is True
        and prefunding_source.get("paper_pnl_lcb_passed") is True
        and prefunding_source.get("tiny_live_prep_manifest_ready") is True
    )
    amount = _valid_funding_amount_usd(approved_funding_amount_usd)
    cap = _valid_funding_amount_usd(max_approval_amount_usd)
    blockers: list[str] = []
    if not prefunding_sources_ready:
        blockers.append("capital_prefunding_evidence_chain_not_ready")
    if not tiny_ready:
        blockers.append("tiny_live_prep_manifest_not_ready")
    if explicit_user_funding_approval_recorded is not True:
        blockers.append("explicit_user_funding_approval_missing")
    if amount is None:
        blockers.append("approved_funding_amount_invalid")
    if cap is None:
        blockers.append("max_approval_amount_invalid")
    if amount is not None and cap is not None and amount > cap:
        blockers.append("approved_funding_amount_exceeds_cap")
    source_flags = [
        capital_prefunding_readiness_package.get("paper_execution_authorized"),
        capital_prefunding_readiness_package.get("live_execution_authorized"),
        capital_prefunding_readiness_package.get("runtime_policy_eligible"),
        capital_prefunding_readiness_package.get("runtime_policy_changed"),
        tiny_live_prep_manifest_package.get("paper_execution_authorized"),
        tiny_live_prep_manifest_package.get("live_execution_authorized"),
        tiny_live_prep_manifest_package.get("runtime_policy_eligible"),
        tiny_live_prep_manifest_package.get("runtime_policy_changed"),
        tiny_live_prep_manifest_package.get("ready_for_live_submit"),
    ]
    if any(flag is True for flag in source_flags):
        blockers.append("source_authorization_flags_nonzero")
    boundary_ready = bool(
        prefunding_sources_ready
        and tiny_ready
        and explicit_user_funding_approval_recorded is True
        and amount is not None
        and cap is not None
        and amount <= cap
        and not blockers
    )
    return {
        "version": 1,
        "schema_version": "funding_approval_boundary_v1",
        "advisory_only": True,
        "operator_review_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "readiness_signal_is_authorization": False,
        "funding_approval_boundary_ready": boundary_ready,
        "explicit_user_funding_approval_recorded": explicit_user_funding_approval_recorded is True,
        "approved_funding_amount_usd": amount,
        "max_approval_amount_usd": cap,
        "ready_to_load_funds": False,
        "capital_deposit_recommended": False,
        "funding_action_authorized": False,
        "funding_action_executed": False,
        "ready_for_live_submit": False,
        "source_evidence": {
            "capital_prefunding_evidence_chain_ready": prefunding_sources_ready,
            "tiny_live_prep_manifest_ready": tiny_ready,
            "explicit_user_funding_approval_recorded": explicit_user_funding_approval_recorded is True,
        },
        "approval_contract": {
            "approval_record_is_not_transfer_execution": True,
            "requires_manual_funding_transfer_outside_agent": True,
            "requires_separate_live_submit_approval": True,
            "wallet_or_funder_changes_allowed": False,
            "credentials_or_signer_changes_allowed": False,
            "runtime_policy_change_allowed": False,
        },
        "blockers": blockers,
        "required_next_action": "manual_funding_transfer_outside_agent_then_separate_live_submit_approval"
        if boundary_ready
        else "record_explicit_funding_approval_after_prefunding_chain_ready",
    }



def _build_live_submit_approval_boundary_package(
    *,
    funding_approval_boundary_package: Mapping[str, Any],
    capital_prefunding_readiness_package: Mapping[str, Any],
    tiny_live_prep_manifest_package: Mapping[str, Any],
    explicit_live_submit_approval_recorded: bool = False,
    manual_funding_transfer_confirmed: bool = False,
    observed_funded_balance_usd: Any = None,
    max_live_order_notional_usd: Any = 1.0,
) -> dict[str, Any]:
    funding_boundary_ready = funding_approval_boundary_package.get("funding_approval_boundary_ready") is True
    tiny_ready = tiny_live_prep_manifest_package.get("operator_review_manifest_ready") is True
    capital_source = capital_prefunding_readiness_package.get("source_evidence", {})
    capital_chain_ready = bool(
        isinstance(capital_source, Mapping)
        and capital_source.get("paper_canary_authorization_package_ready") is True
        and capital_source.get("bounded_paper_canary_evidence_ready") is True
        and capital_source.get("paper_pnl_lcb_passed") is True
        and capital_source.get("tiny_live_prep_manifest_ready") is True
    )
    approved_funding_amount_usd = _valid_funding_amount_usd(
        funding_approval_boundary_package.get("approved_funding_amount_usd")
    )
    balance = _valid_funding_amount_usd(observed_funded_balance_usd)
    max_notional = _valid_funding_amount_usd(max_live_order_notional_usd)
    blockers: list[str] = []
    if not funding_boundary_ready:
        blockers.append("funding_approval_boundary_not_ready")
    if not capital_chain_ready:
        blockers.append("capital_prefunding_evidence_chain_not_ready")
    if not tiny_ready:
        blockers.append("tiny_live_prep_manifest_not_ready")
    if explicit_live_submit_approval_recorded is not True:
        blockers.append("explicit_live_submit_approval_missing")
    if manual_funding_transfer_confirmed is not True:
        blockers.append("manual_funding_transfer_confirmation_missing")
    if balance is None:
        blockers.append("observed_funded_balance_invalid")
    if max_notional is None:
        blockers.append("max_live_order_notional_invalid")
    if balance is not None and approved_funding_amount_usd is not None and balance < approved_funding_amount_usd:
        blockers.append("observed_funded_balance_below_approved_amount")
    if max_notional is not None and approved_funding_amount_usd is not None and max_notional > approved_funding_amount_usd:
        blockers.append("max_live_order_notional_exceeds_approved_funding")
    if max_notional is not None and balance is not None and max_notional > balance:
        blockers.append("max_live_order_notional_exceeds_observed_balance")
    source_flags = [
        funding_approval_boundary_package.get("paper_execution_authorized"),
        funding_approval_boundary_package.get("live_execution_authorized"),
        funding_approval_boundary_package.get("runtime_policy_eligible"),
        funding_approval_boundary_package.get("runtime_policy_changed"),
        funding_approval_boundary_package.get("ready_for_live_submit"),
        funding_approval_boundary_package.get("funding_action_authorized"),
        funding_approval_boundary_package.get("funding_action_executed"),
        capital_prefunding_readiness_package.get("paper_execution_authorized"),
        capital_prefunding_readiness_package.get("live_execution_authorized"),
        capital_prefunding_readiness_package.get("runtime_policy_eligible"),
        capital_prefunding_readiness_package.get("runtime_policy_changed"),
        capital_prefunding_readiness_package.get("ready_to_load_funds"),
        capital_prefunding_readiness_package.get("funding_action_authorized"),
        capital_prefunding_readiness_package.get("funding_action_executed"),
        tiny_live_prep_manifest_package.get("paper_execution_authorized"),
        tiny_live_prep_manifest_package.get("live_execution_authorized"),
        tiny_live_prep_manifest_package.get("runtime_policy_eligible"),
        tiny_live_prep_manifest_package.get("runtime_policy_changed"),
        tiny_live_prep_manifest_package.get("ready_for_live_submit"),
    ]
    if any(flag is True for flag in source_flags):
        blockers.append("source_authorization_flags_nonzero")
    boundary_ready = bool(
        funding_boundary_ready
        and capital_chain_ready
        and tiny_ready
        and explicit_live_submit_approval_recorded is True
        and manual_funding_transfer_confirmed is True
        and balance is not None
        and max_notional is not None
        and not blockers
    )
    return {
        "version": 1,
        "schema_version": "live_submit_approval_boundary_v1",
        "advisory_only": True,
        "operator_review_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "readiness_signal_is_authorization": False,
        "live_submit_approval_boundary_ready": boundary_ready,
        "explicit_live_submit_approval_recorded": explicit_live_submit_approval_recorded is True,
        "manual_funding_transfer_confirmed": manual_funding_transfer_confirmed is True,
        "approved_funding_amount_usd": approved_funding_amount_usd,
        "observed_funded_balance_usd": balance,
        "max_live_order_notional_usd": max_notional,
        "ready_for_live_submit": False,
        "submit_action_authorized": False,
        "submit_action_executed": False,
        "cancel_replace_authorized": False,
        "source_evidence": {
            "funding_approval_boundary_ready": funding_boundary_ready,
            "capital_prefunding_evidence_chain_ready": capital_chain_ready,
            "tiny_live_prep_manifest_ready": tiny_ready,
            "explicit_live_submit_approval_recorded": explicit_live_submit_approval_recorded is True,
            "manual_funding_transfer_confirmed": manual_funding_transfer_confirmed is True,
        },
        "approval_contract": {
            "approval_record_is_not_submit_execution": True,
            "requires_separate_runtime_policy_pr": True,
            "requires_separate_operator_deploy_window": True,
            "submit_cancel_replace_allowed": False,
            "credentials_or_signer_changes_allowed": False,
            "runtime_policy_change_allowed": False,
        },
        "safe_env_requirements": {
            "AI_SCREENER_LIVE_ENABLED": "false",
            "AI_SCREENER_KILL_SWITCH": "true",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
        },
        "stop_conditions": [
            "unexpected_submit_count_nonzero",
            "kill_switch_or_runtime_guard_trip",
            "runtime_policy_change_detected",
            "funded_balance_below_approved_amount",
            "manual_operator_abort",
        ],
        "blockers": blockers,
        "required_next_action": "open_separate_runtime_policy_pr_and_operator_deploy_window"
        if boundary_ready
        else "record_distinct_live_submit_approval_after_manual_funding_confirmation",
    }

def _build_capital_prefunding_readiness_package(
    *,
    paper_only_canary_authorization_package: Mapping[str, Any],
    trading_readiness_blocker_burndown: Mapping[str, Any],
    paper_canary_execution_evidence_package: Mapping[str, Any] | None = None,
    paper_pnl_lcb_review_package: Mapping[str, Any] | None = None,
    tiny_live_prep_manifest_package: Mapping[str, Any] | None = None,
    funding_approval_boundary_package: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    positive_count = _as_int(paper_only_canary_authorization_package, "positive_expectation_candidate_count")
    minimum_count = max(
        _as_int(paper_only_canary_authorization_package, "minimum_positive_expectation_candidate_count"),
        2,
    )
    paper_plan_count = _as_int(paper_only_canary_authorization_package, "paper_canary_plan_ready_count")
    canary_ready = bool(
        paper_only_canary_authorization_package.get("paper_canary_authorization_package_ready") is True
        and paper_plan_count >= minimum_count
        and positive_count >= minimum_count
        and _as_int(paper_only_canary_authorization_package, "paper_authorized_count") == 0
        and _as_int(paper_only_canary_authorization_package, "live_authorized_count") == 0
        and _as_int(paper_only_canary_authorization_package, "runtime_policy_eligible_count") == 0
    )
    paper_evidence = paper_canary_execution_evidence_package or {}
    explicit_paper_authorization_recorded = paper_evidence.get("paper_canary_execution_attempted") is True
    bounded_paper_canary_evidence_ready = paper_evidence.get("bounded_paper_canary_evidence_ready") is True
    paper_pnl_lcb = paper_pnl_lcb_review_package or {}
    paper_pnl_lcb_passed = paper_pnl_lcb.get("pnl_lcb_passed") is True
    tiny_live_manifest = tiny_live_prep_manifest_package or {}
    tiny_live_manifest_ready = tiny_live_manifest.get("operator_review_manifest_ready") is True
    funding_boundary = funding_approval_boundary_package or {}
    funding_boundary_ready = funding_boundary.get("funding_approval_boundary_ready") is True
    approved_funding_amount_usd = _snapshot_finite_float(funding_boundary.get("approved_funding_amount_usd"))
    blockers = [] if canary_ready else ["paper_canary_authorization_package_not_ready"]
    if not explicit_paper_authorization_recorded:
        blockers.append("explicit_paper_authorization_missing")
    if not bounded_paper_canary_evidence_ready:
        blockers.append("bounded_paper_canary_evidence_missing")
    if not paper_pnl_lcb_passed:
        blockers.append("paper_pnl_lcb_drawdown_capacity_divergence_review_missing")
    if not tiny_live_manifest_ready:
        blockers.append("tiny_live_prep_manifest_missing")
    if funding_boundary_ready:
        blockers.append("manual_funding_transfer_outside_agent_required")
    else:
        blockers.append("explicit_funding_approval_missing")
    required_next_action = (
        "repair_paper_canary_authorization_package_before_any_funding"
        if not canary_ready
        else (
            "do_not_load_funds_yet__authorize_and_run_bounded_paper_canary_first"
            if not explicit_paper_authorization_recorded
            else (
                "materialize_executable_paper_order_payloads_before_canary_rerun"
                if not bounded_paper_canary_evidence_ready
                else (
                    "review_paper_pnl_lcb_drawdown_capacity_divergence_before_funding"
                    if not paper_pnl_lcb_passed
                    else (
                        "prepare_tiny_live_manifest_before_separate_funding_approval"
                        if not tiny_live_manifest_ready
                        else (
                            "manual_funding_transfer_outside_agent_then_separate_live_submit_approval"
                            if funding_boundary_ready
                            else "await_separate_explicit_funding_approval_without_runtime_authorization"
                        )
                    )
                )
            )
        )
    )
    return {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "readiness_signal_is_authorization": False,
        "pre_funding_review_package_ready": canary_ready,
        "ready_to_load_funds": False,
        "capital_deposit_recommended": False,
        "max_recommended_funding_usd": 0.0,
        "required_current_balance_usd": 0.0,
        "source_evidence": {
            "paper_canary_authorization_package_ready": paper_only_canary_authorization_package.get(
                "paper_canary_authorization_package_ready"
            )
            is True,
            "paper_canary_plan_ready_count": paper_plan_count,
            "positive_expectation_candidate_count": positive_count,
            "minimum_positive_expectation_candidate_count": minimum_count,
            "candidate_count": _as_int(paper_only_canary_authorization_package, "candidate_count"),
            "explicit_paper_authorization_recorded": explicit_paper_authorization_recorded,
            "bounded_paper_canary_evidence_ready": bounded_paper_canary_evidence_ready,
            "paper_pnl_lcb_passed": paper_pnl_lcb_passed,
            "paper_pnl_lcb_blockers": list(paper_pnl_lcb.get("blockers", []))
            if isinstance(paper_pnl_lcb.get("blockers", []), list)
            else [],
            "tiny_live_prep_manifest_ready": tiny_live_manifest_ready,
            "tiny_live_prep_manifest_blockers": list(tiny_live_manifest.get("blockers", []))
            if isinstance(tiny_live_manifest.get("blockers", []), list)
            else [],
            "funding_approval_boundary_ready": funding_boundary_ready,
            "approved_funding_amount_usd": approved_funding_amount_usd,
            "funding_approval_boundary_blockers": list(funding_boundary.get("blockers", []))
            if isinstance(funding_boundary.get("blockers", []), list)
            else [],
            "paper_canary_execution_blockers": list(paper_evidence.get("blockers", []))
            if isinstance(paper_evidence.get("blockers", []), list)
            else [],
        },
        "funding_action_authorized": False,
        "funding_action_executed": False,
        "capital_loading_contract": {
            "funding_before_paper_canary_passes_allowed": False,
            "funding_before_tiny_live_prep_review_allowed": False,
            "requires_separate_user_funding_approval": not funding_boundary_ready,
            "requires_manual_funding_transfer_outside_agent": True,
            "wallet_or_funder_changes_allowed": False,
            "credentials_or_signer_changes_allowed": False,
            "runtime_policy_change_allowed": False,
        },
        "safe_env_requirements": {
            "AI_SCREENER_LIVE_ENABLED": "false",
            "AI_SCREENER_KILL_SWITCH": "true",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
        },
        "pre_funding_checklist": [
            "paper_canary_authorization_package_ready_with_5_plus_candidates",
            "bounded_paper_canary_completed_and_reviewed",
            "paper_pnl_lcb_drawdown_capacity_divergence_review_passed",
            "tiny_live_prep_manifest_has_kill_switch_dry_run_and_zero_live_flags",
            "separate_explicit_user_funding_approval_recorded",
        ],
        "blockers": blockers,
        "required_next_action": required_next_action,
        "upstream_burndown_next_blocker_id": str(trading_readiness_blocker_burndown.get("next_blocker_id", "")),
    }


def _build_trading_readiness_blocker_burndown(
    *,
    strict_fv_gate: Mapping[str, Any],
    manual_paper_review_authorization_boundary: Mapping[str, Any],
    positive_after_cost_edge_verification_report: Mapping[str, Any],
    strict_fv_promotion_candidate_verification: Mapping[str, Any] | None = None,
    paper_only_canary_authorization_package: Mapping[str, Any] | None = None,
    paper_canary_execution_evidence_package: Mapping[str, Any] | None = None,
    paper_pnl_lcb_review_package: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    strict_gate_ready = strict_fv_gate.get("ready") is True
    promotion_candidate_verification = strict_fv_promotion_candidate_verification or {}
    paper_canary_package = paper_only_canary_authorization_package or {}
    paper_execution_evidence = paper_canary_execution_evidence_package or {}
    paper_pnl_review = paper_pnl_lcb_review_package or {}
    paper_attempted = paper_execution_evidence.get("paper_canary_execution_attempted") is True
    paper_evidence_ready = paper_execution_evidence.get("bounded_paper_canary_evidence_ready") is True
    paper_pnl_lcb_passed = paper_pnl_review.get("pnl_lcb_passed") is True
    paper_pnl_review_ready = paper_pnl_review.get("review_ready") is True
    paper_pnl_blockers = (
        list(paper_pnl_review.get("blockers", []))
        if isinstance(paper_pnl_review.get("blockers", []), list)
        else []
    )
    paper_pnl_blocker_id = (
        "paper_pnl_lcb_persistent_negative_across_fresh_samples"
        if paper_pnl_review_ready and "paper_pnl_lcb_persistent_negative_across_fresh_samples" in paper_pnl_blockers
        else (
            "paper_pnl_lcb_negative"
            if paper_pnl_review_ready and "paper_pnl_lcb_negative" in paper_pnl_blockers
            else "paper_pnl_lcb_review_missing"
        )
    )
    paper_execution_blockers = (
        list(paper_execution_evidence.get("blockers", []))
        if isinstance(paper_execution_evidence.get("blockers", []), list)
        else []
    )
    positive_evidence = {
        "fresh_quote_candidate_count": _as_int(strict_fv_gate, "fresh_quote_candidate_count"),
        "fill_capacity_ready_count": _as_int(strict_fv_gate, "fill_capacity_ready_count"),
        "shadow_acceptance_frontier_count": _as_int(strict_fv_gate, "shadow_acceptance_frontier_count"),
        "manual_review_boundary_ready_count": _as_int(
            manual_paper_review_authorization_boundary, "manual_review_boundary_ready_count"
        ),
        "positive_after_cost_edge_verified_count": _as_int(
            positive_after_cost_edge_verification_report, "positive_after_cost_edge_verified_count"
        ),
        "strict_fv_promotion_candidate_count": _as_int(
            promotion_candidate_verification, "promotion_candidate_count"
        ),
        "paper_canary_plan_ready_count": _as_int(paper_canary_package, "paper_canary_plan_ready_count"),
    }
    strict_blocker_counts = _as_dict(strict_fv_gate, "blocker_counts")
    blockers = [
        {
            "id": "strict_scorecard_acceptance_zero",
            "status": "cleared" if _as_int(strict_fv_gate, "accepted_segment_count") > 0 else "blocked",
            "evidence": {
                "accepted_segment_count": _as_int(strict_fv_gate, "accepted_segment_count"),
                "shadow_acceptance_frontier_count": _as_int(strict_fv_gate, "shadow_acceptance_frontier_count"),
                "blocker_counts": dict(strict_blocker_counts),
                "strict_fv_promotion_candidate_count": _as_int(
                    promotion_candidate_verification, "promotion_candidate_count"
                ),
                "accepted_scorecard_materialized_count": _as_int(
                    promotion_candidate_verification, "accepted_scorecard_materialized_count"
                ),
            },
            "fix_path": "materialize_current_shadow_frontier_strict_scorecard_acceptance_offline",
            "acceptance_gate": "accepted_segment_count_above_zero_with_fail_closed_rows",
        },
        {
            "id": "strict_fv_ready_zero",
            "status": "cleared" if _as_int(strict_fv_gate, "strict_fv_ready_count") > 0 else "blocked",
            "evidence": {"strict_fv_ready_count": _as_int(strict_fv_gate, "strict_fv_ready_count")},
            "fix_path": "verify_strict_fv_ready_manifest_records_against_accepted_scorecards",
            "acceptance_gate": "strict_fv_ready_count_above_zero_with_runtime_policy_false",
        },
        {
            "id": "strict_gate_fv_edge_counts_zero",
            "status": "cleared"
            if _as_int(strict_fv_gate, "fair_value_available_count") > 0
            and _as_int(strict_fv_gate, "after_cost_edge_available_count") > 0
            and _as_int(strict_fv_gate, "positive_after_cost_edge_count") > 0
            else "blocked",
            "evidence": {
                "fair_value_available_count": _as_int(strict_fv_gate, "fair_value_available_count"),
                "after_cost_edge_available_count": _as_int(strict_fv_gate, "after_cost_edge_available_count"),
                "positive_after_cost_edge_count": _as_int(strict_fv_gate, "positive_after_cost_edge_count"),
            },
            "fix_path": "promote_verified_strict_fv_after_cost_edge_rows_into_strict_gate_fail_closed",
            "acceptance_gate": "fv_and_positive_after_cost_edge_counts_above_zero_with_paper_live_false",
        },
        {
            "id": "paper_execution_not_authorized",
            "status": "cleared" if paper_attempted else "blocked",
            "evidence": {
                "manual_review_boundary_ready_count": _as_int(
                    manual_paper_review_authorization_boundary, "manual_review_boundary_ready_count"
                ),
                "paper_canary_plan_ready_count": _as_int(paper_canary_package, "paper_canary_plan_ready_count"),
                "paper_authorized_count": _as_int(manual_paper_review_authorization_boundary, "paper_authorized_count"),
                "explicit_paper_authorization_recorded": paper_attempted,
                "paper_execution_authorized": False,
            },
            "fix_path": "await_explicit_user_paper_authorization_for_bounded_canary"
            if _as_int(paper_canary_package, "paper_canary_plan_ready_count") > 0
            else "create_separate_paper_only_canary_authorization_package_with_caps_runbook_and_audit",
            "acceptance_gate": "explicit_paper_only_authorization_with_live_false",
        },
        {
            "id": "paper_canary_evidence_missing",
            "status": "cleared" if paper_evidence_ready else "blocked",
            "evidence": {
                "paper_canary_artifact_present": paper_attempted,
                "bounded_paper_canary_evidence_ready": paper_evidence_ready,
                "row_count": _as_int(paper_execution_evidence, "row_count"),
                "submitted_order_count": _as_int(paper_execution_evidence, "submitted_order_count"),
                "live_submit_attempts": _as_int(paper_execution_evidence, "live_submit_attempts"),
                "executions_submitted": _as_int(paper_execution_evidence, "executions_submitted"),
                "blockers": paper_execution_blockers,
            },
            "fix_path": str(
                paper_execution_evidence.get(
                    "required_next_action", "run_bounded_paper_canary_and_record_fill_slippage_pnl_decision_journal_evidence"
                )
            ),
            "acceptance_gate": "paper_canary_evidence_passes_stop_continue_review",
        },
        {
            "id": paper_pnl_blocker_id,
            "status": "cleared" if paper_pnl_lcb_passed else "blocked",
            "evidence": {
                "pnl_lcb_passed": paper_pnl_lcb_passed,
                "review_ready": paper_pnl_review_ready,
                "row_count": _as_int(paper_pnl_review, "row_count"),
                "paper_pnl_sample_count": _as_int(paper_pnl_review, "paper_pnl_sample_count"),
                "markout_ready_count": _as_int(paper_pnl_review, "markout_ready_count"),
                "capacity_ready_count": _as_int(paper_pnl_review, "capacity_ready_count"),
                "blockers": paper_pnl_blockers,
            },
            "fix_path": str(
                paper_pnl_review.get(
                    "required_next_action", "collect_markout_and_drawdown_capacity_evidence_before_lcb_pass"
                )
            ),
            "acceptance_gate": "paper_pnl_lcb_drawdown_capacity_divergence_review_passed",
        },
        {
            "id": "live_runtime_not_authorized",
            "status": "blocked",
            "evidence": {
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "live_execution_authorized": False,
            },
            "fix_path": "prepare_tiny_live_canary_preflight_with_clob_probe_caps_inventory_checks_and_kill_switch",
            "acceptance_gate": "explicit_tiny_live_authorization_after_paper_evidence_and_preflight_pass",
        },
    ]
    next_blocker = next((blocker for blocker in blockers if blocker["status"] != "cleared"), blockers[-1])
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "readiness_signal_is_authorization": False,
        "strict_fv_gate_ready": bool(strict_gate_ready),
        "blocker_count": len(blockers),
        "next_blocker_id": str(next_blocker["id"]),
        "required_next_action": str(next_blocker["fix_path"]),
        "positive_current_evidence": positive_evidence,
        "blockers": blockers,
    }


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if isinstance(item, str) and item]


def _build_money_extraction_blocker_plan(
    *,
    trading_readiness_blocker_burndown: Mapping[str, Any],
    paper_pnl_lcb_review_package: Mapping[str, Any],
    fresh_paper_sample_expansion_diagnostics: Mapping[str, Any] | None = None,
    fresh_payload_candidate_expansion_plan: Mapping[str, Any] | None = None,
    paper_candidate_quality_repair_plan: Mapping[str, Any] | None = None,
    post_quarantine_candidate_pool_repair_package: Mapping[str, Any] | None = None,
    non_quarantined_family_offline_recalibration_package: Mapping[str, Any] | None = None,
    non_quarantined_family_offline_recalibration_experiment_results_package: Mapping[str, Any] | None = None,
    non_quarantined_recalibration_residual_gap_repair_package: Mapping[str, Any] | None = None,
    non_quarantined_residual_gap_repair_proof_disproof_package: Mapping[str, Any] | None = None,
    kill_or_alternate_family_discovery_decision_package: Mapping[str, Any] | None = None,
    bounded_alternate_family_discovery_experiment_package: Mapping[str, Any] | None = None,
    bounded_prediction_market_alpha_map_generation_package: Mapping[str, Any] | None = None,
    same_venue_reprobe_strict_fv_notional_spread_repair_package: Mapping[str, Any] | None = None,
    constraint_graph_resolution_source_provenance_repair_package: Mapping[str, Any] | None = None,
    prediction_market_alpha_family_expansion_package: Mapping[str, Any] | None = None,
    cross_venue_alpha_family_repair_package: Mapping[str, Any] | None = None,
    broad_same_venue_reprobe: Mapping[str, Any],
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    tiny_live_prep_manifest_package: Mapping[str, Any],
    capital_prefunding_readiness_package: Mapping[str, Any],
) -> dict[str, Any]:
    paper_pnl_passed = paper_pnl_lcb_review_package.get("pnl_lcb_passed") is True
    paper_pnl_blockers = _string_list(paper_pnl_lcb_review_package.get("blockers", []))
    fresh_sample_diagnostics = (
        fresh_paper_sample_expansion_diagnostics if isinstance(fresh_paper_sample_expansion_diagnostics, Mapping) else {}
    )
    fresh_payload_expansion = (
        fresh_payload_candidate_expansion_plan if isinstance(fresh_payload_candidate_expansion_plan, Mapping) else {}
    )
    fresh_sample_action = str(fresh_sample_diagnostics.get("required_next_action") or "")
    fresh_payload_action = str(fresh_payload_expansion.get("required_next_action") or "")
    candidate_quality_repair = (
        paper_candidate_quality_repair_plan if isinstance(paper_candidate_quality_repair_plan, Mapping) else {}
    )
    post_quarantine_pool_repair = (
        post_quarantine_candidate_pool_repair_package
        if isinstance(post_quarantine_candidate_pool_repair_package, Mapping)
        else {}
    )
    post_quarantine_pool_action = str(post_quarantine_pool_repair.get("required_next_action") or "")
    post_quarantine_pool_active = post_quarantine_pool_repair.get("quarantine_created_pool_shortfall") is True
    non_quarantined_recalibration = (
        non_quarantined_family_offline_recalibration_package
        if isinstance(non_quarantined_family_offline_recalibration_package, Mapping)
        else {}
    )
    non_quarantined_recalibration_action = str(non_quarantined_recalibration.get("required_next_action") or "")
    non_quarantined_recalibration_results = (
        non_quarantined_family_offline_recalibration_experiment_results_package
        if isinstance(non_quarantined_family_offline_recalibration_experiment_results_package, Mapping)
        else {}
    )
    non_quarantined_recalibration_results_action = str(
        non_quarantined_recalibration_results.get("required_next_action") or ""
    )
    non_quarantined_recalibration_results_active = bool(
        non_quarantined_recalibration_results.get("status")
        or _as_int(non_quarantined_recalibration_results, "experiment_attempted_count") > 0
    )
    non_quarantined_residual_gap_repair = (
        non_quarantined_recalibration_residual_gap_repair_package
        if isinstance(non_quarantined_recalibration_residual_gap_repair_package, Mapping)
        else {}
    )
    non_quarantined_residual_gap_repair_action = str(
        non_quarantined_residual_gap_repair.get("required_next_action") or ""
    )
    non_quarantined_residual_gap_repair_active = (
        _as_int(non_quarantined_residual_gap_repair, "repair_candidate_count") > 0
    )
    non_quarantined_proof_disproof = (
        non_quarantined_residual_gap_repair_proof_disproof_package
        if isinstance(non_quarantined_residual_gap_repair_proof_disproof_package, Mapping)
        else {}
    )
    non_quarantined_proof_disproof_action = str(non_quarantined_proof_disproof.get("required_next_action") or "")
    non_quarantined_proof_disproof_active = bool(
        non_quarantined_proof_disproof.get("experiment_status")
        or _as_int(non_quarantined_proof_disproof, "repair_lane_count") > 0
    )
    kill_or_alternate_decision = (
        kill_or_alternate_family_discovery_decision_package
        if isinstance(kill_or_alternate_family_discovery_decision_package, Mapping)
        else {}
    )
    kill_or_alternate_action = str(kill_or_alternate_decision.get("required_next_action") or "")
    kill_or_alternate_active = bool(kill_or_alternate_decision.get("decision"))
    bounded_alternate_discovery = (
        bounded_alternate_family_discovery_experiment_package
        if isinstance(bounded_alternate_family_discovery_experiment_package, Mapping)
        else {}
    )
    bounded_alternate_action = str(bounded_alternate_discovery.get("required_next_action") or "")
    bounded_alternate_active = bool(bounded_alternate_discovery.get("status"))
    alpha_map_generation = (
        bounded_prediction_market_alpha_map_generation_package
        if isinstance(bounded_prediction_market_alpha_map_generation_package, Mapping)
        else {}
    )
    alpha_map_generation_action = str(alpha_map_generation.get("required_next_action") or "")
    alpha_map_generation_active = bool(alpha_map_generation.get("status"))
    alpha_map_generation_status = str(alpha_map_generation.get("status") or "")
    alpha_family_expansion = (
        prediction_market_alpha_family_expansion_package
        if isinstance(prediction_market_alpha_family_expansion_package, Mapping)
        else {}
    )
    alpha_family_expansion_action = str(alpha_family_expansion.get("required_next_action") or "")
    alpha_family_expansion_active = bool(alpha_family_expansion.get("status"))
    cross_venue_alpha_repair = (
        cross_venue_alpha_family_repair_package if isinstance(cross_venue_alpha_family_repair_package, Mapping) else {}
    )
    cross_venue_alpha_repair_action = str(cross_venue_alpha_repair.get("required_next_action") or "")
    cross_venue_alpha_repair_active = bool(cross_venue_alpha_repair.get("status"))
    same_venue_strict_repair = (
        same_venue_reprobe_strict_fv_notional_spread_repair_package
        if isinstance(same_venue_reprobe_strict_fv_notional_spread_repair_package, Mapping)
        else {}
    )
    same_venue_strict_repair_action = str(same_venue_strict_repair.get("required_next_action") or "")
    same_venue_strict_repair_active = bool(same_venue_strict_repair.get("status"))
    same_venue_strict_repair_falsified = (
        (
            same_venue_strict_repair.get("status") == "failed_fresh_same_venue_reprobe_zero_spread_survivors"
            and same_venue_strict_repair.get("spread_viability_decision")
            == "kill_same_venue_family_or_expand_next_alpha_family"
        )
        or same_venue_strict_repair.get("status")
        == "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families"
    )
    resolution_source_repair = (
        constraint_graph_resolution_source_provenance_repair_package
        if isinstance(constraint_graph_resolution_source_provenance_repair_package, Mapping)
        else {}
    )
    resolution_source_repair_action = str(resolution_source_repair.get("required_next_action") or "")
    resolution_source_repair_active = bool(resolution_source_repair.get("status"))
    resolution_source_repair_exhausted = (
        resolution_source_repair.get("status")
        == "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
        and alpha_map_generation_status
        in {
            "blocked_constraint_graph_provenance_exhausted_current_lane_falsified",
            "blocked_current_candidate_lanes_falsified",
        }
    )
    candidate_quality_action = str(candidate_quality_repair.get("required_next_action") or "")
    candidate_quality_status = str(candidate_quality_repair.get("status") or "")
    candidate_quality_repair_required = candidate_quality_repair.get("candidate_quality_repair_required") is True
    fresh_sample_status = str(fresh_sample_diagnostics.get("status") or "")
    fresh_payload_status = str(fresh_payload_expansion.get("status") or "")
    if fresh_sample_status and not paper_pnl_passed:
        paper_pnl_blockers = list(
            dict.fromkeys(paper_pnl_blockers + _string_list(fresh_sample_diagnostics.get("blockers", [])))
        )
    if fresh_payload_status.startswith("blocked_") and not paper_pnl_passed:
        paper_pnl_blockers = list(
            dict.fromkeys(paper_pnl_blockers + _string_list(fresh_payload_expansion.get("blockers", [])))
        )
    if candidate_quality_repair_required and not paper_pnl_passed:
        paper_pnl_blockers = list(
            dict.fromkeys(paper_pnl_blockers + _string_list(candidate_quality_repair.get("blockers", [])))
        )
    paper_pnl_next_action = (
        "collect_fresh_paper_samples_until_lcb_passes"
        if not paper_pnl_passed
        else "prepare_tiny_live_prep_manifest_inputs_without_authorization"
    )
    if not paper_pnl_passed and fresh_sample_action:
        paper_pnl_next_action = fresh_sample_action
    if not paper_pnl_passed and fresh_payload_status.startswith("blocked_") and fresh_payload_action:
        paper_pnl_next_action = fresh_payload_action
    if not paper_pnl_passed and candidate_quality_repair_required and candidate_quality_action:
        paper_pnl_next_action = candidate_quality_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and post_quarantine_pool_action
    ):
        paper_pnl_next_action = post_quarantine_pool_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and non_quarantined_recalibration_action
    ):
        paper_pnl_next_action = non_quarantined_recalibration_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and non_quarantined_recalibration_results_active
        and non_quarantined_recalibration_results_action
    ):
        paper_pnl_next_action = non_quarantined_recalibration_results_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and non_quarantined_residual_gap_repair_active
        and non_quarantined_residual_gap_repair_action
    ):
        paper_pnl_next_action = non_quarantined_residual_gap_repair_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and non_quarantined_proof_disproof_active
        and non_quarantined_proof_disproof_action
    ):
        paper_pnl_next_action = non_quarantined_proof_disproof_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and kill_or_alternate_active
        and kill_or_alternate_action
    ):
        paper_pnl_next_action = kill_or_alternate_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and bounded_alternate_active
        and bounded_alternate_action
    ):
        paper_pnl_next_action = bounded_alternate_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and alpha_map_generation_active
        and alpha_map_generation_action
    ):
        paper_pnl_next_action = alpha_map_generation_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and same_venue_strict_repair_active
        and same_venue_strict_repair_action
        and not same_venue_strict_repair_falsified
    ):
        paper_pnl_next_action = same_venue_strict_repair_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and alpha_family_expansion_active
        and alpha_family_expansion_action
        and same_venue_strict_repair_falsified
    ):
        paper_pnl_next_action = alpha_family_expansion_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and alpha_family_expansion_active
        and cross_venue_alpha_repair_active
        and cross_venue_alpha_repair_action
        and same_venue_strict_repair_falsified
    ):
        paper_pnl_next_action = cross_venue_alpha_repair_action
    if (
        not paper_pnl_passed
        and candidate_quality_repair_required
        and post_quarantine_pool_active
        and resolution_source_repair_active
        and resolution_source_repair_action
        and not resolution_source_repair_exhausted
    ):
        paper_pnl_next_action = resolution_source_repair_action
    paper_pnl_status = "cleared" if paper_pnl_passed else "blocked"

    same_venue_fv_count = _as_int(broad_same_venue_reprobe, "fair_value_available_count")
    same_venue_positive_count = _as_int(broad_same_venue_reprobe, "positive_after_cost_edge_count")
    same_venue_blockers: dict[str, Any] = {}
    same_venue_fv_reasons = _as_dict(broad_same_venue_reprobe, "fair_value_unavailable_reason_counts")
    same_venue_fill_reasons = _as_dict(broad_same_venue_reprobe, "fill_realism_blocker_counts")
    if same_venue_fv_reasons:
        same_venue_blockers["fair_value_unavailable_reason_counts"] = same_venue_fv_reasons
    if same_venue_fill_reasons:
        same_venue_blockers["fill_realism_blocker_counts"] = same_venue_fill_reasons
    same_venue_status = "cleared" if same_venue_positive_count > 0 else "blocked"
    same_venue_next_action = "promote_only_through_paper_review_boundary"
    if same_venue_status == "blocked":
        same_venue_next_action = same_venue_strict_repair_action or "repair_reprobe_requested_notional_and_strict_fv_linkage"

    exact_pair_count = _as_int(cross_venue_outcome_arbitrage, "exact_pair_count")
    cross_venue_ev_available = _as_int(cross_venue_ev, "ev_available_count")
    cross_venue_positive = _as_int(cross_venue_ev, "positive_after_cost_count")
    cross_venue_status = "cleared" if exact_pair_count > 0 and cross_venue_positive > 0 else "blocked"

    tiny_live_ready = tiny_live_prep_manifest_package.get("operator_review_manifest_ready") is True
    funding_ready = capital_prefunding_readiness_package.get("ready_to_load_funds") is True

    tracks = [
        {
            "id": "paper_pnl_lcb",
            "priority": 1,
            "status": paper_pnl_status,
            "evidence": {
                "review_ready": paper_pnl_lcb_review_package.get("review_ready") is True,
                "pnl_lcb_passed": paper_pnl_passed,
                "paper_pnl_sample_count": _as_int(paper_pnl_lcb_review_package, "paper_pnl_sample_count"),
                "markout_ready_count": _as_int(paper_pnl_lcb_review_package, "markout_ready_count"),
                "capacity_ready_count": _as_int(paper_pnl_lcb_review_package, "capacity_ready_count"),
                "mean_paper_pnl": _snapshot_finite_float(paper_pnl_lcb_review_package.get("mean_paper_pnl")),
                "median_paper_pnl": _snapshot_finite_float(paper_pnl_lcb_review_package.get("median_paper_pnl")),
                "lower_confidence_bound": _snapshot_finite_float(
                    paper_pnl_lcb_review_package.get("lower_confidence_bound")
                ),
                "fresh_sample_expansion_status": fresh_sample_status,
                "fresh_payload_candidate_expansion_status": fresh_payload_status,
                "candidate_quality_repair_status": candidate_quality_status,
                "negative_segment_count": _as_int(candidate_quality_repair, "negative_segment_count"),
                "non_positive_segment_count": _as_int(candidate_quality_repair, "non_positive_segment_count"),
                "worst_segment": candidate_quality_repair.get("worst_segment"),
                "missing_executable_payload_count": _as_int(
                    fresh_payload_expansion,
                    "missing_executable_payload_count",
                ),
                "missing_payload_family_count": _as_int(
                    fresh_payload_expansion,
                    "missing_payload_family_count",
                ),
                "current_positive_expectation_candidate_count": _as_int(
                    fresh_sample_diagnostics,
                    "current_positive_expectation_candidate_count",
                ),
                "minimum_positive_expectation_candidate_count": _as_int(
                    fresh_sample_diagnostics,
                    "minimum_positive_expectation_candidate_count",
                ),
                "post_quarantine_candidate_pool_strategy": post_quarantine_pool_repair.get("recommended_strategy"),
                "post_quarantine_current_candidate_count": _as_int(
                    post_quarantine_pool_repair,
                    "current_candidate_count",
                ),
                "post_quarantine_minimum_positive_expectation_candidate_count": _as_int(
                    post_quarantine_pool_repair,
                    "minimum_positive_expectation_candidate_count",
                ),
                "post_quarantine_non_quarantined_repair_candidate_count": _as_int(
                    post_quarantine_pool_repair,
                    "non_quarantined_repair_candidate_count",
                ),
                "non_quarantined_offline_recalibration_status": non_quarantined_recalibration.get("status"),
                "non_quarantined_offline_recalibration_family_count": _as_int(
                    non_quarantined_recalibration,
                    "family_candidate_count",
                ),
                "non_quarantined_offline_recalibration_preferred_family_order": _string_list(
                    non_quarantined_recalibration.get("preferred_family_order", [])
                ),
                "non_quarantined_offline_recalibration_result_status": non_quarantined_recalibration_results.get(
                    "status"
                ),
                "non_quarantined_offline_recalibration_experiment_attempted_count": _as_int(
                    non_quarantined_recalibration_results,
                    "experiment_attempted_count",
                ),
                "non_quarantined_offline_recalibration_experiment_passed_count": _as_int(
                    non_quarantined_recalibration_results,
                    "experiment_passed_count",
                ),
                "non_quarantined_offline_recalibration_residual_gap_counts": _as_dict(
                    non_quarantined_recalibration_results,
                    "residual_gap_counts",
                ),
                "non_quarantined_residual_gap_repair_status": non_quarantined_residual_gap_repair.get(
                    "status"
                ),
                "non_quarantined_residual_gap_repair_candidate_count": _as_int(
                    non_quarantined_residual_gap_repair,
                    "repair_candidate_count",
                ),
                "non_quarantined_residual_gap_repair_counts": _as_dict(
                    non_quarantined_residual_gap_repair,
                    "gap_repair_counts",
                ),
                "non_quarantined_residual_gap_repair_preferred_family_order": _string_list(
                    non_quarantined_residual_gap_repair.get("preferred_family_order", [])
                ),
                "non_quarantined_residual_gap_proof_disproof_status": non_quarantined_proof_disproof.get(
                    "experiment_status"
                ),
                "non_quarantined_residual_gap_proof_disproof_lane_count": _as_int(
                    non_quarantined_proof_disproof,
                    "repair_lane_count",
                ),
                "non_quarantined_residual_gap_proof_disproof_ready_count": _as_int(
                    non_quarantined_proof_disproof,
                    "paper_candidate_pool_additions_ready_count",
                ),
                "non_quarantined_residual_gap_proof_disproof_shortfall": _as_int(
                    non_quarantined_proof_disproof,
                    "candidate_shortfall_after_proof_disproof",
                ),
                "kill_or_alternate_family_decision": kill_or_alternate_decision.get("decision"),
                "current_direction_kill_recommended": kill_or_alternate_decision.get(
                    "current_direction_kill_recommended"
                )
                is True,
                "residual_repair_continuation_allowed": kill_or_alternate_decision.get(
                    "residual_repair_continuation_allowed"
                )
                is True,
                "alternate_family_discovery_status": bounded_alternate_discovery.get("status"),
                "alternate_family_discovery_candidate_count": _as_int(
                    bounded_alternate_discovery,
                    "alternate_family_candidate_count",
                ),
                "alternate_family_discovery_ready_count": _as_int(
                    bounded_alternate_discovery,
                    "paper_candidate_pool_additions_ready_count",
                ),
                "alternate_family_discovery_shortfall": _as_int(
                    bounded_alternate_discovery,
                    "candidate_shortfall_after_alternate_discovery",
                ),
                "alpha_map_generation_status": alpha_map_generation.get("status"),
                "alpha_map_generation_source_artifact_count": _as_int(
                    alpha_map_generation,
                    "source_artifact_count",
                ),
                "alpha_map_generation_source_row_count": _as_int(
                    alpha_map_generation,
                    "source_row_count",
                ),
                "alpha_map_generation_usable_source_candidate_row_count": _as_int(
                    alpha_map_generation,
                    "usable_source_candidate_row_count",
                ),
                "alpha_map_generation_shortfall": _as_int(
                    alpha_map_generation,
                    "candidate_shortfall_after_generation",
                ),
                "constraint_graph_resolution_source_repair_status": resolution_source_repair.get("status"),
                "constraint_graph_resolution_source_repair_row_count": _as_int(
                    resolution_source_repair,
                    "repair_row_count",
                ),
                "constraint_graph_resolution_source_repair_status_counts": _int_count_dict(
                    resolution_source_repair,
                    "repair_status_counts",
                ),
                "cross_venue_alpha_repair_status": cross_venue_alpha_repair.get("status"),
                "cross_venue_alpha_repair_primary_blocker": cross_venue_alpha_repair.get("primary_blocker"),
                "cross_venue_alpha_repair_required_next_action": cross_venue_alpha_repair.get("required_next_action"),
            },
            "blockers": paper_pnl_blockers,
            "next_action": paper_pnl_next_action,
        },
        {
            "id": "same_venue_reprobe",
            "priority": 2,
            "status": same_venue_status,
            "evidence": {
                "candidate_count": _as_int(broad_same_venue_reprobe, "candidate_count"),
                "fresh_quote_candidate_count": _as_int(broad_same_venue_reprobe, "fresh_quote_candidate_count"),
                "fill_capacity_ready_count": _as_int(broad_same_venue_reprobe, "fill_capacity_ready_count"),
                "fair_value_available_count": same_venue_fv_count,
                "after_cost_edge_available_count": _as_int(
                    broad_same_venue_reprobe,
                    "after_cost_edge_available_count",
                ),
                "positive_after_cost_edge_count": same_venue_positive_count,
            },
            "blockers": same_venue_blockers,
            "next_action": same_venue_next_action,
        },
        {
            "id": "cross_venue_locked_arbitrage",
            "priority": 3,
            "status": cross_venue_status,
            "evidence": {
                "candidate_pair_count": _as_int(cross_venue_outcome_arbitrage, "candidate_pair_count"),
                "exact_pair_count": exact_pair_count,
                "ev_available_count": cross_venue_ev_available,
                "positive_after_cost_count": cross_venue_positive,
                "fee_provenance_ready": cross_venue_outcome_arbitrage.get("fee_provenance_ready") is True,
                "fee_state_counts": _as_dict(cross_venue_outcome_arbitrage, "fee_state_counts")
                or _as_dict(cross_venue_ev, "fee_state_counts"),
                "non_exact_reason_counts": _as_dict(cross_venue_outcome_arbitrage, "non_exact_reason_counts"),
                "cross_venue_alpha_repair_status": cross_venue_alpha_repair.get("status"),
                "cross_venue_alpha_repair_primary_blocker": cross_venue_alpha_repair.get("primary_blocker"),
                "contract_identity_triage_counts": _int_count_dict(
                    cross_venue_alpha_repair,
                    "contract_identity_triage_counts",
                ),
                "identity_triage_repair_actions": _string_list(
                    cross_venue_alpha_repair.get("identity_triage_repair_actions", [])
                ),
            },
            "blockers": {
                "non_exact_reason_counts": _as_dict(cross_venue_outcome_arbitrage, "non_exact_reason_counts"),
                "fee_state_counts": _as_dict(cross_venue_outcome_arbitrage, "fee_state_counts")
                or _as_dict(cross_venue_ev, "fee_state_counts"),
            },
            "next_action": cross_venue_alpha_repair_action
            if cross_venue_status == "blocked" and cross_venue_alpha_repair_action
            else (
                "repair_contract_exactness_side_polarity_and_fee_provenance"
                if cross_venue_status == "blocked"
                else "rank_exact_positive_after_cost_pairs_for_paper_review_only"
            ),
        },
        {
            "id": "tiny_live_prep",
            "priority": 4,
            "status": "cleared" if tiny_live_ready else "blocked",
            "evidence": {
                "operator_review_manifest_ready": tiny_live_ready,
                "ready_for_live_submit": False,
                "live_vs_shadow_divergence_ready_count": _as_int(
                    tiny_live_prep_manifest_package,
                    "live_vs_shadow_divergence_ready_count",
                ),
            },
            "blockers": _string_list(tiny_live_prep_manifest_package.get("blockers", [])),
            "next_action": "complete_live_vs_shadow_telemetry_after_paper_lcb_passes",
        },
        {
            "id": "funding_and_live_submit",
            "priority": 5,
            "status": "cleared" if funding_ready else "blocked",
            "evidence": {
                "ready_to_load_funds": False,
                "capital_deposit_recommended": False,
                "max_recommended_funding_usd": 0.0,
                "ready_for_live_submit": False,
            },
            "blockers": _string_list(capital_prefunding_readiness_package.get("blockers", [])),
            "next_action": "await_separate_funding_and_live_submit_approval_after_all_evidence_gates",
        },
    ]
    primary_blocker = next((track for track in tracks if track["status"] != "cleared"), tracks[-1])
    return {
        "version": 1,
        "schema_version": "money_extraction_blocker_plan_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_to_load_funds": False,
        "ready_for_live_submit": False,
        "trading_ready": False,
        "readiness_signal_is_authorization": False,
        "primary_blocker_id": str(trading_readiness_blocker_burndown.get("next_blocker_id") or primary_blocker["id"]),
        "primary_track_id": str(primary_blocker["id"]),
        "required_next_action": str(primary_blocker["next_action"]),
        "do_not_do": [
            "do_not_enable_live_submit",
            "do_not_load_funds",
            "do_not_change_runtime_policy",
            "do_not_relax_probability_fee_freshness_or_lcb_gates",
        ],
        "tracks": tracks,
    }


def _int_count_dict(payload: Mapping[str, Any], key: str) -> dict[str, int]:
    raw = _as_dict(payload, key)
    counts = {
        str(raw_key): int(raw_value)
        for raw_key, raw_value in raw.items()
        if isinstance(raw_value, int | float) and not isinstance(raw_value, bool) and int(raw_value) > 0
    }
    return dict(sorted(counts.items()))


def _build_existential_monetization_status(
    *,
    money_extraction_blocker_plan: Mapping[str, Any],
    effective_paper_pnl_lcb_review_package: Mapping[str, Any],
    kill_or_alternate_family_discovery_decision_package: Mapping[str, Any],
    bounded_prediction_market_alpha_map_generation_package: Mapping[str, Any],
    same_venue_reprobe_strict_fv_notional_spread_repair_package: Mapping[str, Any] | None = None,
    constraint_graph_resolution_source_provenance_repair_package: Mapping[str, Any] | None = None,
    polymarket_constraint_graph: Mapping[str, Any],
    prediction_market_alpha_map: Mapping[str, Any],
    same_venue_reprobe_repair_queue: Mapping[str, Any],
) -> dict[str, Any]:
    paper_lcb_passed = effective_paper_pnl_lcb_review_package.get("pnl_lcb_passed") is True
    positive_alpha_candidates = _as_int(prediction_market_alpha_map, "positive_edge_candidate_count")
    paper_review_candidates = _as_int(prediction_market_alpha_map, "paper_review_candidate_count")
    current_direction_killed = (
        kill_or_alternate_family_discovery_decision_package.get("current_direction_kill_recommended") is True
    )
    alpha_generation_status = str(bounded_prediction_market_alpha_map_generation_package.get("status") or "")
    same_venue_strict_repair = (
        same_venue_reprobe_strict_fv_notional_spread_repair_package
        if isinstance(same_venue_reprobe_strict_fv_notional_spread_repair_package, Mapping)
        else {}
    )
    same_venue_strict_repair_active = bool(same_venue_strict_repair.get("status"))
    same_venue_strict_repair_falsified = (
        (
            same_venue_strict_repair.get("status") == "failed_fresh_same_venue_reprobe_zero_spread_survivors"
            and same_venue_strict_repair.get("spread_viability_decision")
            == "kill_same_venue_family_or_expand_next_alpha_family"
        )
        or same_venue_strict_repair.get("status")
        == "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families"
    )
    resolution_source_repair = (
        constraint_graph_resolution_source_provenance_repair_package
        if isinstance(constraint_graph_resolution_source_provenance_repair_package, Mapping)
        else {}
    )
    graph_blocker_counts = _int_count_dict(polymarket_constraint_graph, "blocker_counts")
    primary_graph_blocker = ""
    if graph_blocker_counts:
        primary_graph_blocker = max(graph_blocker_counts.items(), key=lambda item: (item[1], str(item[0])))[0]
    if not primary_graph_blocker and _as_int(polymarket_constraint_graph, "blocked_count") > 0:
        frontier = _constraint_graph_repair_frontier(polymarket_constraint_graph, limit=1)
        primary_graph_blocker = str(frontier[0].get("primary_blocker") or "") if frontier else "unknown"

    if paper_review_candidates > 0 and paper_lcb_passed:
        verdict = "READY_FOR_PAPER_REVIEW"
        monetizable_alpha_status = "paper_review_evidence_exists_not_live_ready"
        current_direction_decision = "route_candidates_to_separate_paper_review_authorization_boundary"
        required_next_action = "review_paper_candidates_without_live_or_funding_authorization"
        required_artifact = "paper_review_candidate_evidence_package"
    elif positive_alpha_candidates > 0:
        verdict = "CONTINUE_BOUNDED"
        monetizable_alpha_status = "candidate_edge_unproven_until_risk_fill_freshness_and_paper_lcb"
        current_direction_decision = "continue_bounded_proof_terms_only"
        required_next_action = "prove_positive_alpha_candidates_risk_freshness_fill_and_paper_lcb"
        required_artifact = "alpha_map_positive_edge_proof_disproof_package"
    elif alpha_generation_status in {
        "blocked_constraint_graph_provenance_exhausted_current_lane_falsified",
        "blocked_current_candidate_lanes_falsified",
    }:
        verdict = "PAUSE_AND_PROVE"
        monetizable_alpha_status = "unproven"
        current_direction_decision = (
            "all_current_candidate_lanes_falsified_redirect_to_next_alpha_family"
            if alpha_generation_status == "blocked_current_candidate_lanes_falsified"
            else "constraint_graph_provenance_lane_falsified_redirect_to_next_alpha_family"
        )
        required_next_action = str(
            (
                same_venue_strict_repair.get("required_next_action")
                if same_venue_strict_repair_active and not same_venue_strict_repair_falsified
                else ""
            )
            or bounded_prediction_market_alpha_map_generation_package.get("required_next_action")
            or "expand_or_falsify_next_prediction_market_alpha_family_offline"
        )
        required_artifact = (
            "same_venue_reprobe_strict_fv_notional_spread_repair_package"
            if same_venue_strict_repair_active and not same_venue_strict_repair_falsified
            else "bounded_prediction_market_alpha_map_generation_package"
        )
    elif alpha_generation_status == "blocked_constraint_graph_rows_need_repair" or _as_int(polymarket_constraint_graph, "blocked_count") > 0:
        verdict = "PAUSE_AND_PROVE"
        monetizable_alpha_status = "unproven"
        current_direction_decision = (
            "quarantine_current_losing_direction_and_continue_bounded_alternate_family_proof"
            if current_direction_killed
            else "pause_until_constraint_graph_proven_or_falsified"
        )
        required_next_action = _constraint_graph_frontier_next_action(primary_graph_blocker)
        if primary_graph_blocker in {"missing_rules_provenance", "generic_rules_provenance"} and resolution_source_repair:
            required_next_action = str(
                resolution_source_repair.get("required_next_action")
                or required_next_action
            )
        if primary_graph_blocker in {"missing_rules_provenance", "generic_rules_provenance"}:
            required_artifact = "constraint_graph_resolution_source_provenance_repair_package"
        elif primary_graph_blocker == "constraint_not_exact":
            required_artifact = "constraint_graph_exactness_repair_or_falsification_package"
        else:
            required_artifact = "constraint_graph_proof_disproof_package"
    elif current_direction_killed:
        verdict = "PAUSE_AND_PROVE"
        monetizable_alpha_status = "unproven"
        current_direction_decision = "current_direction_killed_redirect_to_bounded_alternate_family_discovery"
        required_next_action = "generate_bounded_prediction_market_alpha_map_candidate_families_offline"
        required_artifact = "bounded_alternate_family_discovery_experiment_package"
    else:
        verdict = "PAUSE_AND_PROVE"
        monetizable_alpha_status = "unproven"
        current_direction_decision = "continue_only_with_named_proof_disproof_artifact"
        required_next_action = str(
            money_extraction_blocker_plan.get("required_next_action")
            or "name_next_falsifiable_alpha_proof_disproof_artifact"
        )
        required_artifact = "next_alpha_proof_disproof_package"

    lcb = _snapshot_finite_float(effective_paper_pnl_lcb_review_package.get("lower_confidence_bound"))
    mean_pnl = _snapshot_finite_float(effective_paper_pnl_lcb_review_package.get("mean_paper_pnl"))
    median_pnl = _snapshot_finite_float(effective_paper_pnl_lcb_review_package.get("median_paper_pnl"))
    blocked_graph_rows = _as_int(polymarket_constraint_graph, "blocked_count")
    frontier_rows = _constraint_graph_repair_frontier(polymarket_constraint_graph, limit=3)
    return {
        "version": 1,
        "schema_version": "existential_monetization_status_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "readiness_signal_is_authorization": False,
        "capital_or_live_ready": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "ready_for_live_submit": False,
        "ready_to_load_funds": False,
        "trading_ready": False,
        "verdict": verdict,
        "monetizable_alpha_status": monetizable_alpha_status,
        "current_direction_decision": current_direction_decision,
        "current_direction_kill_recommended": current_direction_killed,
        "required_next_action": required_next_action,
        "required_proof_disproof_artifact": required_artifact,
        "one_sentence_rationale": (
            "Engineering evidence chain is strong enough to reject weak hypotheses, but monetizable alpha remains unproven."
        ),
        "paper_lcb_evidence": {
            "pnl_lcb_passed": paper_lcb_passed,
            "paper_pnl_sample_count": _as_int(effective_paper_pnl_lcb_review_package, "paper_pnl_sample_count"),
            "mean_paper_pnl": mean_pnl,
            "median_paper_pnl": median_pnl,
            "lower_confidence_bound": lcb,
            "blockers": _string_list(effective_paper_pnl_lcb_review_package.get("blockers", [])),
        },
        "proof_frontier": {
            "alpha_map_generation_status": alpha_generation_status,
            "alpha_map_source_row_count": _as_int(
                bounded_prediction_market_alpha_map_generation_package,
                "source_row_count",
            ),
            "alpha_map_usable_source_candidate_row_count": _as_int(
                bounded_prediction_market_alpha_map_generation_package,
                "usable_source_candidate_row_count",
            ),
            "alpha_map_candidate_shortfall": _as_int(
                bounded_prediction_market_alpha_map_generation_package,
                "candidate_shortfall_after_generation",
            ),
            "blocked_constraint_graph_row_count": blocked_graph_rows,
            "constraint_graph_blocker_counts": graph_blocker_counts,
            "frontier_rows": frontier_rows,
            "prediction_market_alpha_candidate_count": _as_int(prediction_market_alpha_map, "candidate_count"),
            "prediction_market_positive_edge_candidate_count": positive_alpha_candidates,
            "prediction_market_paper_review_candidate_count": paper_review_candidates,
            "same_venue_reprobe_candidate_count": _as_int(same_venue_reprobe_repair_queue, "candidate_count"),
            "same_venue_reprobe_fair_value_available_count": _as_int(
                same_venue_reprobe_repair_queue,
                "fair_value_available_count",
            ),
            "same_venue_reprobe_positive_after_cost_edge_count": _as_int(
                same_venue_reprobe_repair_queue,
                "positive_after_cost_edge_count",
            ),
            "same_venue_reprobe_repair_bucket_counts": _int_count_dict(
                same_venue_reprobe_repair_queue,
                "repair_bucket_counts",
            ),
            "constraint_graph_resolution_source_repair_status": resolution_source_repair.get("status"),
            "constraint_graph_resolution_source_repair_row_count": _as_int(
                resolution_source_repair,
                "repair_row_count",
            ),
            "constraint_graph_resolution_source_repair_status_counts": _int_count_dict(
                resolution_source_repair,
                "repair_status_counts",
            ),
        },
        "forbidden_actions_until_proof_exists": [
            "live_submit_cancel_replace",
            "signer_or_private_key_changes",
            "capital_or_funding_load",
            "runtime_policy_eligibility",
            "paper_execution_authorization_without_separate_explicit_approval",
        ],
    }


def _build_plan_compliance(
    *,
    strict_fv_gate: Mapping[str, Any],
    broad_same_venue_reprobe: Mapping[str, Any],
    forecast_scorecard_repair: Mapping[str, Any],
    offline_fv_strict_gate_verification: Mapping[str, Any] | None = None,
    strict_scorecard_acceptance_repair_package: Mapping[str, Any] | None = None,
    strict_scorecard_materialization_audit: Mapping[str, Any] | None = None,
    offline_strict_scorecard_artifact_package: Mapping[str, Any] | None = None,
    offline_after_cost_edge_verification_package: Mapping[str, Any] | None = None,
    offline_after_cost_ev_revalidation_report: Mapping[str, Any] | None = None,
    positive_after_cost_edge_verification_report: Mapping[str, Any] | None = None,
    paper_only_shortlist_review_package: Mapping[str, Any] | None = None,
    manual_paper_review_authorization_boundary: Mapping[str, Any] | None = None,
    paper_only_canary_authorization_package: Mapping[str, Any] | None = None,
    paper_canary_execution_evidence_package: Mapping[str, Any] | None = None,
    paper_candidate_quality_repair_plan: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    monetization_percent = 20
    if _as_int(broad_same_venue_reprobe, "fresh_quote_candidate_count") > 0:
        monetization_percent += 3
    if _as_int(forecast_scorecard_repair, "repair_row_count") > 0:
        monetization_percent += 2
    if _as_int(strict_fv_gate, "shadow_acceptance_frontier_count") > 0:
        monetization_percent += 5
    strict_fv_review = forecast_scorecard_repair.get("strict_fv_calibration_review", {})
    formalization_package = (
        strict_fv_review.get("shadow_frontier_formalization_package", {}) if isinstance(strict_fv_review, Mapping) else {}
    )
    if _as_int(formalization_package, "formalization_ready_count") > 0:
        monetization_percent += 5
    offline_fv_provenance_package = (
        strict_fv_review.get("shadow_offline_fv_provenance_package", {}) if isinstance(strict_fv_review, Mapping) else {}
    )
    if _as_int(offline_fv_provenance_package, "offline_provenance_materialized_count") > 0:
        monetization_percent += 5
    has_offline_fv_strict_gate_verification = bool(
        offline_fv_strict_gate_verification is not None
        and _as_int(offline_fv_strict_gate_verification, "verification_candidate_count") > 0
    )
    if has_offline_fv_strict_gate_verification:
        monetization_percent += 5
    has_strict_scorecard_acceptance_repair_package = bool(
        strict_scorecard_acceptance_repair_package is not None
        and _as_int(strict_scorecard_acceptance_repair_package, "repair_candidate_count") > 0
    )
    if has_strict_scorecard_acceptance_repair_package:
        monetization_percent += 5
    has_strict_scorecard_materialization_audit = bool(
        strict_scorecard_materialization_audit is not None
        and _as_int(strict_scorecard_materialization_audit, "materialization_candidate_count") > 0
    )
    if has_strict_scorecard_materialization_audit:
        monetization_percent += 5
    has_offline_strict_scorecard_artifact_package = bool(
        offline_strict_scorecard_artifact_package is not None
        and _as_int(offline_strict_scorecard_artifact_package, "artifact_candidate_count") > 0
        and _as_int(offline_strict_scorecard_artifact_package, "offline_accepted_scorecard_artifact_count") > 0
    )
    if has_offline_strict_scorecard_artifact_package:
        monetization_percent += 5
    has_offline_after_cost_edge_verification_package = bool(
        offline_after_cost_edge_verification_package is not None
        and _as_int(offline_after_cost_edge_verification_package, "after_cost_validation_candidate_count") > 0
        and _as_int(offline_after_cost_edge_verification_package, "after_cost_edge_verified_count") == 0
        and _as_int(offline_after_cost_edge_verification_package, "runtime_policy_eligible_count") == 0
    )
    if has_offline_after_cost_edge_verification_package:
        monetization_percent += 5
    has_offline_after_cost_ev_revalidation_report = bool(
        offline_after_cost_ev_revalidation_report is not None
        and _as_int(offline_after_cost_ev_revalidation_report, "after_cost_revalidation_candidate_count") > 0
        and _as_int(offline_after_cost_ev_revalidation_report, "after_cost_ev_revalidated_count") > 0
        and _as_int(offline_after_cost_ev_revalidation_report, "after_cost_edge_verified_count") == 0
        and _as_int(offline_after_cost_ev_revalidation_report, "runtime_policy_eligible_count") == 0
    )
    if has_offline_after_cost_ev_revalidation_report:
        monetization_percent += 5
    has_positive_after_cost_edge_verification_report = bool(
        positive_after_cost_edge_verification_report is not None
        and _as_int(positive_after_cost_edge_verification_report, "positive_edge_verification_candidate_count") > 0
        and _as_int(positive_after_cost_edge_verification_report, "after_cost_edge_verified_count") > 0
        and _as_int(positive_after_cost_edge_verification_report, "positive_after_cost_edge_verified_count") > 0
        and _as_int(positive_after_cost_edge_verification_report, "runtime_policy_eligible_count") == 0
        and _as_int(positive_after_cost_edge_verification_report, "strict_fv_ready_count") == 0
    )
    if has_positive_after_cost_edge_verification_report:
        monetization_percent += 5
    has_paper_only_shortlist_review_package = bool(
        paper_only_shortlist_review_package is not None
        and _as_int(paper_only_shortlist_review_package, "shortlist_candidate_count") > 0
        and _as_int(paper_only_shortlist_review_package, "paper_review_ready_count") > 0
        and _as_int(paper_only_shortlist_review_package, "runtime_policy_eligible_count") == 0
        and _as_int(paper_only_shortlist_review_package, "strict_fv_ready_count") == 0
        and paper_only_shortlist_review_package.get("paper_execution_authorized") is False
        and paper_only_shortlist_review_package.get("live_execution_authorized") is False
    )
    if has_paper_only_shortlist_review_package:
        monetization_percent += 5
    has_manual_paper_review_authorization_boundary = bool(
        manual_paper_review_authorization_boundary is not None
        and manual_paper_review_authorization_boundary.get("manual_authorization_required") is True
        and manual_paper_review_authorization_boundary.get("paper_authorization_boundary_ready") is True
        and _as_int(manual_paper_review_authorization_boundary, "authorization_candidate_count") > 0
        and _as_int(manual_paper_review_authorization_boundary, "manual_review_boundary_ready_count") > 0
        and _as_int(manual_paper_review_authorization_boundary, "paper_authorized_count") == 0
        and _as_int(manual_paper_review_authorization_boundary, "live_authorized_count") == 0
        and _as_int(manual_paper_review_authorization_boundary, "runtime_policy_eligible_count") == 0
        and _as_int(manual_paper_review_authorization_boundary, "strict_fv_ready_count") == 0
        and manual_paper_review_authorization_boundary.get("paper_execution_authorized") is False
        and manual_paper_review_authorization_boundary.get("live_execution_authorized") is False
    )
    if has_manual_paper_review_authorization_boundary:
        monetization_percent += 5
    has_paper_only_canary_authorization_package = bool(
        paper_only_canary_authorization_package is not None
        and paper_only_canary_authorization_package.get("paper_canary_authorization_package_ready") is True
        and _as_int(paper_only_canary_authorization_package, "paper_canary_plan_ready_count") > 0
        and _as_int(paper_only_canary_authorization_package, "paper_authorized_count") == 0
        and _as_int(paper_only_canary_authorization_package, "live_authorized_count") == 0
        and _as_int(paper_only_canary_authorization_package, "runtime_policy_eligible_count") == 0
        and _as_int(paper_only_canary_authorization_package, "strict_fv_ready_count") == 0
        and paper_only_canary_authorization_package.get("paper_execution_authorized") is False
        and paper_only_canary_authorization_package.get("live_execution_authorized") is False
    )
    if has_paper_only_canary_authorization_package:
        monetization_percent += 5
    canary_authorization_package = paper_only_canary_authorization_package or {}
    has_fail_closed_negative_segment_quarantine = bool(
        isinstance(canary_authorization_package, Mapping)
        and _as_int(canary_authorization_package, "quarantined_negative_segment_candidate_count") > 0
        and canary_authorization_package.get("paper_execution_authorized") is False
        and canary_authorization_package.get("live_execution_authorized") is False
        and _as_int(canary_authorization_package, "paper_authorized_count") == 0
        and _as_int(canary_authorization_package, "live_authorized_count") == 0
        and _as_int(canary_authorization_package, "runtime_policy_eligible_count") == 0
    )
    if has_fail_closed_negative_segment_quarantine:
        monetization_percent += 5
    paper_execution_evidence = paper_canary_execution_evidence_package or {}
    has_paper_canary_execution_attempt = bool(paper_execution_evidence.get("paper_canary_execution_attempted") is True)
    has_bounded_paper_canary_evidence = bool(
        has_paper_canary_execution_attempt and paper_execution_evidence.get("bounded_paper_canary_evidence_ready") is True
    )
    if has_paper_canary_execution_attempt:
        monetization_percent += 2
    if has_bounded_paper_canary_evidence:
        monetization_percent += 3
    candidate_quality_repair = paper_candidate_quality_repair_plan or {}
    has_fail_closed_candidate_quality_repair = bool(
        isinstance(candidate_quality_repair, Mapping)
        and candidate_quality_repair.get("candidate_quality_repair_required") is True
        and _as_int(candidate_quality_repair, "negative_segment_count") > 0
        and _as_int(candidate_quality_repair, "positive_segment_count") == 0
        and candidate_quality_repair.get("paper_execution_authorized") is False
        and candidate_quality_repair.get("live_execution_authorized") is False
        and candidate_quality_repair.get("runtime_policy_eligible") is False
        and candidate_quality_repair.get("ready_to_load_funds") is False
        and candidate_quality_repair.get("ready_for_live_submit") is False
    )
    if has_bounded_paper_canary_evidence and has_fail_closed_candidate_quality_repair:
        monetization_percent += 5
    if strict_fv_gate.get("ready") is True:
        monetization_percent = max(monetization_percent, 45)
    monetization_percent = min(
        monetization_percent,
        100
        if has_bounded_paper_canary_evidence
        and has_fail_closed_candidate_quality_repair
        and (has_paper_only_canary_authorization_package or has_fail_closed_negative_segment_quarantine)
        else (95 if has_bounded_paper_canary_evidence else 92),
    )
    overall_status = (
        "paper_lcb_failed_candidate_quality_repair_ready"
        if has_bounded_paper_canary_evidence and has_fail_closed_candidate_quality_repair
        else "paper_canary_evidence_ready"
        if has_bounded_paper_canary_evidence
        else (
            "paper_canary_payload_blocked"
            if has_paper_canary_execution_attempt
            else (
                "paper_authorization_ready"
                if has_paper_only_canary_authorization_package
                else ("paper_funnel_review_ready" if strict_fv_gate.get("ready") else "blocked_before_paper_funnel")
            )
        )
    )
    next_success_metric = (
        str(
            candidate_quality_repair.get(
                "required_next_action",
                "repair_or_disable_negative_candidate_segments_before_more_paper_sampling",
            )
        )
        if has_bounded_paper_canary_evidence and has_fail_closed_candidate_quality_repair
        else "paper_pnl_lcb_drawdown_capacity_divergence_review"
        if has_bounded_paper_canary_evidence
        else (
            str(paper_execution_evidence.get("required_next_action", "materialize_executable_paper_order_payloads_before_canary_rerun"))
            if has_paper_canary_execution_attempt
            else (
                "explicit_user_paper_authorization_for_bounded_canary"
                if has_paper_only_canary_authorization_package
                else "fair_value_available_count_above_zero_with_paper_live_authorization_false"
            )
        )
    )
    return {
        "version": 1,
        "current_plan_compliance_percent": 100
        if has_manual_paper_review_authorization_boundary and monetization_percent >= 85
        else (
            95
            if has_paper_only_shortlist_review_package and monetization_percent >= 80
            else (
                90
                if has_positive_after_cost_edge_verification_report and monetization_percent >= 75
                else (
                    85
                    if has_offline_after_cost_ev_revalidation_report and monetization_percent >= 70
                    else (
                        80
                        if has_offline_after_cost_edge_verification_package and monetization_percent >= 65
                        else (
                            75
                            if has_offline_strict_scorecard_artifact_package and monetization_percent >= 60
                            else (
                                70
                                if has_strict_scorecard_materialization_audit and monetization_percent >= 55
                                else (
                                    65
                                    if has_strict_scorecard_acceptance_repair_package and monetization_percent >= 50
                                    else (
                                        60
                                        if has_offline_fv_strict_gate_verification and monetization_percent >= 45
                                        else (
                                            55
                                            if monetization_percent >= 40
                                            else (50 if monetization_percent >= 35 else (45 if monetization_percent >= 30 else (40 if monetization_percent >= 25 else 35)))
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
            )
        ),
        "ci_local_validation_substrate_percent": 80,
        "monetization_evidence_chain_percent": monetization_percent,
        "monetization_readiness_percent": monetization_percent,
        "metric_semantics": {
            "current_plan_compliance_percent": "implementation-plan adherence; not capital/live-trading readiness",
            "monetization_readiness_percent": "monetization evidence-chain progress toward tiny-live readiness",
        },
        "readiness_signal_is_authorization": False,
        "capital_or_live_ready": False,
        "strict_fv_gate_ready": bool(strict_fv_gate.get("ready", False)),
        "overall_status": overall_status,
        "next_success_metric": next_success_metric,
    }


def _build_prediction_market_alpha_map_summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    shortlist = _as_dict(payload, "paper_review_shortlist")
    falsified_no_edge_state = _as_dict(payload, "falsified_no_edge_state")
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "artifact_present": bool(payload),
        "candidate_count": _as_int(payload, "candidate_count"),
        "positive_edge_candidate_count": _as_int(payload, "positive_edge_candidate_count"),
        "paper_review_candidate_count": _as_int(payload, "paper_review_candidate_count"),
        "blocked_candidate_count": _as_int(payload, "blocked_candidate_count"),
        "top_alpha_score": _as_float(payload, "top_alpha_score"),
        "blocker_counts": _as_dict(payload, "blocker_counts"),
        "paper_review_shortlist": {
            "ready": bool(shortlist.get("ready", False)),
            "candidate_limit": min(max(_as_int(shortlist, "candidate_limit"), 0), 3),
            "candidate_count": _as_int(shortlist, "candidate_count"),
            "candidates": [_alpha_map_shortlist_row(row) for row in shortlist.get("candidates", [])[:3]]
            if isinstance(shortlist.get("candidates", []), list)
            else [],
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        "edge_proof_state": {
            **_as_dict(payload, "edge_proof_state"),
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        "falsified_no_edge_state": {
            "no_edge_count": _as_int(falsified_no_edge_state, "no_edge_count"),
            "no_edge_reason_counts": _as_dict(falsified_no_edge_state, "no_edge_reason_counts"),
        },
    }


def _alpha_map_shortlist_row(row: Any) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        return {"paper_execution_authorized": False, "live_execution_authorized": False}
    sanitized = dict(row)
    sanitized["paper_execution_authorized"] = False
    sanitized["live_execution_authorized"] = False
    return sanitized


def _build_fresh_cycle_analysis(
    *,
    cycle_summary: Mapping[str, Any],
    single_venue_inefficiency: Mapping[str, Any],
    single_venue_paper_review: Mapping[str, Any],
    decision_review: Mapping[str, Any],
) -> dict[str, Any]:
    pm_no_edge_reasons = _as_dict(single_venue_inefficiency, "polymarket_outcome_parity_no_edge_reason_counts")
    next_actions: list[str] = []
    if pm_no_edge_reasons.get("zero_executable_parity_gap", 0):
        next_actions.append("stop_tuning_pm_outcome_parity_thresholds_until_nonzero_gap_seen")
        next_actions.append("expand_same_venue_discovery_beyond_binary_complement_parity")
    if _as_dict(cycle_summary, "quote_book_freshness_row_issue_counts"):
        next_actions.append("run_fresh_quote_reprobe_before_paper_funnel_review")
    if _as_int(cycle_summary, "execution_replay_fill_qualified_count") <= 0:
        next_actions.append("add_fill_qualified_replay_only_after_candidates_and_fresh_quotes_exist")
    if _as_int(cycle_summary, "proposed_candidates") > 0 and _as_int(cycle_summary, "rejected_candidates") >= _as_int(
        cycle_summary, "proposed_candidates"
    ):
        next_actions.append("audit_candidate_governance_as_profit_discovery_blocker")
    if not next_actions:
        next_actions.append("review_single_venue_paper_funnel_advisory_only")

    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "cycle_id": _as_int(cycle_summary, "cycle_id"),
        "discovery": {
            "discovered_total": _as_int(cycle_summary, "discovery_discovered_total"),
            "usable_bundle_total": _as_int(cycle_summary, "discovery_usable_bundle_total"),
            "usable_bundle_shortfall": _as_int(cycle_summary, "discovery_usable_bundle_shortfall"),
            "universe_complete": bool(cycle_summary.get("discovery_universe_complete", False)),
            "universe_blockers": list(cycle_summary.get("discovery_universe_blockers", []))
            if isinstance(cycle_summary.get("discovery_universe_blockers", []), list)
            else [],
            "drop_reason_counts": _top_counts(cycle_summary, "discovery_drop_reason_counts"),
        },
        "candidate_governance": {
            "proposed": _as_int(cycle_summary, "proposed_candidates"),
            "rejected": _as_int(cycle_summary, "rejected_candidates"),
            "promoted": _as_int(cycle_summary, "promoted_candidates"),
            "rejection_governance_reason_counts": _top_counts(
                cycle_summary, "rejection_diagnostics_governance_reason_counts"
            ),
            "promotion_block_reason_counts": _top_counts(
                cycle_summary, "rejection_diagnostics_promotion_block_reason_counts"
            ),
            "forecast_probability_unavailable_reason_counts": _top_counts(
                cycle_summary, "forecast_probability_unavailable_reason_counts"
            ),
        },
        "single_venue": {
            "candidate_rows": _as_int(single_venue_inefficiency, "candidate_rows"),
            "pm_scanned_rows": _as_int(single_venue_inefficiency, "polymarket_outcome_parity_scanned_rows"),
            "pm_scanned_market_count": _as_int(
                single_venue_inefficiency, "polymarket_outcome_parity_scanned_market_count"
            ),
            "pm_no_edge_reason_counts": pm_no_edge_reasons,
            "pm_scan_max_abs_gap_bps": _as_float(
                single_venue_inefficiency, "polymarket_outcome_parity_scan_max_abs_gap_bps"
            ),
            "hl_opportunity_count": _as_int(single_venue_inefficiency, "hyperliquid_parity_opportunity_count"),
        },
        "paper_blockers": list(single_venue_paper_review.get("blockers", []))
        if isinstance(single_venue_paper_review.get("blockers", []), list)
        else [],
        "cross_venue_blockers": list(decision_review.get("blockers", []))
        if isinstance(decision_review.get("blockers", []), list)
        else [],
        "monetization_read": "fresh_cycle_favors_broader_single_venue_discovery_over_pm_complement_parity",
        "recommended_next_actions": next_actions,
    }


def _build_profit_blocker_research(
    *,
    decision_review: Mapping[str, Any],
    single_venue_paper_review: Mapping[str, Any],
) -> dict[str, Any]:
    single_details = _as_dict(single_venue_paper_review, "blocker_details")
    decision_blockers = set(str(item) for item in decision_review.get("blockers", []) if isinstance(item, str))
    single_blockers = set(str(item) for item in single_venue_paper_review.get("blockers", []) if isinstance(item, str))
    assessments: dict[str, dict[str, Any]] = {}

    if "no_single_venue_candidates" in single_blockers:
        details = _as_dict(single_details, "no_single_venue_candidates")
        assessments["no_single_venue_candidates"] = {
            "verdict": "real_profit_blocker",
            "scope": "single_venue_paper_funnel",
            "evidence": details,
            "why_it_matters": "paper monetization needs at least one fill-reviewable same-venue candidate",
            "caveat": "discovery blocker, not proof that no market inefficiency exists",
        }

    if "polymarket_outcome_parity_scan_no_edge" in single_blockers:
        details = _as_dict(single_details, "polymarket_outcome_parity_scan_no_edge")
        assessments["polymarket_outcome_parity_scan_no_edge"] = {
            "verdict": "real_for_current_pm_parity_definition",
            "scope": "polymarket_outcome_parity_discovery",
            "evidence": details,
            "why_it_matters": "scanned PM markets did not produce executable underround/overround candidates",
            "caveat": "may be a strategy-definition limitation if all executable complement sums are exactly neutral",
        }

    if "single_venue_quote_book_freshness_not_ready" in single_blockers:
        details = _as_dict(single_details, "single_venue_quote_book_freshness_not_ready")
        assessments["single_venue_quote_book_freshness_not_ready"] = {
            "verdict": "real_evidence_quality_blocker",
            "scope": "paper_funnel_safety",
            "evidence": details,
            "why_it_matters": "stale quote/book timestamps can turn apparent edge into unreplayable/illusory edge",
            "caveat": "could clear after a fresh reprobe; not necessarily a durable market blocker",
        }

    if "single_venue_execution_replay_no_fill_qualified_rows" in single_blockers:
        details = _as_dict(single_details, "single_venue_execution_replay_no_fill_qualified_rows")
        assessments["single_venue_execution_replay_no_fill_qualified_rows"] = {
            "verdict": "real_but_downstream_evidence_gap",
            "scope": "paper_funnel_safety",
            "evidence": details,
            "why_it_matters": "paper review needs at least one deterministic fill-qualified replay row",
            "caveat": "usually follows from no candidates or stale quotes; fix upstream discovery/freshness first",
        }

    cross_venue_only = sorted(
        blocker
        for blocker in decision_blockers
        if blocker in {"no_exact_cross_venue_pairs", "no_trusted_probability_provenance", "fee_provenance_not_ready", "no_positive_after_cost_ev"}
    )
    if cross_venue_only:
        assessments["cross_venue_decision_review_blockers"] = {
            "verdict": "real_for_locked_cross_venue_arb_but_not_primary_single_venue_blocker",
            "scope": "cross_venue_observe_tuning",
            "evidence": {"blockers": cross_venue_only},
            "why_it_matters": "locked PM↔HL arbitrage still needs exact equivalence, provenance, fees, and positive after-cost EV",
            "caveat": "these should not block the current single-venue-first discovery track",
        }

    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "blocker_assessments": assessments,
        "real_profit_blockers": [
            key for key, value in assessments.items() if str(value.get("verdict", "")).startswith("real")
        ],
        "likely_overcautious_for_single_venue_first": [
            key for key, value in assessments.items() if "not_primary_single_venue" in str(value.get("verdict", ""))
        ],
        "recommended_next_action": "expand_or_recalibrate_polymarket_parity_discovery",
    }


def _build_overcaution_audit_candidates(
    *,
    blockers: list[str],
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    hyperliquid_probability: Mapping[str, Any],
    cycle_summary: Mapping[str, Any],
) -> list[str]:
    candidates: list[str] = []
    non_exact_reasons = _as_dict(cross_venue_outcome_arbitrage, "non_exact_reason_counts")
    if "no_exact_cross_venue_pairs" in blockers and any(
        int(non_exact_reasons.get(reason, 0) or 0) > 0
        for reason in ("missing_target_price", "missing_underlying", "missing_expiry", "missing_settlement_source")
    ):
        candidates.append("would_pass_if_exactness_parser_repaired")
    if "no_trusted_probability_provenance" in blockers and _as_dict(
        hyperliquid_probability, "unavailable_reason_counts"
    ):
        candidates.append("would_pass_if_probability_provenance_available")
    if "fee_provenance_not_ready" in blockers:
        candidates.append("would_pass_if_fee_verified")
    if "quote_book_freshness_not_ready" in blockers and _as_dict(cycle_summary, "quote_book_freshness_row_issue_counts"):
        candidates.append("would_pass_if_fresh_reprobe_available")
    if "execution_replay_no_fill_qualified_rows" in blockers:
        candidates.append("would_pass_if_fill_replay_available")
    return candidates



def _build_decision_review(
    *,
    cross_venue_outcome_arbitrage: Mapping[str, Any],
    cross_venue_ev: Mapping[str, Any],
    hyperliquid_probability: Mapping[str, Any],
    cycle_summary: Mapping[str, Any],
    shadow_execution_replay: Mapping[str, Any],
) -> dict[str, Any]:
    blockers: list[str] = []

    exact_pair_count = _as_int(cross_venue_outcome_arbitrage, "exact_pair_count")
    source_exact_pair_count = _as_int(cross_venue_ev, "source_exact_pair_count")
    if exact_pair_count <= 0 and source_exact_pair_count <= 0:
        blockers.append("no_exact_cross_venue_pairs")

    if _as_int(hyperliquid_probability, "probability_provenance_ready_count") <= 0:
        blockers.append("no_trusted_probability_provenance")

    fee_ready = bool(cross_venue_outcome_arbitrage.get("fee_provenance_ready", False))
    if (
        not fee_ready
        or _as_int(cross_venue_outcome_arbitrage, "fee_provenance_blocked_count") > 0
        or _as_int(cross_venue_ev, "fee_provenance_blocked_count") > 0
    ):
        blockers.append("fee_provenance_not_ready")

    if (
        not bool(cycle_summary.get("quote_book_freshness_ready", False))
        or bool(cycle_summary.get("quote_book_freshness_row_issue_counts"))
        or _as_int(shadow_execution_replay, "quote_freshness_blocked_count") > 0
    ):
        blockers.append("quote_book_freshness_not_ready")

    if _as_int(cycle_summary, "execution_replay_fill_qualified_count") <= 0:
        blockers.append("execution_replay_no_fill_qualified_rows")

    if _as_int(cross_venue_ev, "positive_after_cost_count") <= 0:
        blockers.append("no_positive_after_cost_ev")

    if _as_int(cycle_summary, "live_submit_attempts_in_cycle") > 0 or _as_int(cycle_summary, "executions_submitted") > 0:
        blockers.append("unexpected_live_execution_activity")

    status = "blocked_before_observe_tuning_review" if blockers else "ready_for_observe_tuning_review"
    overcaution_audit_candidates = _build_overcaution_audit_candidates(
        blockers=blockers,
        cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
        hyperliquid_probability=hyperliquid_probability,
        cycle_summary=cycle_summary,
    )
    return {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_execution_authorized": False,
        "runtime_policy_changed": False,
        "status": status,
        "can_tune_observe_thresholds": not blockers,
        "can_review_for_paper_monetization": not blockers,
        "blockers": blockers,
        "overcaution_audit_candidates": overcaution_audit_candidates,
        "counterfactuals_not_for_runtime_policy": True,
        "recommended_next_action": (
            "fix_evidence_blockers_before_threshold_tuning"
            if blockers
            else "review_thresholds_in_advisory_mode_only"
        ),
    }

def build_summary(artifacts_dir: Path) -> dict[str, Any]:
    outcome_path = _latest(artifacts_dir, "cross-venue-outcome-arbitrage-cycle-*.json")
    ev_path = _latest(artifacts_dir, "cross-venue-ev-cycle-*.json")
    probability_path = _latest(artifacts_dir, "hyperliquid-probability-cycle-*.json")
    polymarket_outcome_parity_path = _latest(artifacts_dir, "polymarket-outcome-parity-cycle-*.json")
    hyperliquid_parity_path = _latest(artifacts_dir, "hyperliquid-parity-cycle-*.json")
    polymarket_constraint_graph_path = _latest(artifacts_dir, "polymarket-constraint-graph-cycle-*.json")
    polymarket_constraint_graph_source_rows_path = _latest(
        artifacts_dir,
        "polymarket-constraint-graph-source-rows-cycle-*.json",
    )
    prediction_market_alpha_map_path = _latest(artifacts_dir, "prediction-market-alpha-map-cycle-*.json")
    broad_same_venue_reprobe_path = _latest(artifacts_dir, "broad-same-venue-reprobe-cycle-*.json")
    forecast_scorecard_repair_path = _latest(artifacts_dir, "forecast-scorecard-repair-cycle-*.json")
    shadow_replay_path = _latest(artifacts_dir, "shadow-execution-replay-cycle-*.json")
    paper_canary_execution_path = _latest(artifacts_dir, "paper-only-canary-execution-*.json")
    paper_markout_reprobe_path = _latest(artifacts_dir, "paper-markout-reprobe-*.json")
    cycle_path = _latest_cycle_artifact(artifacts_dir)

    outcome = _read_json(outcome_path)
    ev = _read_json(ev_path)
    probability = _read_json(probability_path)
    polymarket_outcome_parity = _read_json(polymarket_outcome_parity_path)
    hyperliquid_parity = _read_json(hyperliquid_parity_path)
    polymarket_constraint_graph_payload = _read_json(polymarket_constraint_graph_path)
    polymarket_constraint_graph_source_rows_payload = _read_json(polymarket_constraint_graph_source_rows_path)
    prediction_market_alpha_map_payload = _read_json(prediction_market_alpha_map_path)
    broad_same_venue_reprobe_payload = _read_json(broad_same_venue_reprobe_path)
    forecast_scorecard_repair_payload = _read_json(forecast_scorecard_repair_path)
    shadow_replay = _read_json(shadow_replay_path)
    paper_canary_execution_payload = _read_json(paper_canary_execution_path)
    paper_markout_reprobe_payload = _read_json(paper_markout_reprobe_path)
    paper_canary_execution_history = _read_paper_canary_execution_history(artifacts_dir)
    paper_markout_reprobe_history = _read_paper_markout_reprobe_history(artifacts_dir)
    cycle = _read_json(cycle_path)
    shadow_replay_summary = _as_dict(shadow_replay, "summary")

    cross_venue_outcome_arbitrage = {
        "candidate_pair_count": _as_int(outcome, "candidate_pair_count"),
        "pair_count": _as_int(outcome, "pair_count"),
        "prefiltered_pair_count": _as_int(outcome, "prefiltered_pair_count"),
        "prefilter_blocker_counts": _as_dict(outcome, "prefilter_blocker_counts"),
        "exact_pair_count": _as_int(outcome, "exact_pair_count"),
        "opportunity_count": _as_int(outcome, "opportunity_count"),
        "row_count": _as_int(outcome, "row_count"),
        "blocked_reason_counts": _as_dict(outcome, "blocked_reason_counts"),
        "non_exact_reason_counts": _as_dict(outcome, "non_exact_reason_counts"),
        "non_exact_reason_samples": _non_exact_reason_samples(outcome),
        "fee_state_counts": _as_dict(outcome, "fee_state_counts"),
        "fee_provenance_ready": bool(outcome.get("fee_provenance_ready", False)),
        "fee_provenance_blocked_count": _as_int(outcome, "fee_provenance_blocked_count"),
    }
    cross_venue_ev = {
        "source_pair_count": _as_int(ev, "source_pair_count"),
        "source_exact_pair_count": _as_int(ev, "source_exact_pair_count"),
        "ev_available_count": _as_int(ev, "ev_available_count"),
        "positive_after_cost_count": _as_int(ev, "positive_after_cost_count"),
        "source_blocked_reason_counts": _as_dict(ev, "source_blocked_reason_counts"),
        "coverage_reason_counts": _as_dict(ev, "coverage_reason_counts"),
        "fee_state_counts": _as_dict(ev, "fee_state_counts"),
        "fee_provenance_blocked_count": _as_int(ev, "fee_provenance_blocked_count"),
        "requires_fee_provenance": bool(ev.get("requires_fee_provenance", False)),
    }
    hyperliquid_probability = {
        "available_count": _as_int(probability, "available_count"),
        "unavailable_reason_counts": _as_dict(probability, "unavailable_reason_counts"),
        "probability_provenance_ready_count": _as_int(probability, "probability_provenance_ready_count"),
        "probability_input_source_counts": _as_dict(probability, "probability_input_source_counts"),
        "runtime_policy_probability_bridge_enabled": bool(
            probability.get("runtime_policy_probability_bridge_enabled", False)
        ),
    }
    cycle_summary = {
        "cycle_id": _as_int(cycle, "cycle_id"),
        "scanned_hypotheses": _as_int(cycle, "scanned_hypotheses"),
        "proposed_candidates": _as_int(cycle, "proposed"),
        "rejected_candidates": _as_int(cycle, "rejected"),
        "promoted_candidates": _as_int(cycle, "promoted"),
        "discovery_discovered_total": _as_int(cycle, "discovery_discovered_total"),
        "discovery_usable_bundle_total": _as_int(cycle, "discovery_usable_bundle_total"),
        "discovery_usable_bundle_shortfall": _as_int(cycle, "discovery_usable_bundle_shortfall"),
        "discovery_universe_complete": bool(cycle.get("discovery_universe_complete", False)),
        "discovery_universe_blockers": cycle.get("discovery_universe_blockers", []),
        "discovery_drop_reason_counts": _as_dict(cycle, "discovery_drop_reason_counts"),
        "rejection_diagnostics_governance_reason_counts": _as_dict(
            cycle, "rejection_diagnostics_governance_reason_counts"
        ),
        "rejection_diagnostics_promotion_block_reason_counts": _as_dict(
            cycle, "rejection_diagnostics_promotion_block_reason_counts"
        ),
        "phase4_ev_blocker_counts": _as_dict(cycle, "phase4_ev_blocker_counts"),
        "scan_family_counts": _as_dict(cycle, "scan_family_counts"),
        "polymarket_outcome_parity_scanned_row_count": _as_int(
            cycle, "polymarket_outcome_parity_scanned_row_count"
        ),
        "polymarket_outcome_parity_scanned_market_count": _as_int(
            cycle, "polymarket_outcome_parity_scanned_market_count"
        ),
        "polymarket_outcome_parity_no_edge_row_count": _as_int(
            cycle, "polymarket_outcome_parity_no_edge_row_count"
        ),
        "polymarket_outcome_parity_no_edge_reason_counts": _polymarket_no_edge_reason_counts(cycle),
        "polymarket_outcome_parity_scan_max_abs_gap_bps": _as_float(
            cycle, "polymarket_outcome_parity_scan_max_abs_gap_bps"
        ),
        "polymarket_outcome_parity_scan_total_book_depth_notional": _as_float(
            cycle, "polymarket_outcome_parity_scan_total_book_depth_notional"
        ),
        "polymarket_outcome_parity_scan_source_type_counts": _as_dict(
            cycle, "polymarket_outcome_parity_scan_source_type_counts"
        ),
        "quote_book_freshness_ready": bool(cycle.get("quote_book_freshness_ready", False)),
        "quote_book_freshness_row_issue_counts": _as_dict(cycle, "quote_book_freshness_row_issue_counts"),
        "forecast_probability_available_count": _as_int(cycle, "advisory_forecast_probability_available_count"),
        "forecast_probability_unavailable_reason_counts": _as_dict(
            cycle, "advisory_forecast_probability_unavailable_reason_counts"
        ),
        "shadow_calibrated_forecast_probability": {
            "candidate_count": _as_int(cycle, "shadow_calibrated_forecast_probability_candidate_count"),
            "shadow_accepted_count": _as_int(
                cycle, "shadow_calibrated_forecast_probability_shadow_accepted_count"
            ),
            "source_counts": _as_dict(cycle, "shadow_calibrated_forecast_probability_source_counts"),
            "segment_counts": _as_dict(cycle, "shadow_calibrated_forecast_probability_segment_counts"),
            "gap_reduction_total": _as_float(
                cycle, "shadow_calibrated_forecast_probability_gap_reduction_total"
            ),
            "not_for_runtime_policy": True,
        },
        "execution_replay_total_count": _as_int(cycle, "execution_replay_total_count"),
        "execution_replay_fill_qualified_count": _as_int(cycle, "execution_replay_fill_qualified_count"),
        "shadow_pnl_observation_count": _as_int(cycle, "shadow_pnl_observation_count"),
        "live_submit_attempts_in_cycle": _as_int(cycle, "live_submit_attempts_in_cycle"),
        "executions_submitted": _as_int(cycle, "executions_submitted"),
    }
    shadow_execution_replay = {
        "quote_freshness_blocked_count": _as_int(
            shadow_replay_summary,
            "execution_replay_quote_freshness_blocked_count",
        ),
        "quote_from_future_count": _as_int(shadow_replay_summary, "execution_replay_quote_from_future_count"),
        "quote_stale_count": _as_int(shadow_replay_summary, "execution_replay_quote_stale_count"),
        "quote_age_missing_count": _as_int(
            shadow_replay_summary,
            "execution_replay_quote_age_missing_count",
        ),
        "quote_freshness_reason_counts": _as_dict(
            shadow_replay_summary,
            "execution_replay_quote_freshness_reason_counts",
        ),
    }
    broad_same_venue_discovery = _build_broad_same_venue_discovery(cycle)
    single_venue_inefficiency = _build_single_venue_inefficiency(
        cycle_summary=cycle_summary,
        polymarket_outcome_parity=polymarket_outcome_parity,
        hyperliquid_parity=hyperliquid_parity,
    )
    single_venue_evidence_quality = _build_single_venue_evidence_quality(single_venue_inefficiency)
    decision_review = _build_decision_review(
        cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
        cross_venue_ev=cross_venue_ev,
        hyperliquid_probability=hyperliquid_probability,
        cycle_summary=cycle_summary,
        shadow_execution_replay=shadow_execution_replay,
    )
    single_venue_paper_review = _build_single_venue_paper_review(
        single_venue_inefficiency=single_venue_inefficiency,
        cycle_summary=cycle_summary,
        shadow_execution_replay=shadow_execution_replay,
    )
    edge_funnel = _build_edge_funnel(
        cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
        cross_venue_ev=cross_venue_ev,
        hyperliquid_probability=hyperliquid_probability,
        single_venue_inefficiency=single_venue_inefficiency,
        cycle_summary=cycle_summary,
    )
    profit_blocker_research = _build_profit_blocker_research(
        decision_review=decision_review,
        single_venue_paper_review=single_venue_paper_review,
    )
    fresh_cycle_analysis = _build_fresh_cycle_analysis(
        cycle_summary=cycle_summary,
        single_venue_inefficiency=single_venue_inefficiency,
        single_venue_paper_review=single_venue_paper_review,
        decision_review=decision_review,
    )
    same_venue_candidate_audit = _build_same_venue_candidate_audit(cycle_summary)
    polymarket_constraint_graph = {
        "artifact_present": bool(polymarket_constraint_graph_payload),
        "source_row_count": _as_int(
            polymarket_constraint_graph_payload,
            "source_row_count",
        )
        or _as_int(cycle, "polymarket_constraint_graph_source_row_count"),
        "candidate_count": _as_int(polymarket_constraint_graph_payload, "candidate_count"),
        "no_edge_count": _as_int(polymarket_constraint_graph_payload, "no_edge_count"),
        "blocked_count": _as_int(polymarket_constraint_graph_payload, "blocked_count"),
        "blocker_counts": _as_dict(polymarket_constraint_graph_payload, "blocker_counts"),
        "blocked_rows": _safe_constraint_graph_blocked_rows(polymarket_constraint_graph_payload.get("blocked_rows", [])),
        "no_edge_rows": _safe_constraint_graph_no_edge_rows(polymarket_constraint_graph_payload.get("no_edge_rows", [])),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    constraint_graph_resolution_source_provenance_repair_package = (
        _build_constraint_graph_resolution_source_provenance_repair_package(
            polymarket_constraint_graph=polymarket_constraint_graph,
            polymarket_constraint_graph_source_rows=polymarket_constraint_graph_source_rows_payload,
        )
    )
    prediction_market_alpha_map = _build_prediction_market_alpha_map_summary(prediction_market_alpha_map_payload)
    broad_same_venue_reprobe = _build_broad_same_venue_reprobe_summary(broad_same_venue_reprobe_payload)
    same_venue_reprobe_repair_queue = _build_same_venue_reprobe_repair_queue(
        broad_same_venue_reprobe,
        source_payload=broad_same_venue_reprobe_payload,
        limit=1000,
    )
    oos_window_stability = _build_oos_window_stability_summary(cycle)
    forecast_policy_pnl_counterfactual = _build_forecast_policy_pnl_counterfactual_summary(cycle)
    forecast_scorecard_repair = _build_forecast_scorecard_repair_summary(forecast_scorecard_repair_payload)
    single_venue_fv_repair_frontier = _build_single_venue_fv_repair_frontier(
        broad_same_venue_reprobe=broad_same_venue_reprobe,
        forecast_scorecard_repair=forecast_scorecard_repair,
    )
    base_single_venue_strict_fv_promotion_gate = _build_strict_fv_promotion_gate(
        broad_same_venue_reprobe=broad_same_venue_reprobe,
        forecast_scorecard_repair=forecast_scorecard_repair,
    )
    single_venue_offline_fv_strict_gate_verification = _build_offline_fv_strict_gate_verification(
        strict_fv_gate=base_single_venue_strict_fv_promotion_gate,
        forecast_scorecard_repair=forecast_scorecard_repair,
    )
    single_venue_strict_scorecard_acceptance_repair_package = _build_strict_scorecard_acceptance_repair_package(
        single_venue_offline_fv_strict_gate_verification
    )
    single_venue_strict_scorecard_materialization_audit = _build_strict_scorecard_materialization_audit(
        single_venue_strict_scorecard_acceptance_repair_package
    )
    single_venue_offline_strict_scorecard_artifact_package = _build_offline_strict_scorecard_artifact_package(
        single_venue_strict_scorecard_materialization_audit
    )
    single_venue_offline_after_cost_edge_verification_package = _build_offline_after_cost_edge_verification_package(
        single_venue_offline_strict_scorecard_artifact_package
    )
    single_venue_offline_after_cost_ev_revalidation_report = _build_offline_after_cost_ev_revalidation_report(
        single_venue_offline_after_cost_edge_verification_package
    )
    single_venue_positive_after_cost_edge_verification_report = _build_positive_after_cost_edge_verification_report(
        single_venue_offline_after_cost_ev_revalidation_report
    )
    single_venue_strict_fv_promotion_candidate_verification = _build_strict_fv_promotion_candidate_verification(
        strict_fv_gate=base_single_venue_strict_fv_promotion_gate,
        positive_after_cost_edge_verification_report=single_venue_positive_after_cost_edge_verification_report,
    )
    single_venue_strict_fv_gate_promotion_package = _build_strict_fv_gate_promotion_package(
        strict_fv_promotion_candidate_verification=single_venue_strict_fv_promotion_candidate_verification,
    )
    single_venue_strict_fv_promotion_gate = _build_promoted_strict_fv_gate(
        base_strict_fv_gate=base_single_venue_strict_fv_promotion_gate,
        strict_fv_gate_promotion_package=single_venue_strict_fv_gate_promotion_package,
    )
    single_venue_paper_only_monetization_shortlist_review_package = _build_paper_only_monetization_shortlist_review_package(
        single_venue_positive_after_cost_edge_verification_report
    )
    single_venue_manual_paper_review_authorization_boundary = _build_manual_paper_review_authorization_boundary(
        single_venue_paper_only_monetization_shortlist_review_package
    )
    single_venue_paper_only_canary_authorization_package = _build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary=single_venue_manual_paper_review_authorization_boundary,
        strict_fv_gate=single_venue_strict_fv_promotion_gate,
    )
    markout_payload = paper_markout_reprobe_payload if paper_markout_reprobe_payload.get("schema_version") == "paper_markout_reprobe_v1" else cycle
    paper_canary_execution_evidence_package = _build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_artifact=paper_canary_execution_payload,
        markout_cycle_payload=markout_payload,
    )
    paper_pnl_lcb_review_package = _build_paper_pnl_lcb_review_package(
        paper_canary_execution_evidence_package=paper_canary_execution_evidence_package,
    )
    paper_pnl_lcb_history_review_package = _build_paper_pnl_lcb_history_review_package(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_history=paper_canary_execution_history,
        paper_markout_reprobe_history=paper_markout_reprobe_history,
    )
    effective_paper_pnl_lcb_review_package = (
        paper_pnl_lcb_history_review_package
        if paper_pnl_lcb_history_review_package.get("review_ready") is True
        else paper_pnl_lcb_review_package
    )
    paper_candidate_quality_repair_plan = _build_paper_candidate_quality_repair_plan(
        effective_paper_pnl_lcb_review_package
    )
    single_venue_paper_only_canary_authorization_package = _build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary=single_venue_manual_paper_review_authorization_boundary,
        strict_fv_gate=single_venue_strict_fv_promotion_gate,
        paper_candidate_quality_repair_plan=paper_candidate_quality_repair_plan,
    )
    fresh_paper_sample_expansion_diagnostics = _build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_artifact=paper_canary_execution_payload,
        paper_canary_execution_evidence_package=paper_canary_execution_evidence_package,
        paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
        paper_canary_execution_history=paper_canary_execution_history,
    )
    fresh_payload_candidate_expansion_plan = _build_fresh_payload_candidate_expansion_plan(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_artifact=paper_canary_execution_payload,
        fresh_paper_sample_expansion_diagnostics=fresh_paper_sample_expansion_diagnostics,
    )
    post_quarantine_candidate_pool_repair_package = _build_post_quarantine_candidate_pool_repair_package(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_candidate_quality_repair_plan=paper_candidate_quality_repair_plan,
        forecast_scorecard_repair=forecast_scorecard_repair,
        same_venue_reprobe_repair_queue=same_venue_reprobe_repair_queue,
    )
    non_quarantined_family_offline_recalibration_package = _build_non_quarantined_family_offline_recalibration_package(
        post_quarantine_candidate_pool_repair_package=post_quarantine_candidate_pool_repair_package,
    )
    non_quarantined_family_offline_recalibration_experiment_results_package = (
        _build_non_quarantined_family_offline_recalibration_experiment_results_package(
            non_quarantined_family_offline_recalibration_package=non_quarantined_family_offline_recalibration_package,
        )
    )
    non_quarantined_recalibration_residual_gap_repair_package = (
        _build_non_quarantined_recalibration_residual_gap_repair_package(
            non_quarantined_family_offline_recalibration_experiment_results_package=(
                non_quarantined_family_offline_recalibration_experiment_results_package
            ),
        )
    )
    non_quarantined_residual_gap_repair_proof_disproof_package = (
        _build_non_quarantined_residual_gap_repair_proof_disproof_package(
            non_quarantined_recalibration_residual_gap_repair_package=(
                non_quarantined_recalibration_residual_gap_repair_package
            ),
        )
    )
    kill_or_alternate_family_discovery_decision_package = (
        _build_kill_or_alternate_family_discovery_decision_package(
            non_quarantined_residual_gap_repair_proof_disproof_package=(
                non_quarantined_residual_gap_repair_proof_disproof_package
            ),
            paper_candidate_quality_repair_plan=paper_candidate_quality_repair_plan,
            broad_same_venue_reprobe=broad_same_venue_reprobe,
            cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
            cross_venue_ev=cross_venue_ev,
        )
    )
    bounded_alternate_family_discovery_experiment_package = (
        _build_bounded_alternate_family_discovery_experiment_package(
            kill_or_alternate_family_discovery_decision_package=(
                kill_or_alternate_family_discovery_decision_package
            ),
            prediction_market_alpha_map=prediction_market_alpha_map,
            broad_same_venue_reprobe=broad_same_venue_reprobe,
        )
    )
    bounded_prediction_market_alpha_map_generation_package = (
        _build_bounded_prediction_market_alpha_map_generation_package(
            bounded_alternate_family_discovery_experiment_package=(
                bounded_alternate_family_discovery_experiment_package
            ),
            prediction_market_alpha_map=prediction_market_alpha_map,
            cross_venue_ev=ev,
            polymarket_constraint_graph=polymarket_constraint_graph,
            constraint_graph_resolution_source_provenance_repair_package=(
                constraint_graph_resolution_source_provenance_repair_package
            ),
            broad_same_venue_reprobe=broad_same_venue_reprobe,
        )
    )
    same_venue_reprobe_strict_fv_notional_spread_repair_package = (
        _build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
            same_venue_reprobe_repair_queue=same_venue_reprobe_repair_queue,
            bounded_prediction_market_alpha_map_generation_package=(
                bounded_prediction_market_alpha_map_generation_package
            ),
            forecast_scorecard_repair=forecast_scorecard_repair,
        )
    )
    bounded_prediction_market_alpha_map_generation_package = (
        _build_bounded_prediction_market_alpha_map_generation_package(
            bounded_alternate_family_discovery_experiment_package=(
                bounded_alternate_family_discovery_experiment_package
            ),
            prediction_market_alpha_map=prediction_market_alpha_map,
            cross_venue_ev=ev,
            polymarket_constraint_graph=polymarket_constraint_graph,
            constraint_graph_resolution_source_provenance_repair_package=(
                constraint_graph_resolution_source_provenance_repair_package
            ),
            broad_same_venue_reprobe=broad_same_venue_reprobe,
            same_venue_reprobe_strict_fv_notional_spread_repair_package=(
                same_venue_reprobe_strict_fv_notional_spread_repair_package
            ),
        )
    )
    prediction_market_alpha_family_expansion_package = (
        _build_prediction_market_alpha_family_expansion_package(
            bounded_prediction_market_alpha_map_generation_package=(
                bounded_prediction_market_alpha_map_generation_package
            ),
            cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
            cross_venue_ev=cross_venue_ev,
            hyperliquid_probability=hyperliquid_probability,
        )
    )
    cross_venue_alpha_family_repair_package = _build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package=prediction_market_alpha_family_expansion_package,
        cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage | {"rows": outcome.get("rows", [])},
        cross_venue_ev=cross_venue_ev,
        hyperliquid_probability=hyperliquid_probability,
    )
    same_venue_after_repair_revalidation_package = _build_same_venue_after_repair_revalidation_package(
        same_venue_reprobe_strict_fv_notional_spread_repair_package=(
            same_venue_reprobe_strict_fv_notional_spread_repair_package
        ),
    )
    trading_readiness_blocker_burndown = _build_trading_readiness_blocker_burndown(
        strict_fv_gate=single_venue_strict_fv_promotion_gate,
        manual_paper_review_authorization_boundary=single_venue_manual_paper_review_authorization_boundary,
        positive_after_cost_edge_verification_report=single_venue_positive_after_cost_edge_verification_report,
        strict_fv_promotion_candidate_verification=single_venue_strict_fv_promotion_candidate_verification,
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_evidence_package=paper_canary_execution_evidence_package,
        paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
    )
    tiny_live_prep_manifest_package = _build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_evidence_package=paper_canary_execution_evidence_package,
        paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
    )
    capital_prefunding_readiness_package = _build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        trading_readiness_blocker_burndown=trading_readiness_blocker_burndown,
        paper_canary_execution_evidence_package=paper_canary_execution_evidence_package,
        paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
        tiny_live_prep_manifest_package=tiny_live_prep_manifest_package,
    )
    funding_approval_boundary_package = _build_funding_approval_boundary_package(
        capital_prefunding_readiness_package=capital_prefunding_readiness_package,
        tiny_live_prep_manifest_package=tiny_live_prep_manifest_package,
    )
    live_submit_approval_boundary_package = _build_live_submit_approval_boundary_package(
        funding_approval_boundary_package=funding_approval_boundary_package,
        capital_prefunding_readiness_package=capital_prefunding_readiness_package,
        tiny_live_prep_manifest_package=tiny_live_prep_manifest_package,
    )
    money_extraction_blocker_plan = _build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown=trading_readiness_blocker_burndown,
        paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
        fresh_paper_sample_expansion_diagnostics=fresh_paper_sample_expansion_diagnostics,
        fresh_payload_candidate_expansion_plan=fresh_payload_candidate_expansion_plan,
        paper_candidate_quality_repair_plan=paper_candidate_quality_repair_plan,
        post_quarantine_candidate_pool_repair_package=post_quarantine_candidate_pool_repair_package,
        non_quarantined_family_offline_recalibration_package=non_quarantined_family_offline_recalibration_package,
        non_quarantined_family_offline_recalibration_experiment_results_package=(
            non_quarantined_family_offline_recalibration_experiment_results_package
        ),
        non_quarantined_recalibration_residual_gap_repair_package=(
            non_quarantined_recalibration_residual_gap_repair_package
        ),
        non_quarantined_residual_gap_repair_proof_disproof_package=(
            non_quarantined_residual_gap_repair_proof_disproof_package
        ),
        kill_or_alternate_family_discovery_decision_package=(
            kill_or_alternate_family_discovery_decision_package
        ),
        bounded_alternate_family_discovery_experiment_package=(
            bounded_alternate_family_discovery_experiment_package
        ),
        bounded_prediction_market_alpha_map_generation_package=(
            bounded_prediction_market_alpha_map_generation_package
        ),
        same_venue_reprobe_strict_fv_notional_spread_repair_package=(
            same_venue_reprobe_strict_fv_notional_spread_repair_package
        ),
        constraint_graph_resolution_source_provenance_repair_package=(
            constraint_graph_resolution_source_provenance_repair_package
        ),
        prediction_market_alpha_family_expansion_package=prediction_market_alpha_family_expansion_package,
        cross_venue_alpha_family_repair_package=cross_venue_alpha_family_repair_package,
        broad_same_venue_reprobe=broad_same_venue_reprobe,
        cross_venue_outcome_arbitrage=cross_venue_outcome_arbitrage,
        cross_venue_ev=cross_venue_ev,
        tiny_live_prep_manifest_package=tiny_live_prep_manifest_package,
        capital_prefunding_readiness_package=capital_prefunding_readiness_package,
    )
    existential_monetization_status = _build_existential_monetization_status(
        money_extraction_blocker_plan=money_extraction_blocker_plan,
        effective_paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
        kill_or_alternate_family_discovery_decision_package=(
            kill_or_alternate_family_discovery_decision_package
        ),
        bounded_prediction_market_alpha_map_generation_package=(
            bounded_prediction_market_alpha_map_generation_package
        ),
        same_venue_reprobe_strict_fv_notional_spread_repair_package=(
            same_venue_reprobe_strict_fv_notional_spread_repair_package
        ),
        constraint_graph_resolution_source_provenance_repair_package=(
            constraint_graph_resolution_source_provenance_repair_package
        ),
        polymarket_constraint_graph=polymarket_constraint_graph,
        prediction_market_alpha_map=prediction_market_alpha_map,
        same_venue_reprobe_repair_queue=same_venue_reprobe_repair_queue,
    )
    money_printing_readiness_report = _build_money_printing_readiness_report(
        existential_monetization_status=existential_monetization_status,
        money_extraction_blocker_plan=money_extraction_blocker_plan,
        effective_paper_pnl_lcb_review_package=effective_paper_pnl_lcb_review_package,
        same_venue_after_repair_revalidation_package=same_venue_after_repair_revalidation_package,
        live_submit_approval_boundary_package=live_submit_approval_boundary_package,
        funding_approval_boundary_package=funding_approval_boundary_package,
    )
    plan_compliance = _build_plan_compliance(
        strict_fv_gate=single_venue_strict_fv_promotion_gate,
        broad_same_venue_reprobe=broad_same_venue_reprobe,
        forecast_scorecard_repair=forecast_scorecard_repair,
        offline_fv_strict_gate_verification=single_venue_offline_fv_strict_gate_verification,
        strict_scorecard_acceptance_repair_package=single_venue_strict_scorecard_acceptance_repair_package,
        strict_scorecard_materialization_audit=single_venue_strict_scorecard_materialization_audit,
        offline_strict_scorecard_artifact_package=single_venue_offline_strict_scorecard_artifact_package,
        offline_after_cost_edge_verification_package=single_venue_offline_after_cost_edge_verification_package,
        offline_after_cost_ev_revalidation_report=single_venue_offline_after_cost_ev_revalidation_report,
        positive_after_cost_edge_verification_report=single_venue_positive_after_cost_edge_verification_report,
        paper_only_shortlist_review_package=single_venue_paper_only_monetization_shortlist_review_package,
        manual_paper_review_authorization_boundary=single_venue_manual_paper_review_authorization_boundary,
        paper_only_canary_authorization_package=single_venue_paper_only_canary_authorization_package,
        paper_canary_execution_evidence_package=paper_canary_execution_evidence_package,
        paper_candidate_quality_repair_plan=paper_candidate_quality_repair_plan,
    )
    single_venue_economics_governance_funnel = _build_single_venue_economics_governance_funnel(
        cycle_summary,
        cycle_payload=cycle,
    )
    paper_only_monetization_shortlist_package = _build_paper_only_monetization_shortlist_package(
        single_venue_economics_governance_funnel=single_venue_economics_governance_funnel,
        broad_same_venue_reprobe=broad_same_venue_reprobe,
        oos_window_stability=oos_window_stability,
    )

    return {
        "artifacts_dir": str(artifacts_dir),
        "latest_artifacts": {
            "cycle": cycle_path.name if cycle_path else None,
            "cross_venue_outcome_arbitrage": outcome_path.name if outcome_path else None,
            "cross_venue_ev": ev_path.name if ev_path else None,
            "hyperliquid_probability": probability_path.name if probability_path else None,
            "polymarket_outcome_parity": polymarket_outcome_parity_path.name if polymarket_outcome_parity_path else None,
            "hyperliquid_parity": hyperliquid_parity_path.name if hyperliquid_parity_path else None,
            "polymarket_constraint_graph": polymarket_constraint_graph_path.name if polymarket_constraint_graph_path else None,
            "polymarket_constraint_graph_source_rows": (
                polymarket_constraint_graph_source_rows_path.name
                if polymarket_constraint_graph_source_rows_path
                else None
            ),
            "prediction_market_alpha_map": prediction_market_alpha_map_path.name if prediction_market_alpha_map_path else None,
            "broad_same_venue_reprobe": broad_same_venue_reprobe_path.name if broad_same_venue_reprobe_path else None,
            "forecast_scorecard_repair": forecast_scorecard_repair_path.name if forecast_scorecard_repair_path else None,
            "shadow_execution_replay": shadow_replay_path.name if shadow_replay_path else None,
            "paper_canary_execution": paper_canary_execution_path.name if paper_canary_execution_path else None,
            "paper_markout_reprobe": paper_markout_reprobe_path.name if paper_markout_reprobe_path else None,
        },
        "cross_venue_outcome_arbitrage": cross_venue_outcome_arbitrage,
        "cross_venue_ev": cross_venue_ev,
        "hyperliquid_probability": hyperliquid_probability,
        "single_venue_inefficiency": single_venue_inefficiency,
        "single_venue_evidence_quality": single_venue_evidence_quality,
        "cycle_summary": cycle_summary,
        "shadow_execution_replay": shadow_execution_replay,
        "edge_funnel": edge_funnel,
        "single_venue_paper_review": single_venue_paper_review,
        "decision_review": decision_review,
        "profit_blocker_research": profit_blocker_research,
        "fresh_cycle_analysis": fresh_cycle_analysis,
        "same_venue_candidate_audit": same_venue_candidate_audit,
        "broad_same_venue_discovery": broad_same_venue_discovery,
        "polymarket_constraint_graph": polymarket_constraint_graph,
        "constraint_graph_resolution_source_provenance_repair_package": (
            constraint_graph_resolution_source_provenance_repair_package
        ),
        "broad_same_venue_reprobe": broad_same_venue_reprobe,
        "same_venue_reprobe_repair_queue": same_venue_reprobe_repair_queue,
        "forecast_policy_pnl_counterfactual": forecast_policy_pnl_counterfactual,
        "oos_window_stability": oos_window_stability,
        "forecast_scorecard_repair": forecast_scorecard_repair,
        "single_venue_fv_repair_frontier": single_venue_fv_repair_frontier,
        "single_venue_strict_fv_promotion_gate": single_venue_strict_fv_promotion_gate,
        "single_venue_offline_fv_strict_gate_verification": single_venue_offline_fv_strict_gate_verification,
        "single_venue_strict_scorecard_acceptance_repair_package": single_venue_strict_scorecard_acceptance_repair_package,
        "single_venue_strict_scorecard_materialization_audit": single_venue_strict_scorecard_materialization_audit,
        "single_venue_offline_strict_scorecard_artifact_package": single_venue_offline_strict_scorecard_artifact_package,
        "single_venue_offline_after_cost_edge_verification_package": single_venue_offline_after_cost_edge_verification_package,
        "single_venue_offline_after_cost_ev_revalidation_report": single_venue_offline_after_cost_ev_revalidation_report,
        "single_venue_positive_after_cost_edge_verification_report": single_venue_positive_after_cost_edge_verification_report,
        "single_venue_strict_fv_promotion_candidate_verification": single_venue_strict_fv_promotion_candidate_verification,
        "single_venue_strict_fv_gate_promotion_package": single_venue_strict_fv_gate_promotion_package,
        "single_venue_paper_only_monetization_shortlist_review_package": single_venue_paper_only_monetization_shortlist_review_package,
        "single_venue_manual_paper_review_authorization_boundary": single_venue_manual_paper_review_authorization_boundary,
        "single_venue_paper_only_canary_authorization_package": single_venue_paper_only_canary_authorization_package,
        "trading_readiness_blocker_burndown": trading_readiness_blocker_burndown,
        "paper_canary_execution_evidence_package": paper_canary_execution_evidence_package,
        "fresh_paper_sample_expansion_diagnostics": fresh_paper_sample_expansion_diagnostics,
        "fresh_payload_candidate_expansion_plan": fresh_payload_candidate_expansion_plan,
        "post_quarantine_candidate_pool_repair_package": post_quarantine_candidate_pool_repair_package,
        "non_quarantined_family_offline_recalibration_package": non_quarantined_family_offline_recalibration_package,
        "non_quarantined_family_offline_recalibration_experiment_results_package": (
            non_quarantined_family_offline_recalibration_experiment_results_package
        ),
        "non_quarantined_recalibration_residual_gap_repair_package": (
            non_quarantined_recalibration_residual_gap_repair_package
        ),
        "non_quarantined_residual_gap_repair_proof_disproof_package": (
            non_quarantined_residual_gap_repair_proof_disproof_package
        ),
        "kill_or_alternate_family_discovery_decision_package": (
            kill_or_alternate_family_discovery_decision_package
        ),
        "bounded_alternate_family_discovery_experiment_package": (
            bounded_alternate_family_discovery_experiment_package
        ),
        "bounded_prediction_market_alpha_map_generation_package": (
            bounded_prediction_market_alpha_map_generation_package
        ),
        "prediction_market_alpha_family_expansion_package": prediction_market_alpha_family_expansion_package,
        "cross_venue_alpha_family_repair_package": cross_venue_alpha_family_repair_package,
        "same_venue_reprobe_strict_fv_notional_spread_repair_package": (
            same_venue_reprobe_strict_fv_notional_spread_repair_package
        ),
        "same_venue_after_repair_revalidation_package": same_venue_after_repair_revalidation_package,
        "paper_candidate_quality_repair_plan": paper_candidate_quality_repair_plan,
        "paper_pnl_lcb_review_package": paper_pnl_lcb_review_package,
        "paper_pnl_lcb_history_review_package": paper_pnl_lcb_history_review_package,
        "effective_paper_pnl_lcb_review_package": effective_paper_pnl_lcb_review_package,
        "tiny_live_prep_manifest_package": tiny_live_prep_manifest_package,
        "capital_prefunding_readiness_package": capital_prefunding_readiness_package,
        "funding_approval_boundary_package": funding_approval_boundary_package,
        "live_submit_approval_boundary_package": live_submit_approval_boundary_package,
        "money_extraction_blocker_plan": money_extraction_blocker_plan,
        "existential_monetization_status": existential_monetization_status,
        "money_printing_readiness_report": money_printing_readiness_report,
        "plan_compliance": plan_compliance,
        "prediction_market_alpha_map": prediction_market_alpha_map,
        "single_venue_economics_governance_funnel": single_venue_economics_governance_funnel,
        "paper_only_monetization_shortlist_package": paper_only_monetization_shortlist_package,
        "safety": {
            "advisory_only": True,
            "live_authorized": False,
            "script_generates_signals": False,
        },
    }


def _show_paper_example() -> None:
    """Run the worked example from docs/methodology.md without reading any artifacts."""
    rows = [
        {
            "candidate_key": f"example-{index}",
            "market_id": f"example-{index}",
            "post_run_review_status": "paper_fill_simulated",
            "side": "buy",
            "simulated_fill_price": 0.50,
            "notional_usd": 1.0,
            "capacity_notional_p10": 1.0,
            "markout_price": quote,
            "markout_window_seconds": 60,
        }
        for index, quote in enumerate((0.49, 0.51, 0.51, 0.51, 0.51), 1)
    ]
    review = _build_paper_pnl_lcb_review_package(
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": True,
            "rows": rows,
        }
    )
    print("Synthetic example | Five simulated entries, no network or orders")
    print("Each entry uses $1 at $0.50. The next quote is observed after 60 seconds.")
    print("Entry   Quote   Change in value (USD, before fees)")
    for index, row in enumerate(rows, 1):
        pnl = _paper_row_pnl(row)
        if pnl is None:
            raise ValueError(f"Cannot calculate example row {index}")
        print(f"{index:>5}   {row['markout_price']:.2f}   {pnl:+.2f}")
    print(f"Mean {review['mean_paper_pnl']:+.5f} | Median {review['median_paper_pnl']:+.5f} USD")
    print(f"Lower bound {review['lower_confidence_bound']:+.5f} USD (minimum 0)")
    if "paper_pnl_lcb_negative" in review["blockers"]:
        print("STOP: the average is positive, but the lower bound is negative.")
    print("This illustrates one decision rule. The historical study used different data.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize current observe money-readiness blockers.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--artifacts-dir", type=Path, default=Path("data/observe/artifacts"))
    source.add_argument("--demo", action="store_true", help="Explain the paper review on five synthetic entries offline.")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    if args.demo:
        _show_paper_example()
        return 0
    summary = build_summary(args.artifacts_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2 if args.pretty else None, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
