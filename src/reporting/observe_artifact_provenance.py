from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__ is None or __package__ == "":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_DEFAULT_REQUIRED_ARTIFACT_PREFIXES = (
    "hyperliquid-observe",
    "venue-evidence",
    "cross-venue-equivalence",
    "cross-venue-ev",
    "shadow-execution-replay",
    "observe-sample-quality",
    "polymarket-probe-quality",
)


def _load_json_object(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _cycle_id_from_name(path: Path) -> int | None:
    name = path.name
    if not name.startswith("cycle-") or not name.endswith(".json") or name.endswith(".complete.json"):
        return None
    raw = name.removeprefix("cycle-").removesuffix(".json")
    try:
        return int(raw)
    except ValueError:
        return None


def _hash_file(path: Path) -> tuple[int, str] | None:
    try:
        content = path.read_bytes()
    except OSError:
        return None
    return len(content), hashlib.sha256(content).hexdigest()


def _validate_completion_marker(cycle_path: Path, cycle_id: int, payload: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    marker_name = payload.get("cycle_completion_marker_path")
    details: dict[str, Any] = {"marker_path": marker_name if isinstance(marker_name, str) else None}
    if payload.get("cycle_complete") is not True:
        details["reason"] = "cycle_not_marked_complete"
        return False, details
    if not isinstance(marker_name, str) or marker_name.strip() != f"cycle-{cycle_id}.complete.json":
        details["reason"] = "missing_or_unexpected_marker_path"
        return False, details
    marker_path = cycle_path.parent / marker_name.strip()
    marker_payload = _load_json_object(marker_path)
    if marker_payload is None:
        details["reason"] = "marker_unreadable"
        return False, details
    details["marker_path"] = marker_path.name
    if marker_payload.get("schema_version") != 1:
        details["reason"] = "marker_schema_version_invalid"
        return False, details
    if marker_payload.get("marker_schema") != "cycle_completion_marker_v1":
        details["reason"] = "marker_schema_invalid"
        return False, details
    if marker_payload.get("cycle_complete") is not True:
        details["reason"] = "marker_not_complete"
        return False, details
    if marker_payload.get("cycle_id") != cycle_id:
        details["reason"] = "marker_cycle_id_mismatch"
        return False, details
    if marker_payload.get("cycle_artifact_path") != cycle_path.name:
        details["reason"] = "marker_artifact_path_mismatch"
        return False, details
    hashed = _hash_file(cycle_path)
    if hashed is None:
        details["reason"] = "cycle_artifact_unreadable"
        return False, details
    artifact_bytes, artifact_sha256 = hashed
    details.update({"cycle_artifact_bytes": artifact_bytes, "cycle_artifact_sha256": artifact_sha256})
    if marker_payload.get("cycle_artifact_sha256") != artifact_sha256:
        details["reason"] = "marker_sha256_mismatch"
        return False, details
    if marker_payload.get("cycle_artifact_bytes") != artifact_bytes:
        details["reason"] = "marker_bytes_mismatch"
        return False, details
    return True, details


def _validated_lineage_paths(artifacts_dir: Path, payload: Mapping[str, Any], cycle_id: int) -> tuple[list[str], int]:
    rows = payload.get("artifact_lineage_rows")
    if not isinstance(rows, list):
        return [], 0
    paths: list[str] = []
    invalid_count = 0
    suffix = f"-cycle-{cycle_id}.json"
    for row in rows:
        if not isinstance(row, dict):
            invalid_count += 1
            continue
        artifact_path = row.get("artifact_path")
        if not isinstance(artifact_path, str):
            invalid_count += 1
            continue
        if "/" in artifact_path or "\\" in artifact_path or artifact_path.startswith("."):
            invalid_count += 1
            continue
        if not artifact_path.endswith(suffix):
            invalid_count += 1
            continue
        if row.get("artifact_provenance") != "observed_file_hash":
            invalid_count += 1
            continue
        hashed = _hash_file(artifacts_dir / artifact_path)
        if hashed is None:
            invalid_count += 1
            continue
        artifact_bytes, artifact_sha256 = hashed
        if row.get("artifact_bytes") != artifact_bytes or row.get("artifact_sha256") != artifact_sha256:
            invalid_count += 1
            continue
        paths.append(artifact_path)
    return sorted(set(paths)), invalid_count


def _retained_prefixes(paths: Sequence[str], required_artifact_prefixes: Sequence[str], cycle_id: int) -> set[str]:
    retained: set[str] = set()
    for prefix in required_artifact_prefixes:
        expected = f"{prefix}-cycle-{cycle_id}.json"
        if expected in paths:
            retained.add(prefix)
    return retained


def _cycle_report(
    cycle_path: Path,
    *,
    required_artifact_prefixes: Sequence[str],
) -> dict[str, Any]:
    cycle_id = _cycle_id_from_name(cycle_path)
    if cycle_id is None:
        return {
            "path": cycle_path.name,
            "ready": False,
            "blockers": ["invalid_cycle_filename"],
        }
    payload = _load_json_object(cycle_path)
    if payload is None:
        return {
            "cycle_id": cycle_id,
            "path": cycle_path.name,
            "ready": False,
            "blockers": ["cycle_artifact_unreadable"],
        }
    if payload.get("cycle_id") not in (None, cycle_id):
        return {
            "cycle_id": cycle_id,
            "path": cycle_path.name,
            "ready": False,
            "blockers": ["cycle_id_mismatch"],
        }
    marker_valid, marker_details = _validate_completion_marker(cycle_path, cycle_id, payload)
    lineage_paths, invalid_lineage_row_count = _validated_lineage_paths(cycle_path.parent, payload, cycle_id)
    retained_prefixes = _retained_prefixes(lineage_paths, required_artifact_prefixes, cycle_id)
    missing_prefixes = [prefix for prefix in required_artifact_prefixes if prefix not in retained_prefixes]
    blockers: list[str] = []
    if not marker_valid:
        blockers.append("invalid_completion_marker")
    if payload.get("artifact_lineage_ready") is not True or not lineage_paths:
        blockers.append("artifact_lineage_missing")
    if invalid_lineage_row_count:
        blockers.append("retained_artifact_missing_or_hash_mismatch")
    if missing_prefixes:
        blockers.append("missing_required_retained_artifact")
    return {
        "cycle_id": cycle_id,
        "path": cycle_path.name,
        "ready": not blockers,
        "blockers": blockers,
        "completion_marker_valid": marker_valid,
        "completion_marker": marker_details,
        "artifact_lineage_ready": payload.get("artifact_lineage_ready") is True,
        "artifact_lineage_row_count": len(lineage_paths),
        "invalid_lineage_row_count": invalid_lineage_row_count,
        "retained_required_artifact_count": len(retained_prefixes),
        "retained_artifact_paths": lineage_paths,
        "missing_required_artifact_prefixes": missing_prefixes,
        "has_forecast_oos_calibration_report": isinstance(payload.get("forecast_oos_calibration_report"), dict),
        "has_observe_profitability_calibration": "observe_profitability_calibration_schema" in payload,
    }


def build_observe_artifact_provenance_report(
    artifacts_dir: str | Path,
    *,
    required_artifact_prefixes: Sequence[str] = _DEFAULT_REQUIRED_ARTIFACT_PREFIXES,
    latest_n: int | None = None,
) -> dict[str, Any]:
    artifacts_path = Path(artifacts_dir)
    cycle_paths = sorted(
        [path for path in artifacts_path.glob("cycle-*.json") if _cycle_id_from_name(path) is not None],
        key=lambda path: (_cycle_id_from_name(path) or -1, path.name),
    )
    if latest_n is not None and latest_n > 0:
        cycle_paths = cycle_paths[-latest_n:]
    cycles = [_cycle_report(path, required_artifact_prefixes=required_artifact_prefixes) for path in cycle_paths]
    blocker_counts: Counter[str] = Counter()
    for cycle in cycles:
        blocker_counts.update(cycle.get("blockers", []))
    ready_cycles = [cycle for cycle in cycles if cycle.get("ready")]
    latest_cycle_id = max((cycle["cycle_id"] for cycle in cycles if isinstance(cycle.get("cycle_id"), int)), default=None)
    status = "ok" if cycles and not blocker_counts else "blocked"
    if not cycles:
        blocker_counts["no_cycle_artifacts"] += 1
    return {
        "schema": "observe_artifact_provenance_report_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "artifacts_dir": str(artifacts_path),
        "status": status if cycles else "blocked",
        "cycle_count": len(cycles),
        "ready_cycle_count": len(ready_cycles),
        "latest_cycle_id": latest_cycle_id,
        "required_artifact_prefixes": list(required_artifact_prefixes),
        "blocker_counts": dict(sorted(blocker_counts.items())),
        "cycles": cycles,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Report observe artifact retention and provenance readiness.")
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--required-artifact-prefix", action="append", default=None)
    parser.add_argument("--latest-n", type=int, default=None)
    parser.add_argument("--indent", type=int, default=2)
    args = parser.parse_args(argv)
    prefixes = tuple(args.required_artifact_prefix or _DEFAULT_REQUIRED_ARTIFACT_PREFIXES)
    report = build_observe_artifact_provenance_report(
        args.artifacts_dir,
        required_artifact_prefixes=prefixes,
        latest_n=args.latest_n,
    )
    indent = None if args.indent == 0 else args.indent
    print(json.dumps(report, indent=indent, sort_keys=True))
    return 0 if report["status"] == "ok" else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
