from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.reporting.observe_analytics import build_observe_analytics_report

_SCHEMA_VERSION = 1
_DEFAULT_PLAN_PATH = Path("docs/plans/2026-05-13-central-alpha-factory-development-plan.md")
_DEFAULT_OBSERVE_STORAGE_DIR = Path("data/observe")

# This file is the first executable reporter after the central-plan baseline.
# Stage 0.1 and 0.2 are already represented by committed plan/pointer docs;
# Stage 0.3 has an executable status reporter; Stage 1.1 restarted clean
# observe-only collection; Stage 1.2 deployed the no-agent watchdog; Stage 1.3
# adds deterministic artifact retention/provenance; Stage 2.1 hardens
# Hyperliquid observe correctness and typed book telemetry; Stage 2.2 adds
# a Polymarket candidate/probe quality manifest that separates universe,
# quote shortlist, book probes, and executable evidence; Stage 2.3 hardens
# exact-equivalence taxonomy so title/shared-event similarity cannot produce
# EV/actionability counts; Stage 2.4 makes the coverage production-quality
# gate explicit with observed-vs-required counts and independent-day evidence;
# Stage 3.1 adds strict fee/source provenance so fallback/missing fees block
# positive-after-cost readiness; Stage 3.2 adds deterministic trusted
# probability evidence precedence so 0/1 placeholders cannot beat accepted
# advisory forecast probability; Stage 3.3 makes full after-cost EV
# completeness require quote freshness plus cost/capacity/probability evidence;
# Stage 3.4 makes EV governance/report summaries trust only complete,
# advisory-scoped economics evidence and fail closed otherwise; Stage 3.5
# hardens cross-venue EV artifacts so positive after-cost rows also require
# explicit fresh quote evidence; Stage 4.1 adds strict execution replay fields
# and loader skip counters for malformed replay evidence; Stage 4.2 makes
# markout/closeout evidence strict so pending/stale horizons are not zero-filled
# and resolved outcomes require finite closeout numerics; Stage 4.3 adds
# survival labels and blocker rollups by family/category/source; Stage 4.4
# feeds the strict survival funnel into dashboard/report output and blocks
# closeout success from skipping markout evidence; Stage 5.1 adds advisory-only
# strategy-family contracts and blocks promotion-review labels when contracts
# are missing, incomplete, or runtime-scoped; Stage 5.2 makes market-baseline
# and capped hybrid-delta calibration repairs explicit offline shadow trials
# with Brier/log-loss/after-cost blockers before any gate relaxation; Stage 5.3
# requires trusted category/source provenance and blocks title/heuristic or
# missing category-source metadata from category-level promotion; Stage 5.4
# exposes per-category family rows/LCB/entropy and blocks broad positives that
# hide sparse or non-positive category subsegments; Stage 5.5 adds an
# advisory-only candidate leaderboard that ranks only gate-clear review
# candidates and keeps watch/kill/suppressed reasons visible; Stage 5.6
# reports the statistically useful observe-window readiness gates for Stage 6
# planning without authorizing runtime/live policy; Stage 6.1 adds a human-
# reviewable readiness audit package and still does not authorize canary/live;
# Stage 6.2 adds a separate-PR canary manifest/control checklist while
# keeping live and canary authorization false; Stage 6.3 adds a separate-PR
# boundary package that verifies canary work stays outside the evidence PR and
# still does not authorize merge/deploy/live execution; Stage 6.4 adds a tiny
# canary postmortem loop report that blocks scale-up review unless live-vs-
# shadow divergence, reconciliation, order-state, cap, and degradation evidence
# are clean while keeping scale-up authorization false; Stage 7.1 adds a scale-
# up review evidence package that can become ready for user approval review but
# still cannot authorize live/canary/scale-up execution; Stage 7.2 adds a user
# scale-up approval artifact that is scoped only to reviewing a later separate
# scale-up PR and still cannot authorize live/canary/scale-up execution; Stage
# 7.3 adds a separate scale-up PR boundary package for user merge review while
# keeping merge/deploy/live/canary/scale-up authorization false; Stage 7.4
# adds an execution-block report that keeps scale-up execution blocked pending
# separate PR merge, explicit deploy approval, green production gates, and
# runtime safety defaults.
_COMPLETED_STAGE_KEYS = (
    "stage_0_plan_consolidation_and_baseline_control",
    "stage_1_clean_observe_loop_and_data_retention_baseline",
)
_COMPLETED_SUBSTAGE_PROGRESS_PERCENT = 85.0
_BASELINE_PROGRESS_PERCENT = 0.0


_STAGE_STATUS = {
    "last_completed_stage": "stage_7_4_scale_up_execution_blocked_pending_separate_pr",
    "active_stage": "stage_7_scale_up_review_blocked_pending_evidence",
    "active_substage": "stage_7_closeout_ready_for_final_review",
    "next_iteration": "final closeout review: evidence PR remains advisory-only and scale-up execution blocked",
}


_REMAINING_ITERATION_ESTIMATE = {
    "low": 10,
    "midpoint": 14,
    "high": 16,
}


_SAFETY_SCOPE = {
    "advisory_only": True,
    "not_for_runtime_policy": True,
    "live_authorized": False,
    "canary_authorized": False,
}

_OBSERVE_WINDOW_REQUIREMENTS = {
    "cycles": 100,
    "independent_days": 3,
    "distinct_markets_per_candidate_family": 20,
    "ev_complete_candidates": 100,
    "fill_qualified_replay_rows": 100,
}


def _int_value(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _float_value(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _stage_weights_from_plan(plan_text: str) -> dict[str, float]:
    weights: dict[str, float] = {}
    pattern = re.compile(r"^- Stage (\d+) — ([^:]+): \*\*(\d+(?:\.\d+)?)%\*\*$")
    for line in plan_text.splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        stage_number, label, percent = match.groups()
        key = f"stage_{stage_number}_{_slugify(label)}"
        weights[key] = float(percent)
    return weights


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _plan_summary(plan_path: Path) -> dict[str, Any]:
    text = plan_path.read_text(encoding="utf-8")
    stage_weights = _stage_weights_from_plan(text)
    completed_stage_weight_percent = sum(float(stage_weights.get(stage_key, 0.0)) for stage_key in _COMPLETED_STAGE_KEYS)
    current_progress_percent = completed_stage_weight_percent + _COMPLETED_SUBSTAGE_PROGRESS_PERCENT
    return {
        "path": str(plan_path),
        "baseline_progress_percent": _BASELINE_PROGRESS_PERCENT,
        "current_progress_percent": current_progress_percent,
        "completed_stage_weight_percent": completed_stage_weight_percent,
        "completed_substage_progress_percent": _COMPLETED_SUBSTAGE_PROGRESS_PERCENT,
        "stage_weights": stage_weights,
        "remaining_iteration_estimate": dict(_REMAINING_ITERATION_ESTIMATE),
        "canonical_denominator": True,
    }


def _requirement(observed: Any, required: Any, met: bool) -> dict[str, Any]:
    return {"observed": observed, "required": required, "met": met}


def _ranked_candidate_rows(latest_cycle: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        row
        for row in latest_cycle.get("phase3_candidate_leaderboard_rows") or ()
        if isinstance(row, dict) and row.get("gate_clear") is True and row.get("leaderboard_rank") is not None
    ]


def _ranked_candidate_families(latest_cycle: dict[str, Any]) -> list[str]:
    families: list[str] = []
    for row in _ranked_candidate_rows(latest_cycle):
        family = str(row.get("family") or "").strip()
        if family and family not in families:
            families.append(family)
    return families


def _category_lcb_positive(latest_cycle: dict[str, Any]) -> bool:
    ranked_rows = _ranked_candidate_rows(latest_cycle)
    if not ranked_rows:
        return False
    for row in ranked_rows:
        by_category_source = row.get("category_source_lcb_net_ev_bps_by_category_source")
        if not isinstance(by_category_source, dict) or not by_category_source:
            return False
        finite_values = [_float_value(value) for value in by_category_source.values()]
        if any(value is None or value <= 0.0 for value in finite_values):
            return False
    return True


def _near_zero_rates(latest_cycle: dict[str, Any]) -> tuple[bool, bool]:
    ranked_rows = _ranked_candidate_rows(latest_cycle)
    if not ranked_rows:
        return False, False
    stale_ok = True
    missing_cost_ok = True
    for row in ranked_rows:
        stale_rate = _float_value(row.get("stale_rate"))
        future_quote_rate = _float_value(row.get("future_quote_rate"))
        missing_cost_rate = _float_value(row.get("missing_cost_rate"))
        stale_ok = stale_ok and stale_rate is not None and stale_rate <= 0.01
        stale_ok = stale_ok and future_quote_rate is not None and future_quote_rate == 0.0
        missing_cost_ok = missing_cost_ok and missing_cost_rate is not None and missing_cost_rate == 0.0
    return stale_ok, missing_cost_ok


def _ranked_fill_qualified_rows(latest_cycle: dict[str, Any]) -> int:
    total = 0
    for row in _ranked_candidate_rows(latest_cycle):
        total += _int_value(row.get("replay_fill_qualified_count") or row.get("fill_qualified_count"))
    return total


def _artifact_retention_complete(latest_cycle: dict[str, Any]) -> bool:
    return latest_cycle.get("artifact_retention_complete") is True


def _observe_window_readiness(report: dict[str, Any]) -> dict[str, Any]:
    decision_summary = report.get("decision_summary") or {}
    latest_cycle = report.get("latest_cycle") or {}
    ev_summary = decision_summary.get("ev_availability_summary") or {}
    family_markets_raw = decision_summary.get("family_unique_market_counts") or {}
    family_markets = {
        str(family): _int_value(count)
        for family, count in family_markets_raw.items()
        if str(family).strip()
    } if isinstance(family_markets_raw, dict) else {}
    ranked_families = _ranked_candidate_families(latest_cycle)
    ranked_family_markets = {family: family_markets.get(family, 0) for family in ranked_families}

    cycles = _int_value(decision_summary.get("cycle_count"))
    independent_days = _int_value(decision_summary.get("independent_day_count"))
    ev_complete = _int_value(ev_summary.get("ev_complete_count"))
    fill_qualified = _ranked_fill_qualified_rows(latest_cycle)
    category_lcb_positive = _category_lcb_positive(latest_cycle)
    stale_ok, missing_cost_ok = _near_zero_rates(latest_cycle)
    artifact_complete = _artifact_retention_complete(latest_cycle)

    blockers: list[str] = []
    if cycles < _OBSERVE_WINDOW_REQUIREMENTS["cycles"]:
        blockers.append("insufficient_cycles")
    if independent_days < _OBSERVE_WINDOW_REQUIREMENTS["independent_days"]:
        blockers.append("insufficient_independent_days")
    if not ranked_families:
        blockers.append("no_ranked_candidate_families")
    elif any(
        count < _OBSERVE_WINDOW_REQUIREMENTS["distinct_markets_per_candidate_family"]
        for count in ranked_family_markets.values()
    ):
        blockers.append("insufficient_distinct_markets_per_candidate_family")
    if ev_complete < _OBSERVE_WINDOW_REQUIREMENTS["ev_complete_candidates"]:
        blockers.append("insufficient_ev_complete_candidates")
    if fill_qualified < _OBSERVE_WINDOW_REQUIREMENTS["fill_qualified_replay_rows"]:
        blockers.append("insufficient_fill_qualified_replay_rows")
    if ranked_families and not category_lcb_positive:
        blockers.append("non_positive_category_source_lcb")
    if ranked_families and not stale_ok:
        blockers.append("stale_or_future_quote_blockers_not_near_zero")
    if ranked_families and not missing_cost_ok:
        blockers.append("missing_economics_blockers_present")
    if not artifact_complete:
        blockers.append("missing_artifact_retention_complete_evidence")

    requirements = {
        "cycles": _requirement(cycles, _OBSERVE_WINDOW_REQUIREMENTS["cycles"], cycles >= _OBSERVE_WINDOW_REQUIREMENTS["cycles"]),
        "independent_days": _requirement(
            independent_days,
            _OBSERVE_WINDOW_REQUIREMENTS["independent_days"],
            independent_days >= _OBSERVE_WINDOW_REQUIREMENTS["independent_days"],
        ),
        "distinct_markets_per_candidate_family": _requirement(
            ranked_family_markets,
            _OBSERVE_WINDOW_REQUIREMENTS["distinct_markets_per_candidate_family"],
            bool(ranked_families)
            and all(
                count >= _OBSERVE_WINDOW_REQUIREMENTS["distinct_markets_per_candidate_family"]
                for count in ranked_family_markets.values()
            ),
        ),
        "ev_complete_candidates": _requirement(
            ev_complete,
            _OBSERVE_WINDOW_REQUIREMENTS["ev_complete_candidates"],
            ev_complete >= _OBSERVE_WINDOW_REQUIREMENTS["ev_complete_candidates"],
        ),
        "fill_qualified_replay_rows": _requirement(
            fill_qualified,
            _OBSERVE_WINDOW_REQUIREMENTS["fill_qualified_replay_rows"],
            fill_qualified >= _OBSERVE_WINDOW_REQUIREMENTS["fill_qualified_replay_rows"],
        ),
        "category_source_lcb_positive": _requirement(category_lcb_positive, True, category_lcb_positive),
        "stale_future_quote_blockers_near_zero": _requirement(stale_ok, True, stale_ok),
        "missing_economics_blockers_zero": _requirement(missing_cost_ok, True, missing_cost_ok),
        "artifact_retention_complete": _requirement(artifact_complete, True, artifact_complete),
    }
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "stage6_planning_ready": not blockers,
        "candidate_families": ranked_families,
        "requirements": requirements,
        "blockers": blockers,
    }


_AUDIT_CHAIN_REQUIRED_KEYS = (
    "raw_signal_ref",
    "advisory_forecast_ref",
    "economics_ref",
    "replay_ref",
    "oos_after_cost_ref",
    "artifact_retention_ref",
)


def _top_ranked_candidate(latest_cycle: dict[str, Any]) -> dict[str, Any] | None:
    rows = _ranked_candidate_rows(latest_cycle)
    if not rows:
        return None
    return sorted(rows, key=lambda row: _int_value(row.get("leaderboard_rank")) or 10**9)[0]


def _candidate_category_source(row: dict[str, Any]) -> tuple[str | None, str | None]:
    by_category_source = row.get("category_source_lcb_net_ev_bps_by_category_source")
    if not isinstance(by_category_source, dict) or not by_category_source:
        return None, None
    first_key = str(next(iter(by_category_source))).strip()
    if "|" not in first_key:
        return first_key or None, None
    category, source = first_key.split("|", 1)
    return category.strip() or None, source.strip() or None


def _full_evidence_chain(row: dict[str, Any] | None) -> tuple[bool, dict[str, Any]]:
    if row is None:
        return False, {}
    chain = row.get("readiness_audit_evidence_chain")
    if not isinstance(chain, dict):
        return False, {}
    normalized = {key: chain.get(key) for key in _AUDIT_CHAIN_REQUIRED_KEYS}
    complete = all(isinstance(value, str) and bool(value.strip()) for value in normalized.values())
    return complete, normalized


def _independent_review_clear(row: dict[str, Any] | None) -> bool:
    if row is None:
        return False
    review = row.get("independent_review")
    if not isinstance(review, dict):
        return False
    return (
        review.get("reviewed") is True
        and review.get("data_leakage_findings") == []
        and review.get("readiness_shortcut_findings") == []
    )


def _readiness_audit_package(
    report: dict[str, Any],
    observe_readiness: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    candidate = _top_ranked_candidate(latest_cycle)
    category, source = _candidate_category_source(candidate or {})
    chain_complete, evidence_chain = _full_evidence_chain(candidate)
    artifact_complete = _artifact_retention_complete(latest_cycle)
    candidate_blockers = candidate.get("readiness_blockers") if isinstance(candidate, dict) else None
    blocker_counts_clean_or_accepted = candidate_blockers == [] or bool(
        isinstance(candidate, dict) and candidate.get("user_accepted_blockers") is True
    )
    review_clear = _independent_review_clear(candidate)
    observe_ready = observe_readiness.get("stage6_planning_ready") is True

    acceptance_gates = {
        "observe_window_ready": observe_ready,
        "full_evidence_chain_present": chain_complete,
        "blocker_counts_clean_or_user_accepted": blocker_counts_clean_or_accepted,
        "artifact_retention_complete": artifact_complete,
        "independent_review_clear": review_clear,
    }
    blockers: list[str] = []
    if not observe_ready:
        blockers.append("observe_window_not_ready")
    if candidate is None:
        blockers.append("no_ranked_candidate_for_audit")
    if candidate is not None and (not category or not source):
        blockers.append("missing_candidate_category_source_identity")
    if not chain_complete:
        blockers.append("missing_full_evidence_chain")
    if not blocker_counts_clean_or_accepted:
        blockers.append("candidate_blockers_not_clean_or_accepted")
    if not artifact_complete:
        blockers.append("missing_artifact_retention_complete_evidence")
    if not review_clear:
        blockers.append("independent_review_not_clear")

    selected_candidate = None
    if candidate is not None:
        selected_candidate = {
            "family": str(candidate.get("family") or ""),
            "category": category,
            "source": source,
            "leaderboard_rank": _int_value(candidate.get("leaderboard_rank")),
        }

    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "human_review_ready": not blockers,
        "selected_candidate": selected_candidate,
        "acceptance_gates": acceptance_gates,
        "evidence_chain": evidence_chain,
        "blockers": blockers,
    }


_CANARY_CONTROL_LIMITS = {
    "max_notional_per_order": 5.0,
    "max_daily_loss": 10.0,
    "max_live_shadow_divergence_bps": 5.0,
}


def _as_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _nonempty_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _canary_allowlist_covers_candidate(allowlist: Any, selected_candidate: dict[str, Any] | None) -> bool:
    if selected_candidate is None or not isinstance(allowlist, list):
        return False
    family = selected_candidate.get("family")
    category = selected_candidate.get("category")
    market_id = selected_candidate.get("market_id")
    if not market_id:
        return False
    for entry in allowlist:
        if not isinstance(entry, dict):
            continue
        if (
            entry.get("family") == family
            and entry.get("category") == category
            and entry.get("market_id") == market_id
        ):
            return True
    return False


def _canary_manifest_and_controls(report: dict[str, Any], audit_package: dict[str, Any]) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    controls_source = _as_mapping(latest_cycle.get("stage6_canary_manifest_controls"))
    selected_candidate = audit_package.get("selected_candidate") if isinstance(audit_package.get("selected_candidate"), dict) else None

    max_notional = _float_value(controls_source.get("max_notional_per_order"))
    max_orders = _int_value(controls_source.get("max_orders_per_cycle"))
    max_daily_loss = _float_value(controls_source.get("max_daily_loss"))
    user_approval_ref = _nonempty_str(controls_source.get("user_approval_artifact_ref"))
    selected_market_id = _nonempty_str(controls_source.get("selected_market_id"))
    if selected_candidate is not None:
        selected_candidate = dict(selected_candidate)
        selected_candidate["market_id"] = selected_market_id
    allowlist = controls_source.get("allowlist")

    tiny_notional = max_notional is not None and 0.0 < max_notional <= _CANARY_CONTROL_LIMITS["max_notional_per_order"]
    daily_loss_cap = max_daily_loss is not None and 0.0 < max_daily_loss <= _CANARY_CONTROL_LIMITS["max_daily_loss"]
    allowlist_ok = _canary_allowlist_covers_candidate(allowlist, selected_candidate)
    control_gates = {
        "readiness_audit_package_green": audit_package.get("human_review_ready") is True,
        "explicit_user_approval_artifact": user_approval_ref is not None,
        "tiny_max_notional_per_order": tiny_notional,
        "max_orders_per_cycle_one": max_orders == 1,
        "max_daily_loss_cap_present": daily_loss_cap,
        "family_category_market_allowlist": allowlist_ok,
        "kill_switch_tested": controls_source.get("kill_switch_tested") is True,
        "durable_pre_submit_intent_ledger": controls_source.get("durable_pre_submit_intent_ledger") is True,
        "duplicate_retry_submission_guard": controls_source.get("duplicate_retry_submission_guard") is True,
        "mandatory_reconciliation": controls_source.get("mandatory_reconciliation") is True,
        "unknown_order_state_blocks_submit": controls_source.get("unknown_order_state_blocks_submit") is True,
    }
    blocker_by_gate = {
        "readiness_audit_package_green": "readiness_audit_package_not_green",
        "explicit_user_approval_artifact": "missing_explicit_user_approval_artifact",
        "tiny_max_notional_per_order": "max_notional_per_order_not_tiny",
        "max_orders_per_cycle_one": "max_orders_per_cycle_not_one",
        "max_daily_loss_cap_present": "missing_max_daily_loss_cap",
        "family_category_market_allowlist": "incomplete_family_category_market_allowlist",
        "kill_switch_tested": "kill_switch_not_tested",
        "durable_pre_submit_intent_ledger": "missing_durable_pre_submit_intent_ledger",
        "duplicate_retry_submission_guard": "missing_duplicate_retry_submission_guard",
        "mandatory_reconciliation": "missing_mandatory_reconciliation",
        "unknown_order_state_blocks_submit": "unknown_order_state_not_blocking_submit",
    }
    blockers = [blocker_by_gate[gate] for gate, met in control_gates.items() if not met]

    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "separate_pr_required": True,
        "ready_for_separate_pr": not blockers,
        "selected_candidate": selected_candidate,
        "user_approval_artifact_ref": user_approval_ref,
        "control_gates": control_gates,
        "controls": {
            "max_notional_per_order": {
                "observed": max_notional,
                "required_max": _CANARY_CONTROL_LIMITS["max_notional_per_order"],
                "met": tiny_notional,
            },
            "max_orders_per_cycle": {"observed": max_orders, "required": 1, "met": max_orders == 1},
            "max_daily_loss": {
                "observed": max_daily_loss,
                "required_max": _CANARY_CONTROL_LIMITS["max_daily_loss"],
                "met": daily_loss_cap,
            },
            "allowlist": {"observed": allowlist if isinstance(allowlist, list) else [], "met": allowlist_ok},
        },
        "blockers": blockers,
    }


def _separate_canary_pr_boundary(
    report: dict[str, Any],
    canary_manifest: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    source = _as_mapping(latest_cycle.get("stage6_separate_canary_pr"))
    pr_url = _nonempty_str(source.get("pr_url"))
    branch = _nonempty_str(source.get("branch"))
    runbook_ref = _nonempty_str(source.get("safety_runbook_ref"))
    minimal_capital = _float_value(source.get("minimal_capital_notional"))
    stop_conditions = source.get("immediate_stop_conditions")
    stop_conditions_present = isinstance(stop_conditions, list) and all(
        isinstance(condition, str) and bool(condition.strip()) for condition in stop_conditions
    ) and bool(stop_conditions)
    minimal_capital_ok = (
        minimal_capital is not None
        and 0.0 < minimal_capital <= _CANARY_CONTROL_LIMITS["max_notional_per_order"]
    )
    no_live_leak = source.get("live_enablement_in_evidence_pr") is False
    acceptance_gates = {
        "canary_manifest_ready_for_separate_pr": canary_manifest.get("ready_for_separate_pr") is True,
        "separate_pr_url_present": pr_url is not None,
        "separate_from_evidence_pr": source.get("separate_from_evidence_pr") is True,
        "full_gates_green": source.get("full_gates_green") is True,
        "safety_runbook_updated": runbook_ref is not None,
        "explicit_user_approval_before_merge": source.get("explicit_user_approval_before_merge") is True,
        "minimal_capital": minimal_capital_ok,
        "immediate_stop_conditions_present": stop_conditions_present,
        "no_live_enablement_in_evidence_pr": no_live_leak,
    }
    blocker_by_gate = {
        "canary_manifest_ready_for_separate_pr": "canary_manifest_not_ready_for_separate_pr",
        "separate_pr_url_present": "missing_separate_canary_pr_url",
        "separate_from_evidence_pr": "separate_canary_pr_not_proven_separate",
        "full_gates_green": "separate_canary_pr_full_gates_not_green",
        "safety_runbook_updated": "missing_safety_runbook_update",
        "explicit_user_approval_before_merge": "missing_explicit_user_approval_before_merge",
        "minimal_capital": "canary_capital_not_minimal",
        "immediate_stop_conditions_present": "missing_immediate_stop_conditions",
        "no_live_enablement_in_evidence_pr": "live_enablement_leaked_into_evidence_pr",
    }
    blockers = [blocker_by_gate[gate] for gate, met in acceptance_gates.items() if not met]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "separate_pr_required": True,
        "merge_or_deploy_authorized": False,
        "ready_for_user_merge_review": not blockers,
        "separate_pr": {
            "pr_url": pr_url,
            "branch": branch,
            "safety_runbook_ref": runbook_ref,
        },
        "acceptance_gates": acceptance_gates,
        "controls": {
            "minimal_capital_notional": {
                "observed": minimal_capital,
                "required_max": _CANARY_CONTROL_LIMITS["max_notional_per_order"],
                "met": minimal_capital_ok,
            },
            "immediate_stop_conditions": {
                "observed": stop_conditions if isinstance(stop_conditions, list) else [],
                "met": stop_conditions_present,
            },
        },
        "blockers": blockers,
    }


def _explicit_int_value(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        stripped = value.strip()
        if not re.fullmatch(r"[+-]?\d+", stripped):
            return None
        return int(stripped)
    return None


def _tiny_canary_postmortem_loop(
    report: dict[str, Any],
    separate_boundary: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    source = _as_mapping(latest_cycle.get("stage6_tiny_canary_postmortem"))
    postmortem_ref = _nonempty_str(source.get("postmortem_ref"))
    divergence_bps = _float_value(source.get("live_shadow_divergence_bps"))
    duplicate_states = _explicit_int_value(source.get("duplicate_order_state_count"))
    unknown_states = _explicit_int_value(source.get("unknown_order_state_count"))
    cap_breaches = _explicit_int_value(source.get("cap_breach_count"))
    divergence_ok = (
        divergence_bps is not None
        and divergence_bps <= _CANARY_CONTROL_LIMITS["max_live_shadow_divergence_bps"]
    )
    scale_up_not_authorized = source.get("scale_up_authorized") is False
    acceptance_gates = {
        "separate_canary_pr_review_ready": separate_boundary.get("ready_for_user_merge_review") is True,
        "postmortem_ref_present": postmortem_ref is not None,
        "live_shadow_divergence_below_threshold": divergence_ok,
        "reconciliation_clean": source.get("reconciliation_clean") is True,
        "no_duplicate_order_states": duplicate_states == 0,
        "no_unknown_order_states": unknown_states == 0,
        "no_cap_breach": cap_breaches == 0,
        "evidence_not_degraded": source.get("evidence_degraded") is False,
        "scale_up_not_authorized_in_evidence_pr": scale_up_not_authorized,
    }
    blocker_by_gate = {
        "separate_canary_pr_review_ready": "separate_canary_pr_boundary_not_ready",
        "postmortem_ref_present": "missing_tiny_canary_postmortem_ref",
        "live_shadow_divergence_below_threshold": "live_shadow_divergence_above_threshold",
        "reconciliation_clean": "reconciliation_not_clean",
        "no_duplicate_order_states": "duplicate_order_states_present",
        "no_unknown_order_states": "unknown_order_states_present",
        "no_cap_breach": "canary_cap_breach_present",
        "evidence_not_degraded": "canary_evidence_degraded_stop_required",
        "scale_up_not_authorized_in_evidence_pr": "scale_up_authorization_leaked_into_evidence_pr",
    }
    blockers = [blocker_by_gate[gate] for gate, met in acceptance_gates.items() if not met]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": False,
        "ready_for_scale_up_review": not blockers,
        "postmortem_ref": postmortem_ref,
        "acceptance_gates": acceptance_gates,
        "controls": {
            "live_shadow_divergence_bps": {
                "observed": divergence_bps,
                "required_max": _CANARY_CONTROL_LIMITS["max_live_shadow_divergence_bps"],
                "met": divergence_ok,
            },
            "order_state_counts": {
                "duplicate": duplicate_states,
                "unknown": unknown_states,
            },
            "cap_breach_count": cap_breaches,
        },
        "blockers": blockers,
    }


def _scale_up_review_evidence_package(
    report: dict[str, Any],
    postmortem_loop: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    source = _as_mapping(latest_cycle.get("stage7_scale_up_review_evidence"))
    review_packet_ref = _nonempty_str(source.get("review_packet_ref"))
    postmortem_review_ref = _nonempty_str(source.get("postmortem_review_ref"))
    independent_review_ref = _nonempty_str(source.get("independent_review_ref"))
    risk_limits_ref = _nonempty_str(source.get("risk_limits_ref"))
    rollback_runbook_ref = _nonempty_str(source.get("rollback_runbook_ref"))
    no_live_or_canary_auth = source.get("live_authorized") is False and source.get("canary_authorized") is False
    scale_up_not_authorized = source.get("scale_up_authorized") is False
    acceptance_gates = {
        "tiny_canary_postmortem_ready": postmortem_loop.get("ready_for_scale_up_review") is True,
        "review_packet_present": review_packet_ref is not None,
        "postmortem_review_present": postmortem_review_ref is not None,
        "independent_review_present": independent_review_ref is not None,
        "full_gates_green": source.get("full_gates_green") is True,
        "risk_limits_present": risk_limits_ref is not None,
        "rollback_runbook_present": rollback_runbook_ref is not None,
        "no_live_or_canary_authorization_in_evidence_pr": no_live_or_canary_auth,
        "scale_up_not_authorized_in_evidence_pr": scale_up_not_authorized,
    }
    blocker_by_gate = {
        "tiny_canary_postmortem_ready": "tiny_canary_postmortem_not_ready",
        "review_packet_present": "missing_scale_up_review_packet_ref",
        "postmortem_review_present": "missing_tiny_canary_postmortem_review_ref",
        "independent_review_present": "missing_independent_scale_up_review_ref",
        "full_gates_green": "scale_up_review_full_gates_not_green",
        "risk_limits_present": "missing_scale_up_risk_limits_ref",
        "rollback_runbook_present": "missing_scale_up_rollback_runbook_ref",
        "no_live_or_canary_authorization_in_evidence_pr": "live_or_canary_authorization_leaked_into_evidence_pr",
        "scale_up_not_authorized_in_evidence_pr": "scale_up_authorization_leaked_into_evidence_pr",
    }
    blockers = [blocker_by_gate[gate] for gate, met in acceptance_gates.items() if not met]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": False,
        "user_approval_required": True,
        "ready_for_user_scale_up_approval": not blockers,
        "review_packet_ref": review_packet_ref,
        "postmortem_review_ref": postmortem_review_ref,
        "independent_review_ref": independent_review_ref,
        "risk_limits_ref": risk_limits_ref,
        "rollback_runbook_ref": rollback_runbook_ref,
        "acceptance_gates": acceptance_gates,
        "blockers": blockers,
    }


def _user_scale_up_approval_artifact(
    report: dict[str, Any],
    scale_up_review: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    source = _as_mapping(latest_cycle.get("stage7_user_scale_up_approval"))
    approval_artifact_ref = _nonempty_str(source.get("approval_artifact_ref"))
    approval_scope = _nonempty_str(source.get("approval_scope"))
    review_packet_ref = _nonempty_str(source.get("review_packet_ref"))
    risk_limits_ref = _nonempty_str(source.get("risk_limits_ref"))
    rollback_runbook_ref = _nonempty_str(source.get("rollback_runbook_ref"))
    no_live_or_canary_auth = source.get("live_authorized") is False and source.get("canary_authorized") is False
    scale_up_not_authorized = source.get("scale_up_authorized") is False
    acceptance_gates = {
        "scale_up_review_ready_for_user_approval": scale_up_review.get("ready_for_user_scale_up_approval") is True,
        "approval_artifact_present": approval_artifact_ref is not None,
        "approval_scope_is_review_only": approval_scope == "separate_scale_up_pr_review_only",
        "review_packet_matches_scale_up_review": review_packet_ref is not None
        and review_packet_ref == scale_up_review.get("review_packet_ref"),
        "risk_limits_match_scale_up_review": risk_limits_ref is not None
        and risk_limits_ref == scale_up_review.get("risk_limits_ref"),
        "rollback_runbook_matches_scale_up_review": rollback_runbook_ref is not None
        and rollback_runbook_ref == scale_up_review.get("rollback_runbook_ref"),
        "separate_scale_up_pr_required": source.get("separate_scale_up_pr_required") is True,
        "no_live_or_canary_authorization_in_approval_artifact": no_live_or_canary_auth,
        "scale_up_not_authorized_in_evidence_pr": scale_up_not_authorized,
    }
    blocker_by_gate = {
        "scale_up_review_ready_for_user_approval": "scale_up_review_not_ready_for_user_approval",
        "approval_artifact_present": "missing_user_scale_up_approval_artifact_ref",
        "approval_scope_is_review_only": "user_approval_scope_not_review_only",
        "review_packet_matches_scale_up_review": "user_approval_review_packet_mismatch",
        "risk_limits_match_scale_up_review": "user_approval_risk_limits_mismatch",
        "rollback_runbook_matches_scale_up_review": "user_approval_rollback_runbook_mismatch",
        "separate_scale_up_pr_required": "separate_scale_up_pr_not_required",
        "no_live_or_canary_authorization_in_approval_artifact": "live_or_canary_authorization_leaked_into_approval_artifact",
        "scale_up_not_authorized_in_evidence_pr": "scale_up_authorization_leaked_into_evidence_pr",
    }
    blockers = [blocker_by_gate[gate] for gate, met in acceptance_gates.items() if not met]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": False,
        "ready_for_separate_scale_up_pr": not blockers,
        "approval_artifact_ref": approval_artifact_ref,
        "approval_scope": approval_scope,
        "review_packet_ref": review_packet_ref,
        "risk_limits_ref": risk_limits_ref,
        "rollback_runbook_ref": rollback_runbook_ref,
        "acceptance_gates": acceptance_gates,
        "blockers": blockers,
    }


def _separate_scale_up_pr_boundary(
    report: dict[str, Any],
    user_scale_up_approval: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    source = _as_mapping(latest_cycle.get("stage7_separate_scale_up_pr"))
    pr_url = _nonempty_str(source.get("pr_url"))
    branch = _nonempty_str(source.get("branch"))
    safety_runbook_ref = _nonempty_str(source.get("safety_runbook_ref"))
    risk_limits_ref = _nonempty_str(source.get("risk_limits_ref"))
    rollback_runbook_ref = _nonempty_str(source.get("rollback_runbook_ref"))
    max_notional_per_order = _float_value(source.get("max_notional_per_order"))
    max_orders_per_cycle = _int_value(source.get("max_orders_per_cycle"))
    max_daily_loss = _float_value(source.get("max_daily_loss"))
    stop_conditions = source.get("immediate_stop_conditions")
    stop_conditions_present = (
        isinstance(stop_conditions, list)
        and bool(stop_conditions)
        and all(_nonempty_str(item) for item in stop_conditions)
    )
    caps_ok = (
        max_notional_per_order is not None
        and 0 < max_notional_per_order <= 25.0
        and max_orders_per_cycle == 1
        and max_daily_loss is not None
        and 0 < max_daily_loss <= 25.0
    )
    no_evidence_pr_enablement = (
        source.get("live_enablement_in_evidence_pr") is False
        and source.get("scale_up_enablement_in_evidence_pr") is False
    )
    no_boundary_auth = (
        source.get("live_authorized") is False
        and source.get("canary_authorized") is False
        and source.get("scale_up_authorized") is False
    )
    acceptance_gates = {
        "user_scale_up_approval_ready": user_scale_up_approval.get("ready_for_separate_scale_up_pr") is True,
        "separate_pr_url_present": pr_url is not None,
        "separate_from_evidence_pr": source.get("separate_from_evidence_pr") is True,
        "full_gates_green": source.get("full_gates_green") is True,
        "safety_runbook_present": safety_runbook_ref is not None,
        "explicit_user_approval_before_merge": source.get("explicit_user_approval_before_merge") is True,
        "risk_limits_match_user_approval": risk_limits_ref is not None
        and risk_limits_ref == user_scale_up_approval.get("risk_limits_ref"),
        "rollback_runbook_match_user_approval": rollback_runbook_ref is not None
        and rollback_runbook_ref == user_scale_up_approval.get("rollback_runbook_ref"),
        "scale_up_caps_present_and_bounded": caps_ok,
        "immediate_stop_conditions_present": stop_conditions_present,
        "no_live_or_scale_up_enablement_in_evidence_pr": no_evidence_pr_enablement,
        "no_authorization_leak_in_boundary_artifact": no_boundary_auth,
    }
    blocker_by_gate = {
        "user_scale_up_approval_ready": "user_scale_up_approval_not_ready",
        "separate_pr_url_present": "missing_separate_scale_up_pr_url",
        "separate_from_evidence_pr": "separate_scale_up_pr_not_proven_separate",
        "full_gates_green": "separate_scale_up_pr_full_gates_not_green",
        "safety_runbook_present": "missing_scale_up_safety_runbook_update",
        "explicit_user_approval_before_merge": "missing_explicit_user_approval_before_merge",
        "risk_limits_match_user_approval": "separate_scale_up_pr_risk_limits_mismatch",
        "rollback_runbook_match_user_approval": "separate_scale_up_pr_rollback_runbook_mismatch",
        "scale_up_caps_present_and_bounded": "scale_up_caps_missing_or_unbounded",
        "immediate_stop_conditions_present": "missing_scale_up_immediate_stop_conditions",
        "no_live_or_scale_up_enablement_in_evidence_pr": "live_or_scale_up_enablement_leaked_into_evidence_pr",
        "no_authorization_leak_in_boundary_artifact": "authorization_leaked_into_separate_scale_up_pr_boundary",
    }
    blockers = [blocker_by_gate[gate] for gate, met in acceptance_gates.items() if not met]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "merge_or_deploy_authorized": False,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": False,
        "ready_for_user_merge_review": not blockers,
        "pr_url": pr_url,
        "branch": branch,
        "safety_runbook_ref": safety_runbook_ref,
        "risk_limits_ref": risk_limits_ref,
        "rollback_runbook_ref": rollback_runbook_ref,
        "controls": {
            "max_notional_per_order": max_notional_per_order,
            "max_orders_per_cycle": max_orders_per_cycle,
            "max_daily_loss": max_daily_loss,
            "immediate_stop_conditions": stop_conditions if isinstance(stop_conditions, list) else [],
        },
        "acceptance_gates": acceptance_gates,
        "blockers": blockers,
    }


def _scale_up_execution_blocked_pending_separate_pr(
    report: dict[str, Any],
    separate_scale_up_boundary: dict[str, Any],
) -> dict[str, Any]:
    latest_cycle = report.get("latest_cycle") or {}
    source = _as_mapping(latest_cycle.get("stage7_scale_up_execution_block"))
    separate_pr_url = _nonempty_str(source.get("separate_scale_up_pr_url"))
    deploy_approval_ref = _nonempty_str(source.get("deploy_approval_ref"))
    deploy_approval_scope = _nonempty_str(source.get("deploy_approval_scope"))
    no_authorization_leak = (
        source.get("deploy_authorized") is False
        and source.get("live_authorized") is False
        and source.get("canary_authorized") is False
        and source.get("scale_up_authorized") is False
    )
    acceptance_gates = {
        "separate_scale_up_boundary_ready": separate_scale_up_boundary.get("ready_for_user_merge_review") is True,
        "separate_scale_up_pr_url_present": separate_pr_url is not None,
        "separate_scale_up_pr_url_matches_boundary": separate_pr_url is not None
        and separate_pr_url == separate_scale_up_boundary.get("pr_url"),
        "separate_scale_up_pr_merged": source.get("separate_scale_up_pr_merged") is True,
        "deploy_approval_artifact_present": deploy_approval_ref is not None,
        "deploy_approval_scope_is_review_only": deploy_approval_scope == "separate_scale_up_deploy_review_only",
        "production_full_gates_green": source.get("production_full_gates_green") is True,
        "runtime_kill_switch_default_on": source.get("runtime_kill_switch_default_on") is True,
        "paper_dry_run_default": source.get("paper_dry_run_default") is True,
        "live_submit_cap_zero_until_deploy": source.get("live_submit_cap_zero_until_deploy") is True,
        "no_exchange_enablement_in_evidence_pr": source.get("exchange_enablement_in_evidence_pr") is False,
        "no_runtime_secret_access": source.get("runtime_secret_access") is False,
        "no_authorization_leak_in_execution_block": no_authorization_leak,
    }
    blocker_by_gate = {
        "separate_scale_up_boundary_ready": "separate_scale_up_pr_boundary_not_ready",
        "separate_scale_up_pr_url_present": "missing_scale_up_execution_separate_pr_url",
        "separate_scale_up_pr_url_matches_boundary": "scale_up_execution_pr_url_mismatch",
        "separate_scale_up_pr_merged": "separate_scale_up_pr_not_merged",
        "deploy_approval_artifact_present": "missing_scale_up_deploy_approval_artifact",
        "deploy_approval_scope_is_review_only": "scale_up_deploy_approval_scope_not_review_only",
        "production_full_gates_green": "scale_up_deploy_full_gates_not_green",
        "runtime_kill_switch_default_on": "runtime_kill_switch_not_default_on",
        "paper_dry_run_default": "paper_dry_run_not_default",
        "live_submit_cap_zero_until_deploy": "live_submit_cap_not_zero_until_deploy",
        "no_exchange_enablement_in_evidence_pr": "exchange_enablement_leaked_into_evidence_pr",
        "no_runtime_secret_access": "runtime_secret_access_detected",
        "no_authorization_leak_in_execution_block": "authorization_leaked_into_scale_up_execution_block",
    }
    blockers = [blocker_by_gate[gate] for gate, met in acceptance_gates.items() if not met]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "execution_blocked": True,
        "deploy_authorized": False,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": False,
        "ready_for_deploy_review": not blockers,
        "required_next_action": "merge_separate_scale_up_pr_and_collect_explicit_deploy_approval",
        "separate_scale_up_pr_url": separate_pr_url,
        "deploy_approval_ref": deploy_approval_ref,
        "acceptance_gates": acceptance_gates,
        "blockers": blockers,
    }


def _latest_evidence_summary(observe_storage_dir: Path | None) -> dict[str, Any]:
    if observe_storage_dir is None:
        return {
            "available": False,
            "main_blocker": "observe_storage_not_provided",
        }
    try:
        report = build_observe_analytics_report(observe_storage_dir)
    except FileNotFoundError as exc:
        return {
            "available": False,
            "observe_storage_dir": str(observe_storage_dir),
            "main_blocker": "observe_storage_missing_required_file",
            "error": str(exc),
        }
    forecast_summary = report.get("forecast_scorecard_summary") or {}
    oos_report = forecast_summary.get("forecast_oos_calibration_report") or {}
    safety_summary = report.get("safety_summary") or {}
    latest_cycle = report.get("latest_cycle") or {}
    forecast_blocker = forecast_summary.get("availability_blocker")
    oos_blocker = oos_report.get("availability_blocker")
    live_attempts = safety_summary.get("live_submit_attempts_in_cycle")
    submitted = safety_summary.get("executions_submitted")
    main_blocker = _main_blocker(
        live_attempts=live_attempts,
        submitted=submitted,
        forecast_blocker=forecast_blocker,
        oos_blocker=oos_blocker,
    )
    return {
        "available": True,
        "observe_storage_dir": str(observe_storage_dir),
        "latest_cycle_id": latest_cycle.get("cycle_id"),
        "decision_rows": (report.get("decision_summary") or {}).get("row_count"),
        "shadow_rows": (report.get("shadow_summary") or {}).get("row_count"),
        "execution_mode": safety_summary.get("execution_mode"),
        "executor_dry_run": safety_summary.get("executor_dry_run"),
        "live_submit_attempts_in_cycle": live_attempts,
        "executions_submitted": submitted,
        "forecast_dataset_rows": forecast_summary.get("dataset_rows"),
        "forecast_scorecard_blocker": forecast_blocker,
        "forecast_oos_calibration_blocker": oos_blocker,
        "main_blocker": main_blocker,
        "_observe_report": report,
    }


def _main_blocker(
    *,
    live_attempts: Any,
    submitted: Any,
    forecast_blocker: Any,
    oos_blocker: Any,
) -> str:
    if live_attempts not in (None, 0) or submitted not in (None, 0):
        return "unexpected_live_submission_evidence"
    if forecast_blocker:
        return str(forecast_blocker)
    if oos_blocker:
        return str(oos_blocker)
    return "stage_1_2_watchdog_pending"


def build_alpha_factory_status(
    *,
    plan_path: str | Path = _DEFAULT_PLAN_PATH,
    observe_storage_dir: str | Path | None = _DEFAULT_OBSERVE_STORAGE_DIR,
) -> dict[str, Any]:
    plan = Path(plan_path)
    storage = Path(observe_storage_dir) if observe_storage_dir is not None else None
    latest_evidence = _latest_evidence_summary(storage)
    report: dict[str, Any] | None = latest_evidence.pop("_observe_report", None)
    observe_readiness = _observe_window_readiness(report or {})
    audit_package = _readiness_audit_package(report or {}, observe_readiness)
    canary_manifest = _canary_manifest_and_controls(report or {}, audit_package)
    separate_boundary = _separate_canary_pr_boundary(report or {}, canary_manifest)
    postmortem_loop = _tiny_canary_postmortem_loop(report or {}, separate_boundary)
    scale_up_review = _scale_up_review_evidence_package(report or {}, postmortem_loop)
    user_scale_up_approval = _user_scale_up_approval_artifact(report or {}, scale_up_review)
    separate_scale_up_boundary = _separate_scale_up_pr_boundary(report or {}, user_scale_up_approval)
    scale_up_execution_block = _scale_up_execution_blocked_pending_separate_pr(report or {}, separate_scale_up_boundary)
    return {
        "schema_version": _SCHEMA_VERSION,
        "central_plan": _plan_summary(plan),
        "stage_status": dict(_STAGE_STATUS),
        "safety": dict(_SAFETY_SCOPE),
        "latest_evidence": latest_evidence,
        "stage_5_6_observe_window_readiness": observe_readiness,
        "stage_6_1_readiness_audit_package": audit_package,
        "stage_6_2_canary_manifest_and_controls": canary_manifest,
        "stage_6_3_separate_canary_pr_boundary": separate_boundary,
        "stage_6_4_tiny_canary_postmortem_loop": postmortem_loop,
        "stage_7_1_scale_up_review_evidence_package": scale_up_review,
        "stage_7_2_user_scale_up_approval_artifact": user_scale_up_approval,
        "stage_7_3_separate_scale_up_pr_boundary": separate_scale_up_boundary,
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr": scale_up_execution_block,
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a compact Alpha Factory central-plan status report.")
    parser.add_argument("--plan-path", type=Path, default=_DEFAULT_PLAN_PATH)
    parser.add_argument("--observe-storage-dir", type=Path, default=_DEFAULT_OBSERVE_STORAGE_DIR)
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    status = build_alpha_factory_status(plan_path=args.plan_path, observe_storage_dir=args.observe_storage_dir)
    print(json.dumps(status, indent=args.indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
