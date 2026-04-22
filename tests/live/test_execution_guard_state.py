from __future__ import annotations

from src.live.execution_guard import (
    ExecutionGuardControl,
    apply_guard_control,
    load_guard_state,
    save_guard_state,
)
from src.live.polymarket_executor import ExecutionBurstGuardState


def test_guard_state_roundtrip_and_manual_reset(tmp_path) -> None:
    state_path = tmp_path / "execution_guard.json"

    original = ExecutionBurstGuardState(
        error_streak=3,
        submit_error_streak=2,
        reconcile_error_streak=1,
        tripped=True,
        cooldown_until=1_700_000_123.5,
    )
    save_guard_state(state_path, original)

    loaded = load_guard_state(state_path)
    assert loaded.error_streak == 3
    assert loaded.submit_error_streak == 2
    assert loaded.reconcile_error_streak == 1
    assert loaded.tripped is True
    assert loaded.cooldown_until == 1_700_000_123.5

    reset = apply_guard_control(loaded, ExecutionGuardControl(force_block=False, manual_reset=True))
    assert reset.error_streak == 0
    assert reset.submit_error_streak == 0
    assert reset.reconcile_error_streak == 0
    assert reset.tripped is False
    assert reset.cooldown_until is None


def test_load_guard_state_resets_legacy_monotonic_cooldown_payload(tmp_path) -> None:
    state_path = tmp_path / "execution_guard.json"
    state_path.write_text(
        '{"error_streak": 3, "submit_error_streak": 2, "reconcile_error_streak": 1, '
        '"tripped": true, "cooldown_until": 370028.037486315}',
        encoding="utf-8",
    )

    loaded = load_guard_state(state_path)

    assert loaded.error_streak == 0
    assert loaded.submit_error_streak == 0
    assert loaded.reconcile_error_streak == 0
    assert loaded.tripped is False
    assert loaded.cooldown_until is None


def test_guard_control_force_block_trips_state() -> None:
    state = ExecutionBurstGuardState(error_streak=0, tripped=False, cooldown_until=None)

    updated = apply_guard_control(state, ExecutionGuardControl(force_block=True, manual_reset=False))
    assert updated.tripped is True
