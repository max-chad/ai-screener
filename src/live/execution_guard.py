from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from src.live.polymarket_executor import ExecutionBurstGuardState

# Guard cooldowns are persisted as wall-clock epoch seconds; lower values are
# treated as legacy monotonic leftovers from older runtimes and reset on load.
_EPOCH_FLOOR = 946684800.0


@dataclass(slots=True, frozen=True)
class ExecutionGuardControl:
    force_block: bool = False
    manual_reset: bool = False


def _normalize_cooldown_value(raw_value: object) -> float | None:
    if raw_value is None:
        return None
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def load_guard_state(path: Path) -> ExecutionBurstGuardState:
    if not path.exists():
        return ExecutionBurstGuardState()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return ExecutionBurstGuardState()
    if not isinstance(payload, dict):
        return ExecutionBurstGuardState()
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
    tripped_flag = bool(tripped)
    cooldown_value = _normalize_cooldown_value(cooldown_until)
    if cooldown_value is not None and cooldown_value < _EPOCH_FLOOR:
        cooldown_value = None
        if tripped_flag:
            streak = 0
            submit_streak = 0
            reconcile_streak = 0
            tripped_flag = False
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
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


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
