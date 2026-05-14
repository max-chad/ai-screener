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
_PROTECTED_FILENAMES = {".gitkeep"}
_PROCESS_PATTERNS = ("src.run_cycle", "observe-only-cycle", "ai_screener_observe_only")


@dataclass(frozen=True)
class ObserveCleanupPlan:
    storage_dir: Path
    files: tuple[Path, ...]
    delete_bytes: int
    include_logs: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": _SCHEMA_VERSION,
            "storage_dir": str(self.storage_dir),
            "include_logs": self.include_logs,
            "delete_count": len(self.files),
            "delete_bytes": self.delete_bytes,
            "files": [str(path.relative_to(self.storage_dir)) for path in self.files],
        }


def _is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root)
    except ValueError:
        return False
    return True


def _iter_cleanup_candidates(storage_dir: Path, *, include_logs: bool) -> tuple[Path, ...]:
    root = storage_dir.resolve()
    patterns = list(_DEFAULT_PATTERNS)
    if include_logs:
        patterns.extend(_LOG_PATTERNS)

    candidates: dict[str, Path] = {}
    for pattern in patterns:
        for path in root.glob(pattern):
            if not path.is_file():
                continue
            if path.name in _PROTECTED_FILENAMES:
                continue
            if not _is_inside(path, root):
                raise ValueError(f"cleanup candidate escapes storage dir: {path}")
            candidates[str(path.resolve())] = path.resolve()
    return tuple(sorted(candidates.values(), key=lambda path: str(path.relative_to(root))))


def build_observe_cleanup_plan(storage_dir: str | Path, *, include_logs: bool = False) -> ObserveCleanupPlan:
    root = Path(storage_dir).resolve()
    if not root.exists():
        raise FileNotFoundError(str(root))
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    files = _iter_cleanup_candidates(root, include_logs=include_logs)
    return ObserveCleanupPlan(
        storage_dir=root,
        files=files,
        delete_bytes=sum(path.stat().st_size for path in files),
        include_logs=include_logs,
    )


def observe_process_is_active() -> bool:
    try:
        result = subprocess.run(
            ["pgrep", "-af", "|".join(_PROCESS_PATTERNS)],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except FileNotFoundError:
        return False
    if result.returncode != 0:
        return False
    current_pid = str(__import__("os").getpid())
    for line in result.stdout.splitlines():
        if current_pid in line and "observe_storage_cleanup" in line:
            continue
        if any(pattern in line for pattern in _PROCESS_PATTERNS):
            return True
    return False


def cleanup_observe_storage(
    storage_dir: str | Path,
    *,
    dry_run: bool = True,
    include_logs: bool = False,
    active_process_checker: Callable[[], bool] | None = None,
) -> dict[str, object]:
    checker = active_process_checker or observe_process_is_active
    if checker():
        raise RuntimeError("refusing to clean observe storage while observe/run_cycle process is active")
    plan = build_observe_cleanup_plan(storage_dir, include_logs=include_logs)
    deleted_count = 0
    deleted_bytes = 0
    if not dry_run:
        for path in plan.files:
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
