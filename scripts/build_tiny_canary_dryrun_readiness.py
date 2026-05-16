#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.live.polymarket_capability_probe import probe_polymarket_capabilities  # noqa: E402

ModuleImporter = Callable[[str], object]


_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


def _parse_bool_env(env: Mapping[str, str], name: str, default: bool) -> tuple[bool, str | None]:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default, None
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True, None
    if normalized in _FALSE_VALUES:
        return False, None
    return default, f"{name}_invalid_bool"


def _runbook_status(repo_root: Path) -> dict[str, Any]:
    path = repo_root / "docs/runbooks/tiny-canary-dry-run-readiness.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {"available": False, "path": str(path.relative_to(repo_root)), "blockers": ["runbook_missing"]}
    required_markers = {
        "dry_run_command": "live-canary-smoke.sh",
        "kill_switch_default": "AI_SCREENER_KILL_SWITCH=true",
        "rollback_section": "Rollback",
        "no_live_submit": "AI_SCREENER_EXECUTOR_DRY_RUN=true",
    }
    blockers = [f"runbook_missing_{key}" for key, marker in required_markers.items() if marker not in text]
    return {
        "available": not blockers,
        "path": str(path.relative_to(repo_root)),
        "blockers": blockers,
    }


def build_tiny_canary_dryrun_readiness(
    repo_root: str | Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    importer: ModuleImporter | None = None,
) -> dict[str, Any]:
    """Build a fail-closed B1 readiness closure package without enabling live submit."""
    root = Path(repo_root or Path(__file__).resolve().parents[1]).resolve()
    env_map = env or os.environ
    capability_report = probe_polymarket_capabilities(root, importer=importer)
    capability = asdict(capability_report)
    execution_mode = (env_map.get("AI_SCREENER_EXECUTION_MODE") or "live_canary").strip()
    live_enabled, live_enabled_error = _parse_bool_env(env_map, "AI_SCREENER_LIVE_ENABLED", False)
    kill_switch, kill_switch_error = _parse_bool_env(env_map, "AI_SCREENER_KILL_SWITCH", True)
    dry_run, dry_run_error = _parse_bool_env(env_map, "AI_SCREENER_EXECUTOR_DRY_RUN", True)
    bool_errors = [error for error in (live_enabled_error, kill_switch_error, dry_run_error) if error]
    safety_blockers: list[str] = []
    if execution_mode != "live_canary":
        safety_blockers.append("execution_mode_not_live_canary")
    if live_enabled:
        safety_blockers.append("live_enabled_must_remain_false_for_b1")
    if not kill_switch:
        safety_blockers.append("kill_switch_must_remain_on_for_b1")
    if not dry_run:
        safety_blockers.append("executor_dry_run_must_remain_true_for_b1")
    safety_blockers.extend(bool_errors)
    runbook = _runbook_status(root)
    capability_blockers = list(capability_report.readiness.blockers)
    if not capability_report.readiness.operationally_ready:
        capability_blockers.append("capability_probe_not_operationally_ready")
    blockers = [*capability_blockers, *safety_blockers, *runbook["blockers"]]
    return {
        "schema_version": "tiny_canary_dryrun_readiness_v1",
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "separate_pr_required": True,
        "explicit_user_approval_required_before_live": True,
        "ready": not blockers,
        "blockers": blockers,
        "capability_probe": capability,
        "safety_defaults": {
            "execution_mode": execution_mode,
            "live_enabled": live_enabled,
            "kill_switch": kill_switch,
            "executor_dry_run": dry_run,
            "ready": not safety_blockers,
            "blockers": safety_blockers,
        },
        "runbook": runbook,
        "readiness_command": "AI_SCREENER_EXECUTOR_DRY_RUN=true AI_SCREENER_KILL_SWITCH=true AI_SCREENER_LIVE_ENABLED=false python scripts/build_tiny_canary_dryrun_readiness.py --pretty",
        "dry_run_smoke_command": None,
        "dry_run_smoke_blocked_reason": "existing live-canary-smoke preflight intentionally requires live-enabled/kill-switch-off canary settings; B1 does not relax that gate",
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build B1 tiny-canary dry-run readiness closure package.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    payload = build_tiny_canary_dryrun_readiness(args.repo_root)
    print(json.dumps(payload, sort_keys=True, indent=2 if args.pretty else None))
    return 0 if payload["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
