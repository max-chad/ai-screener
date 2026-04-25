from __future__ import annotations

from src.live.order_manager import OrderManager


def test_order_manager_records_submitted_orders_in_active_ledger() -> None:
    manager = OrderManager()

    tracked = manager.register_submitted(
        "ord-1",
        market_id="m-safe",
        token_id="tok-1",
        side="buy",
        client_order_id="cid-1",
        limit_price=0.42,
        notional=2.0,
        adapter_kind="target",
    )

    assert tracked.order_id == "ord-1"
    assert tracked.lifecycle_state == "submitted"
    assert tracked.terminal is False
    assert tracked.cancel_requested is False
    assert manager.get("ord-1") == tracked
    assert manager.active_order_ids() == ("ord-1",)



def test_order_manager_reconcile_moves_orders_into_terminal_states() -> None:
    manager = OrderManager()
    manager.register_submitted(
        "ord-2",
        market_id="m-safe",
        token_id="tok-1",
        side="buy",
        client_order_id="cid-2",
        limit_price=0.5,
        notional=3.0,
        adapter_kind="target",
    )

    tracked = manager.apply_reconcile("ord-2", {"status": "filled"})

    assert tracked.lifecycle_state == "filled"
    assert tracked.last_reconcile_status == "filled"
    assert tracked.terminal is True
    assert manager.active_order_ids() == ()



def test_order_manager_tracks_cancel_requests_until_terminal_resolution() -> None:
    manager = OrderManager()
    manager.register_submitted(
        "ord-3",
        market_id="m-safe",
        token_id="tok-1",
        side="sell",
        client_order_id="cid-3",
        limit_price=0.61,
        notional=1.5,
        adapter_kind="target",
    )

    pending = manager.mark_cancel_requested("ord-3", reason="heartbeat_stale")
    resolved = manager.apply_reconcile("ord-3", {"status": "canceled"})

    assert pending.lifecycle_state == "cancel_requested"
    assert pending.cancel_requested is True
    assert pending.cancel_reason == "heartbeat_stale"
    assert resolved.lifecycle_state == "canceled"
    assert resolved.terminal is True
    assert resolved.cancel_requested is False
    assert manager.active_order_ids() == ()
