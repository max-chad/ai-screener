#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping


def _load_snapshot_module() -> Any:
    module_path = Path(__file__).with_name("analyze_money_readiness_snapshot.py")
    spec = importlib.util.spec_from_file_location("analyze_money_readiness_snapshot", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("snapshot_module_unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _safe_env_contract() -> dict[str, str]:
    return {
        "AI_SCREENER_LIVE_ENABLED": os.environ.get("AI_SCREENER_LIVE_ENABLED", "false").strip().lower(),
        "AI_SCREENER_KILL_SWITCH": os.environ.get("AI_SCREENER_KILL_SWITCH", "true").strip().lower(),
        "AI_SCREENER_EXECUTOR_DRY_RUN": os.environ.get("AI_SCREENER_EXECUTOR_DRY_RUN", "true").strip().lower(),
    }


def _env_blockers(env: Mapping[str, str]) -> list[str]:
    blockers: list[str] = []
    if env.get("AI_SCREENER_LIVE_ENABLED") != "false":
        blockers.append("live_enabled_must_be_false")
    if env.get("AI_SCREENER_KILL_SWITCH") != "true":
        blockers.append("kill_switch_must_be_true")
    if env.get("AI_SCREENER_EXECUTOR_DRY_RUN") != "true":
        blockers.append("executor_dry_run_must_be_true")
    return blockers


def _missing_order_fields(row: Mapping[str, Any]) -> list[str]:
    missing = []
    for key in ("token_id", "side", "limit_price"):
        value = row.get(key)
        if value is None or value == "":
            missing.append(key)
    return missing


def _paper_row(row: Mapping[str, Any], *, timestamp: str, max_notional: float) -> dict[str, Any]:
    segment = str(row.get("segment") or row.get("candidate_label") or "unknown")
    missing = _missing_order_fields(row)
    return {
        "candidate_key": segment,
        "segment": segment,
        "decision_timestamp_utc": timestamp,
        "paper_order_intent": "blocked_missing_executable_order_fields" if missing else "simulate_paper_order",
        "simulated_fill_price": None,
        "simulated_slippage_bps": None,
        "notional_usd": 0.0 if missing else max_notional,
        "stop_condition_triggered": bool(missing),
        "post_run_review_status": "blocked_before_paper_order_intent" if missing else "paper_fill_simulated",
        "missing_order_fields": missing,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
    }


def build_artifact(*, artifacts_dir: Path, explicit_authorization: bool) -> dict[str, Any]:
    snapshot_module = _load_snapshot_module()
    summary = snapshot_module.build_summary(artifacts_dir)
    canary = summary.get("single_venue_paper_only_canary_authorization_package", {})
    if not isinstance(canary, Mapping):
        canary = {}
    caps = canary.get("caps", {}) if isinstance(canary.get("caps"), Mapping) else {}
    max_candidates = int(caps.get("max_candidate_count", 0) or 0)
    max_notional = float(caps.get("max_notional_per_order_usd", 1.0) or 1.0)
    source_rows = canary.get("rows", [])
    selected_rows = source_rows[:max_candidates] if isinstance(source_rows, list) and max_candidates > 0 else []
    timestamp = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    env = _safe_env_contract()
    env_blockers = _env_blockers(env)
    rows = [
        _paper_row(row, timestamp=timestamp, max_notional=max_notional)
        for row in selected_rows
        if isinstance(row, Mapping)
    ]
    row_blockers = sorted({field for row in rows for field in row.get("missing_order_fields", [])})
    return {
        "schema_version": "paper_only_canary_execution_v1",
        "created_at_utc": timestamp,
        "explicit_user_paper_authorization_recorded": bool(explicit_authorization),
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "trading_ready": False,
        "safe_env_contract": env,
        "safe_env_blockers": env_blockers,
        "canary_package_ready": canary.get("paper_canary_authorization_package_ready") is True,
        "source_positive_expectation_candidate_count": int(canary.get("positive_expectation_candidate_count", 0) or 0),
        "selected_candidate_count": len(rows),
        "max_candidate_count": max_candidates,
        "max_notional_per_order_usd": max_notional,
        "live_submit_attempts": 0,
        "executions_submitted": 0,
        "submitted_order_count": 0 if row_blockers or env_blockers else len(rows),
        "blockers": env_blockers
        + (["paper_order_payload_missing_or_incomplete"] if row_blockers else [])
        + ([] if explicit_authorization else ["explicit_user_paper_authorization_record_missing"]),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Record a bounded paper-only canary execution attempt.")
    parser.add_argument("--artifacts-dir", type=Path, default=Path("data/observe/artifacts"))
    parser.add_argument("--explicit-user-paper-authorization", action="store_true")
    args = parser.parse_args()
    artifact = build_artifact(
        artifacts_dir=args.artifacts_dir,
        explicit_authorization=args.explicit_user_paper_authorization,
    )
    args.artifacts_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = args.artifacts_dir / f"paper-only-canary-execution-{stamp}.json"
    path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"artifact": str(path), "blockers": artifact["blockers"], "rows": len(artifact["rows"])}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
