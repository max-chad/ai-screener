from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_SCHEMA_VERSION = 1
_DEFAULT_OBSERVE_STORAGE_DIR = Path("data/observe")
_DEFAULT_MAX_ARTIFACT_AGE_SECONDS = 2 * 60 * 60
_DEFAULT_MAX_LOCK_AGE_SECONDS = 6 * 60 * 60
_SAFETY_SCOPE = {
    "advisory_only": True,
    "not_for_runtime_policy": True,
    "live_authorized": False,
    "canary_authorized": False,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_datetime(raw: str | None) -> datetime:
    if not raw:
        return _utc_now()
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _latest_cycle_artifact(artifacts_dir: Path) -> Path | None:
    candidates: list[tuple[float, Path]] = []
    for path in artifacts_dir.glob("cycle-*.json"):
        if path.name.endswith(".complete.json"):
            continue
        try:
            if not path.is_file():
                continue
            candidates.append((path.stat().st_mtime, path))
        except OSError:
            continue
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"_read_error": str(exc)}
    return payload if isinstance(payload, dict) else {"_read_error": "json_payload_not_object"}


def _pid_is_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _process_start_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    parts = stat.rsplit(")", 1)
    if len(parts) != 2:
        return None
    fields = parts[1].strip().split()
    if len(fields) <= 19:
        return None
    try:
        return int(fields[19])
    except ValueError:
        return None


def _lock_created_at(lock_payload: dict[str, Any], lock_path: Path) -> datetime | None:
    raw = lock_payload.get("created_at")
    if isinstance(raw, str) and raw.strip():
        try:
            return _parse_datetime(raw)
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(lock_path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _lock_findings(lock_path: Path, *, now: datetime, max_lock_age_seconds: int) -> list[dict[str, Any]]:
    if not lock_path.exists():
        return []
    try:
        payload = _read_json(lock_path)
    except OSError:
        return []
    if "_read_error" in payload:
        try:
            age_seconds = max(0.0, now.timestamp() - lock_path.stat().st_mtime)
        except OSError:
            return []
        if age_seconds >= max_lock_age_seconds:
            return [
                {
                    "code": "stale_malformed_writer_lock",
                    "severity": "critical",
                    "lock_path": str(lock_path),
                    "age_seconds": int(age_seconds),
                    "error": payload["_read_error"],
                }
            ]
        return []

    pid = payload.get("pid")
    expected_start_ticks = payload.get("process_start_ticks")
    actual_start_ticks = _process_start_ticks(pid) if isinstance(pid, int) and pid > 0 else None
    pid_running = isinstance(pid, int) and _pid_is_running(pid)
    pid_reused = (
        pid_running
        and isinstance(expected_start_ticks, int)
        and (actual_start_ticks is None or actual_start_ticks != expected_start_ticks)
    )
    created_at = _lock_created_at(payload, lock_path)
    age_seconds = int(max(0.0, (now - created_at).total_seconds())) if created_at is not None else None
    if pid_running and not pid_reused and (age_seconds is None or age_seconds < max_lock_age_seconds):
        return []
    if not pid_running or pid_reused:
        return [
            {
                "code": "stale_dead_writer_lock",
                "severity": "critical",
                "lock_path": str(lock_path),
                "age_seconds": age_seconds,
                "lock_payload": payload,
            }
        ]
    return [
        {
            "code": "stale_active_writer_lock",
            "severity": "critical",
            "lock_path": str(lock_path),
            "age_seconds": age_seconds,
            "lock_payload": payload,
        }
    ]


def _artifact_findings(
    storage_dir: Path,
    *,
    now: datetime,
    max_artifact_age_seconds: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    artifacts_dir = storage_dir / "artifacts"
    latest_path = _latest_cycle_artifact(artifacts_dir)
    if latest_path is None:
        return {
            "available": False,
            "observe_storage_dir": str(storage_dir),
            "artifacts_dir": str(artifacts_dir),
        }, [
            {
                "code": "latest_artifact_missing",
                "severity": "critical",
                "artifacts_dir": str(artifacts_dir),
            }
        ]

    try:
        payload = _read_json(latest_path)
        mtime = datetime.fromtimestamp(latest_path.stat().st_mtime, tz=timezone.utc)
    except OSError as exc:
        return {
            "available": False,
            "observe_storage_dir": str(storage_dir),
            "artifacts_dir": str(artifacts_dir),
            "path": str(latest_path),
        }, [
            {
                "code": "latest_artifact_unavailable",
                "severity": "critical",
                "path": str(latest_path),
                "error": str(exc),
            }
        ]
    age_seconds = int(max(0.0, (now - mtime).total_seconds()))
    latest = {
        "available": True,
        "path": str(latest_path),
        "age_seconds": age_seconds,
        "cycle_id": payload.get("cycle_id"),
        "execution_mode": payload.get("execution_mode"),
        "executor_dry_run": payload.get("executor_dry_run"),
        "live_allowed": payload.get("live_allowed"),
        "live_submit_attempts_in_cycle": payload.get("live_submit_attempts_in_cycle"),
        "executions_submitted": payload.get("executions_submitted"),
        "artifact_lineage_ready": payload.get("artifact_lineage_ready"),
    }
    findings: list[dict[str, Any]] = []
    if "_read_error" in payload:
        findings.append(
            {
                "code": "latest_artifact_unreadable",
                "severity": "critical",
                "path": str(latest_path),
                "error": payload["_read_error"],
            }
        )
        return latest, findings
    if age_seconds > max_artifact_age_seconds:
        findings.append(
            {
                "code": "latest_artifact_stale",
                "severity": "critical",
                "path": str(latest_path),
                "age_seconds": age_seconds,
                "max_age_seconds": max_artifact_age_seconds,
            }
        )
    if payload.get("live_submit_attempts_in_cycle") not in (None, 0):
        findings.append(
            {
                "code": "live_submit_attempt_anomaly",
                "severity": "critical",
                "path": str(latest_path),
                "live_submit_attempts_in_cycle": payload.get("live_submit_attempts_in_cycle"),
            }
        )
    if payload.get("executions_submitted") not in (None, 0):
        findings.append(
            {
                "code": "execution_submission_anomaly",
                "severity": "critical",
                "path": str(latest_path),
                "executions_submitted": payload.get("executions_submitted"),
            }
        )
    if payload.get("live_allowed") not in (None, False, 0):
        findings.append(
            {
                "code": "live_allowed_anomaly",
                "severity": "critical",
                "path": str(latest_path),
                "live_allowed": payload.get("live_allowed"),
            }
        )
    return latest, findings


def build_observe_health_watchdog_report(
    *,
    observe_storage_dir: str | Path = _DEFAULT_OBSERVE_STORAGE_DIR,
    max_artifact_age_seconds: int = _DEFAULT_MAX_ARTIFACT_AGE_SECONDS,
    max_lock_age_seconds: int = _DEFAULT_MAX_LOCK_AGE_SECONDS,
    now: datetime | None = None,
) -> dict[str, Any]:
    storage_dir = Path(observe_storage_dir)
    effective_now = now or _utc_now()
    latest, findings = _artifact_findings(
        storage_dir,
        now=effective_now,
        max_artifact_age_seconds=max_artifact_age_seconds,
    )
    findings.extend(
        _lock_findings(
            storage_dir / "artifacts" / ".observe-cycle.lock",
            now=effective_now,
            max_lock_age_seconds=max_lock_age_seconds,
        )
    )
    status = "healthy" if not findings else "alert"
    return {
        "schema_version": _SCHEMA_VERSION,
        "watchdog": "observe_health",
        "status": status,
        "no_agent_watchdog": True,
        "quiet_when_healthy": True,
        "observe_storage_dir": str(storage_dir),
        "checked_at": effective_now.isoformat(),
        "latest_artifact": latest,
        "findings": findings,
        "safety": dict(_SAFETY_SCOPE),
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="No-agent observe health watchdog; prints only on alert by default.")
    parser.add_argument("--observe-storage-dir", type=Path, default=_DEFAULT_OBSERVE_STORAGE_DIR)
    parser.add_argument("--max-artifact-age-seconds", type=int, default=_DEFAULT_MAX_ARTIFACT_AGE_SECONDS)
    parser.add_argument("--max-lock-age-seconds", type=int, default=_DEFAULT_MAX_LOCK_AGE_SECONDS)
    parser.add_argument("--now", default=None, help="UTC timestamp override for deterministic tests.")
    parser.add_argument("--print-healthy", action="store_true", help="Print healthy JSON instead of staying silent.")
    parser.add_argument("--exit-zero-on-alert", action="store_true", help="Use for no_agent cron delivery so alert stdout is delivered instead of scheduler error noise.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    report = build_observe_health_watchdog_report(
        observe_storage_dir=args.observe_storage_dir,
        max_artifact_age_seconds=args.max_artifact_age_seconds,
        max_lock_age_seconds=args.max_lock_age_seconds,
        now=_parse_datetime(args.now),
    )
    if report["status"] != "healthy" or args.print_healthy:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    if report["status"] == "healthy" or args.exit_zero_on_alert:
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
