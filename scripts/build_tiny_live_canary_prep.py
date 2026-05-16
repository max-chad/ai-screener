#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _load_json(path: Path | None) -> Mapping[str, Any]:
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"_load_error": str(exc)}
    return payload if isinstance(payload, Mapping) else {"_load_error": "json_root_not_object"}


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _positive_float(value: Any) -> float | None:
    number = _finite_float(value)
    return number if number is not None and number > 0.0 else None


def _intended_order_size(value: Any) -> tuple[float, list[str]]:
    intended = _positive_float(value)
    if intended is None:
        return 1.0, ["intended_order_size_invalid"]
    return intended, []


def _bool_true(value: Any) -> bool:
    return value is True


def _approval_status(env: Mapping[str, str]) -> dict[str, Any]:
    raw = (env.get("AI_SCREENER_TINY_CANARY_USER_APPROVED") or "").strip().lower()
    approved = raw in _TRUE_VALUES
    return {
        "approved": approved,
        "source": "AI_SCREENER_TINY_CANARY_USER_APPROVED" if raw else None,
        "blockers": [] if approved else ["explicit_user_approval_missing"],
    }


def _candidate_rows(snapshot: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    package = snapshot.get("paper_only_monetization_shortlist_package")
    if not isinstance(package, Mapping):
        return []
    rows = package.get("candidates")
    if not isinstance(rows, Sequence) or isinstance(rows, str | bytes):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _candidate_blockers(row: Mapping[str, Any], intended_order_size: float) -> list[str]:
    blockers: list[str] = []
    if row.get("paper_review_candidate") is not True and row.get("ready") is not True:
        blockers.append("a1_a6_candidate_not_ready")
    if row.get("paper_execution_authorized") is True or row.get("live_execution_authorized") is True:
        blockers.append("candidate_authorization_must_be_false_in_prep")
    mean_pnl = _finite_float(row.get("mean_net_paper_pnl"))
    median_pnl = _finite_float(row.get("median_net_paper_pnl"))
    lower_bound = _finite_float(row.get("lower_confidence_bound_net_paper_pnl"))
    drawdown = _finite_float(row.get("drawdown_proxy"))
    drawdown_cap = _finite_float(row.get("drawdown_cap"))
    capacity_p10 = _finite_float(row.get("capacity_p10_notional"))
    divergence_ready = _bool_true(row.get("live_vs_shadow_divergence_telemetry_ready"))
    if mean_pnl is None or mean_pnl <= 0.0:
        blockers.append("mean_net_paper_pnl_not_positive")
    if median_pnl is None or median_pnl < 0.0:
        blockers.append("median_net_paper_pnl_negative_or_missing")
    if lower_bound is None or lower_bound < 0.0:
        blockers.append("lower_confidence_bound_negative_or_missing")
    if drawdown is None or drawdown_cap is None or drawdown > drawdown_cap:
        blockers.append("drawdown_proxy_exceeds_cap_or_missing")
    if capacity_p10 is None or capacity_p10 < intended_order_size:
        blockers.append("capacity_p10_below_intended_order_size")
    if not divergence_ready:
        blockers.append("live_vs_shadow_divergence_telemetry_missing")
    return blockers


def _candidate_manifest(row: Mapping[str, Any], intended_order_size: float) -> dict[str, Any]:
    blockers = _candidate_blockers(row, intended_order_size)
    return {
        "candidate_key": str(row.get("candidate_key") or ""),
        "family": str(row.get("family") or ""),
        "market_id": str(row.get("market_id") or ""),
        "token_id": str(row.get("token_id") or ""),
        "trade_side": str(row.get("trade_side") or ""),
        "intended_order_size": intended_order_size,
        "ready_for_tiny_canary_prep": not blockers,
        "blockers": blockers,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def build_tiny_live_canary_prep_package(
    *,
    money_snapshot: Mapping[str, Any],
    b1_readiness: Mapping[str, Any],
    env: Mapping[str, str] | None = None,
    intended_order_size: float = 1.0,
) -> dict[str, Any]:
    """Build a no-submit B2 tiny live-canary preparation manifest."""
    env_map = env or os.environ
    intended, intended_blockers = _intended_order_size(intended_order_size)
    package = money_snapshot.get("paper_only_monetization_shortlist_package")
    package_ready = isinstance(package, Mapping) and package.get("ready") is True
    b1_ready = b1_readiness.get("ready") is True
    approval = _approval_status(env_map)
    candidates = [_candidate_manifest(row, intended) for row in _candidate_rows(money_snapshot)]
    ready_candidates = [row for row in candidates if row["ready_for_tiny_canary_prep"]]
    rejected_candidates = [row for row in candidates if not row["ready_for_tiny_canary_prep"]]
    blockers: list[str] = []
    if not package_ready:
        blockers.append("a1_a6_paper_shortlist_package_not_ready")
    if not b1_ready:
        blockers.append("b1_dryrun_readiness_not_ready")
    blockers.extend(approval["blockers"])
    blockers.extend(intended_blockers)
    if not ready_candidates:
        blockers.append("no_candidate_passes_tiny_canary_prep_gates")
    if len(ready_candidates) > 1:
        ready_candidates = ready_candidates[:1]
    return {
        "schema_version": "tiny_live_canary_prep_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "separate_pr_required": True,
        "explicit_user_approval_required_before_live": True,
        "ready_for_operator_review": not blockers,
        "ready_for_live_submit": False,
        "blockers": blockers,
        "approval": approval,
        "a1_a6_package_ready": package_ready,
        "b1_dryrun_readiness_ready": b1_ready,
        "candidate_limit": 1,
        "intended_order_size": intended,
        "candidate_count": len(candidates),
        "ready_candidate_count": len(ready_candidates),
        "candidate_manifests": ready_candidates,
        "rejected_candidate_manifests": rejected_candidates,
        "hard_stop_conditions": [
            "unexpected_submit_count_nonzero",
            "live_vs_shadow_divergence_detected",
            "quote_or_book_stale",
            "capacity_p10_below_intended_order_size",
            "kill_switch_or_runtime_guard_tripped",
        ],
        "next_step": "operator_review_only" if not blockers else "resolve_blockers_before_operator_review",
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build B2 tiny live-canary preparation manifest without enabling submit.")
    parser.add_argument("--money-snapshot", type=Path, required=True)
    parser.add_argument("--b1-readiness", type=Path, required=True)
    parser.add_argument("--intended-order-size", type=float, default=1.0)
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    payload = build_tiny_live_canary_prep_package(
        money_snapshot=_load_json(args.money_snapshot),
        b1_readiness=_load_json(args.b1_readiness),
        intended_order_size=args.intended_order_size,
    )
    print(json.dumps(payload, sort_keys=True, indent=2 if args.pretty else None))
    return 0 if payload["ready_for_operator_review"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
