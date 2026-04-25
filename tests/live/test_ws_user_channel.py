from __future__ import annotations

import pytest

from src.live.order_manager import OrderManager
from src.live.ws_user_channel import PolymarketUserChannel


def test_user_channel_tracks_sequence_gaps_and_activity() -> None:
    channel = PolymarketUserChannel()

    first = channel.consume(
        {
            "event_type": "order",
            "sequence": 10,
            "order_id": "ord-1",
            "status": "open",
            "market_id": "m-safe",
            "asset_id": "tok-1",
            "side": "buy",
        },
        received_at=100.0,
    )
    second = channel.consume(
        {
            "event_type": "trade",
            "sequence": 12,
            "order": {
                "order_id": "ord-1",
                "status": "partially_filled",
                "market_id": "m-safe",
                "asset_id": "tok-1",
                "side": "buy",
            },
            "size_matched": "1.5",
            "size_remaining": "0.5",
        },
        received_at=101.5,
    )

    assert first.sequence == 10
    assert first.event_type == "order"
    assert second.sequence == 12
    assert second.event_type == "trade"
    assert second.size_matched == pytest.approx(1.5)
    assert second.size_remaining == pytest.approx(0.5)

    snapshot = channel.snapshot()
    assert snapshot.message_count == 2
    assert snapshot.last_sequence == 12
    assert snapshot.sequence_gap_count == 1
    assert snapshot.last_activity_at == pytest.approx(101.5)


def test_user_channel_rejects_non_monotonic_sequences() -> None:
    channel = PolymarketUserChannel()
    channel.consume(
        {
            "event_type": "order",
            "sequence": 7,
            "order_id": "ord-1",
            "status": "open",
        },
        received_at=10.0,
    )

    with pytest.raises(ValueError, match="sequence"):
        channel.consume(
            {
                "event_type": "order",
                "sequence": 7,
                "order_id": "ord-1",
                "status": "filled",
            },
            received_at=11.0,
        )


def test_user_channel_applies_reconcile_updates_to_registered_orders() -> None:
    manager = OrderManager()
    manager.register_submitted(
        "ord-2",
        market_id="m-safe",
        token_id="tok-2",
        side="sell",
        client_order_id="cid-2",
        limit_price=0.61,
        notional=3.0,
        adapter_kind="target",
    )
    channel = PolymarketUserChannel(order_manager=manager)

    update = channel.consume(
        {
            "event_type": "order",
            "sequence": 1,
            "order_id": "ord-2",
            "status": "filled",
            "market_id": "m-safe",
            "asset_id": "tok-2",
            "side": "sell",
        },
        received_at=50.0,
    )

    tracked = manager.get("ord-2")
    assert update.status == "filled"
    assert tracked is not None
    assert tracked.lifecycle_state == "filled"
    assert tracked.terminal is True
