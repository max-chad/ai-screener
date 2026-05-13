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
# planning without authorizing runtime/live policy.
_COMPLETED_STAGE_KEYS = (
    "stage_0_plan_consolidation_and_baseline_control",
    "stage_1_clean_observe_loop_and_data_retention_baseline",
)
_COMPLETED_SUBSTAGE_PROGRESS_PERCENT = 55.0
_BASELINE_PROGRESS_PERCENT = 0.0


_STAGE_STATUS = {
    "last_completed_stage": "stage_5_6_statistically_useful_observe_window",
    "active_stage": "stage_6_tiny_canary_readiness_package_separate_approval_pr",
    "active_substage": "stage_6_1_readiness_audit_package",
    "next_iteration": "readiness audit package",
}


_REMAINING_ITERATION_ESTIMATE = {
    "low": 12,
    "midpoint": 16,
    "high": 18,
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
    return {
        "schema_version": _SCHEMA_VERSION,
        "central_plan": _plan_summary(plan),
        "stage_status": dict(_STAGE_STATUS),
        "safety": dict(_SAFETY_SCOPE),
        "latest_evidence": latest_evidence,
        "stage_5_6_observe_window_readiness": _observe_window_readiness(report or {}),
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
