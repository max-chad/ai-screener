from __future__ import annotations

import pytest

from src.live.order_state_machine import OrderStateMachine


def test_order_state_machine_applies_valid_progression_into_terminal_fill() -> None:
    machine = OrderStateMachine()
    machine.record_submission("ord-1", observed_at=100.0)
    machine.apply_status("ord-1", "open", observed_at=101.0)
    machine.apply_status("ord-1", "partially_filled", observed_at=102.0)

    final = machine.apply_status("ord-1", "filled", observed_at=103.0)

    assert final.state == "filled"
    assert final.terminal is True
    assert final.cancel_requested is False
    assert final.last_status == "filled"
    assert final.updated_at == pytest.approx(103.0)
    assert final.terminal_at == pytest.approx(103.0)


def test_order_state_machine_preserves_cancel_requested_until_terminal_resolution() -> None:
    machine = OrderStateMachine()
    machine.record_submission("ord-2", observed_at=10.0)
    machine.apply_status("ord-2", "open", observed_at=11.0)

    pending = machine.mark_cancel_requested("ord-2", observed_at=12.0)
    still_pending = machine.apply_status("ord-2", "open", observed_at=13.0)
    resolved = machine.apply_status("ord-2", "canceled", observed_at=14.0)

    assert pending.state == "cancel_requested"
    assert pending.cancel_requested is True
    assert still_pending.state == "cancel_requested"
    assert still_pending.cancel_requested is True
    assert resolved.state == "canceled"
    assert resolved.cancel_requested is False
    assert resolved.terminal is True
    assert resolved.terminal_at == pytest.approx(14.0)


def test_order_state_machine_rejects_regression_after_terminal_state() -> None:
    machine = OrderStateMachine()
    machine.record_submission("ord-3", observed_at=1.0)
    machine.apply_status("ord-3", "rejected", observed_at=2.0)

    with pytest.raises(ValueError, match="terminal"):
        machine.apply_status("ord-3", "open", observed_at=3.0)
