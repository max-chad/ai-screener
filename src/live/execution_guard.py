from __future__ import annotations

import json
import math
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from src.live.polymarket_executor import ExecutionBurstGuardState


@dataclass(slots=True, frozen=True)
class ExecutionGuardControl:
    force_block: bool = False
    manual_reset: bool = False


def _fail_closed_guard_state() -> ExecutionBurstGuardState:
    return ExecutionBurstGuardState(
        error_streak=1,
        submit_error_streak=0,
        reconcile_error_streak=0,
        tripped=True,
        cooldown_until=None,
    )


def load_guard_state(path: Path) -> ExecutionBurstGuardState:
    if not path.exists():
        return ExecutionBurstGuardState()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return _fail_closed_guard_state()
    if not isinstance(payload, dict):
        return _fail_closed_guard_state()
    error_streak = payload.get("error_streak", 0)
    submit_error_streak = payload.get("submit_error_streak", 0)
    reconcile_error_streak = payload.get("reconcile_error_streak", 0)
    tripped = payload.get("tripped", False)
    cooldown_until = payload.get("cooldown_until")
    try:
        streak = max(0, int(error_streak))
    except (TypeError, ValueError):
        streak = 0
    try:
        submit_streak = max(0, int(submit_error_streak))
    except (TypeError, ValueError):
        submit_streak = 0
    try:
        reconcile_streak = max(0, int(reconcile_error_streak))
    except (TypeError, ValueError):
        reconcile_streak = 0
    if not isinstance(tripped, bool):
        return _fail_closed_guard_state()
    tripped_flag = tripped
    if cooldown_until is None:
        cooldown_value = None
    else:
        try:
            cooldown_value = float(cooldown_until)
        except (TypeError, ValueError):
            return _fail_closed_guard_state()
        if not math.isfinite(cooldown_value):
            return _fail_closed_guard_state()
    return ExecutionBurstGuardState(
        error_streak=streak,
        submit_error_streak=submit_streak,
        reconcile_error_streak=reconcile_streak,
        tripped=tripped_flag,
        cooldown_until=cooldown_value,
    )


def save_guard_state(path: Path, state: ExecutionBurstGuardState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "error_streak": int(max(0, state.error_streak)),
        "submit_error_streak": int(max(0, state.submit_error_streak)),
        "reconcile_error_streak": int(max(0, state.reconcile_error_streak)),
        "tripped": bool(state.tripped),
        "cooldown_until": float(state.cooldown_until) if state.cooldown_until is not None else None,
    }
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp_path.open("xb") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        try:
            directory_fd = os.open(str(path.parent), os.O_RDONLY)
        except OSError:
            directory_fd = None
        if directory_fd is not None:
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass


def apply_guard_control(state: ExecutionBurstGuardState, control: ExecutionGuardControl) -> ExecutionBurstGuardState:
    next_state = ExecutionBurstGuardState(
        error_streak=max(0, int(state.error_streak)),
        submit_error_streak=max(0, int(state.submit_error_streak)),
        reconcile_error_streak=max(0, int(state.reconcile_error_streak)),
        tripped=bool(state.tripped),
        cooldown_until=state.cooldown_until,
    )
    if control.manual_reset:
        next_state.error_streak = 0
        next_state.submit_error_streak = 0
        next_state.reconcile_error_streak = 0
        next_state.tripped = False
        next_state.cooldown_until = None
    if control.force_block:
        next_state.tripped = True
    return next_state
