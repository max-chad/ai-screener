from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

_SCHEMA_VERSION = 1
_DEFAULT_PATTERNS = ("artifacts/*", "*.jsonl", "observe-cycle-stdout.*.json")
_LOG_PATTERNS = ("logs/*",)
_PROTECTED_FILENAMES = {".gitkeep", ".observe-cycle.lock"}
_PROCESS_PATTERNS = ("src.run_cycle", "observe-only-cycle", "ai_screener_observe_only")


@dataclass(frozen=True)
class ObserveCleanupPlan:
    storage_dir: Path
    files: tuple[Path, ...]
    delete_bytes: int
    include_logs: bool
    protected_referenced_artifacts: tuple[Path, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": _SCHEMA_VERSION,
            "storage_dir": str(self.storage_dir),
            "include_logs": self.include_logs,
            "delete_count": len(self.files),
            "delete_bytes": self.delete_bytes,
            "files": [path.relative_to(self.storage_dir).as_posix() for path in self.files],
            "retention_policy": "protect_complete_cycle_manifest_references_v1",
            "protected_referenced_artifact_count": len(self.protected_referenced_artifacts),
            "protected_referenced_artifacts": [
                path.relative_to(self.storage_dir).as_posix() for path in self.protected_referenced_artifacts
            ],
        }


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root)
    except ValueError:
        return False
    return True


def _require_direct_path(path: Path) -> None:
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"refusing linked cleanup path: {path.name}")


def _cleanup_root(storage_dir: str | Path, *, include_logs: bool) -> Path:
    requested = Path(storage_dir)
    if requested.is_symlink():
        raise ValueError("refusing linked cleanup root")
    root = requested.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    _require_direct_path(root / "artifacts")
    if include_logs:
        _require_direct_path(root / "logs")
    return root


def _iter_cleanup_candidates(root: Path, *, include_logs: bool) -> tuple[Path, ...]:
    patterns = list(_DEFAULT_PATTERNS)
    if include_logs:
        patterns.extend(_LOG_PATTERNS)

    candidates: dict[str, Path] = {}
    for pattern in patterns:
        for path in root.glob(pattern):
            _require_direct_path(path)
            if not path.is_file():
                continue
            if path.name in _PROTECTED_FILENAMES:
                continue
            candidates[str(path)] = path
    return tuple(sorted(candidates.values(), key=lambda path: str(path.relative_to(root))))


def _load_json_object(path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _safe_artifact_child(artifacts_dir: Path, name: object) -> Path | None:
    if not isinstance(name, str) or not name.strip():
        return None
    candidate_name = name.strip()
    if "/" in candidate_name or "\\" in candidate_name or candidate_name.startswith("."):
        return None
    path = (artifacts_dir / candidate_name).resolve()
    if not _is_inside(path, artifacts_dir):
        return None
    return path


def _protected_artifacts_from_complete_manifests(storage_dir: Path) -> tuple[Path, ...]:
    artifacts_dir = (storage_dir / "artifacts").resolve()
    if not artifacts_dir.is_dir():
        return ()
    protected: dict[str, Path] = {}
    for cycle_path in sorted(artifacts_dir.glob("cycle-*.json")):
        if cycle_path.name.endswith(".complete.json"):
            continue
        payload = _load_json_object(cycle_path)
        if payload is None or payload.get("cycle_complete") is not True:
            continue
        marker_path = _safe_artifact_child(artifacts_dir, payload.get("cycle_completion_marker_path"))
        if marker_path is None:
            continue
        marker_payload = _load_json_object(marker_path)
        if marker_payload is None or marker_payload.get("cycle_artifact_path") != cycle_path.name:
            continue
        protected[str(cycle_path.resolve())] = cycle_path.resolve()
        protected[str(marker_path.resolve())] = marker_path.resolve()
        if payload.get("artifact_lineage_ready") is not True:
            continue
        rows = payload.get("artifact_lineage_rows")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            artifact_path = _safe_artifact_child(artifacts_dir, row.get("artifact_path"))
            if artifact_path is not None and artifact_path.is_file():
                protected[str(artifact_path.resolve())] = artifact_path.resolve()
    return tuple(sorted(protected.values(), key=lambda path: str(path.relative_to(storage_dir))))


def build_observe_cleanup_plan(storage_dir: str | Path, *, include_logs: bool = False) -> ObserveCleanupPlan:
    root = _cleanup_root(storage_dir, include_logs=include_logs)
    candidates = _iter_cleanup_candidates(root, include_logs=include_logs)
    protected = _protected_artifacts_from_complete_manifests(root)
    protected_keys = set(protected)
    files = tuple(path for path in candidates if path not in protected_keys)
    return ObserveCleanupPlan(
        storage_dir=root,
        files=files,
        delete_bytes=sum(path.stat().st_size for path in files),
        include_logs=include_logs,
        protected_referenced_artifacts=protected,
    )


def observe_process_is_active() -> bool | None:
    try:
        result = subprocess.run(
            ["pgrep", "-f", "|".join(_PROCESS_PATTERNS)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode not in (0, 1):
        return None
    return result.returncode == 0


def cleanup_observe_storage(
    storage_dir: str | Path,
    *,
    dry_run: bool = True,
    include_logs: bool = False,
    active_process_checker: Callable[[], bool | None] | None = None,
) -> dict[str, object]:
    checker = active_process_checker or observe_process_is_active
    active = checker()
    if active:
        raise RuntimeError("refusing to clean observe storage while observe/run_cycle process is active")
    if dry_run:
        return _run_cleanup_plan(build_observe_cleanup_plan(storage_dir, include_logs=include_logs), dry_run=True)
    if active is not False:
        raise RuntimeError("refusing to apply cleanup because pgrep could not verify process state")

    from src.run_cycle import _acquire_observe_cycle_lock, _write_json_artifact_atomic

    root = _cleanup_root(storage_dir, include_logs=include_logs)
    artifacts = root / "artifacts"
    lock_path = artifacts / ".observe-cycle.lock"
    if lock_path.exists() or lock_path.is_symlink():
        raise RuntimeError("refusing cleanup while an observe cycle lock exists")
    report_path = root / "retention_cleanup_report.json"
    _require_direct_path(report_path)
    if report_path.exists() and not report_path.is_file():
        raise ValueError("cleanup report must be a regular file")
    with _acquire_observe_cycle_lock(artifacts, cycle_id=None):
        plan = build_observe_cleanup_plan(root, include_logs=include_logs)
        payload = _run_cleanup_plan(plan, dry_run=False)
        _write_json_artifact_atomic(report_path, payload)
        return payload


def _run_cleanup_plan(plan: ObserveCleanupPlan, *, dry_run: bool) -> dict[str, object]:
    deleted_count = 0
    deleted_bytes = 0
    if not dry_run:
        for path in plan.files:
            _require_direct_path(path)
            size = path.stat().st_size
            path.unlink()
            deleted_count += 1
            deleted_bytes += size
    payload = plan.as_dict()
    payload.update(
        {
            "dry_run": dry_run,
            "deleted_count": deleted_count,
            "deleted_bytes": deleted_bytes,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "cleanup_report_path": "retention_cleanup_report.json",
        }
    )
    return payload


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Safely clean stale observe-only data/artifacts before a fresh corpus run.")
    parser.add_argument("storage_dir", type=Path, help="Observe storage directory, e.g. data/observe")
    parser.add_argument("--apply", action="store_true", help="Delete files. Without this flag, only prints a dry-run plan.")
    parser.add_argument("--include-logs", action="store_true", help="Also delete observe logs. Logs are kept by default for auditability.")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    payload = cleanup_observe_storage(args.storage_dir, dry_run=not args.apply, include_logs=args.include_logs)
    print(json.dumps(payload, indent=args.indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
