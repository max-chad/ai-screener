from __future__ import annotations

import pytest

from src.live.ws_market_data import PolymarketMarketDataChannel


def test_market_data_channel_updates_top_of_book_from_snapshot_and_book_messages() -> None:
    channel = PolymarketMarketDataChannel()

    first = channel.consume(
        {
            "event_type": "snapshot",
            "sequence": 10,
            "market_id": "m-safe",
            "bids": [
                {"price": "0.41", "size": "20"},
                {"price": "0.40", "size": "10"},
            ],
            "asks": [
                {"price": "0.59", "size": "15"},
                {"price": "0.60", "size": "10"},
            ],
        },
        received_at=100.0,
    )
    second = channel.consume(
        {
            "event_type": "book",
            "sequence": 12,
            "market_id": "m-safe",
            "book": {
                "bids": [{"price": "0.42", "size": "5"}],
                "asks": [{"price": "0.55", "size": "7"}],
            },
        },
        received_at=101.0,
    )

    assert first.event_type == "snapshot"
    assert first.best_bid is not None
    assert first.best_bid.price == pytest.approx(0.41)
    assert second.event_type == "book"

    snapshot = channel.snapshot()
    assert snapshot.message_count == 2
    assert snapshot.last_sequence == 12
    assert snapshot.sequence_gap_count == 1
    assert snapshot.best_bid is not None
    assert snapshot.best_bid.price == pytest.approx(0.42)
    assert snapshot.best_ask is not None
    assert snapshot.best_ask.price == pytest.approx(0.55)
    assert snapshot.mid_price == pytest.approx(0.485)
    assert snapshot.spread == pytest.approx(0.13)
    assert snapshot.last_activity_at == pytest.approx(101.0)


def test_market_data_channel_records_last_trade_without_clobbering_book_state() -> None:
    channel = PolymarketMarketDataChannel()
    channel.consume(
        {
            "event_type": "snapshot",
            "sequence": 1,
            "market_id": "m-safe",
            "bids": [{"price": "0.40", "size": "9"}],
            "asks": [{"price": "0.60", "size": "11"}],
        },
        received_at=50.0,
    )

    trade = channel.consume(
        {
            "event_type": "trade",
            "sequence": 2,
            "market_id": "m-safe",
            "trade": {
                "price": "0.48",
                "size": "12",
                "side": "buy",
            },
        },
        received_at=51.0,
    )

    assert trade.event_type == "trade"
    assert trade.trade_price == pytest.approx(0.48)
    assert trade.trade_size == pytest.approx(12.0)
    assert trade.trade_side == "buy"

    snapshot = channel.snapshot()
    assert snapshot.last_trade_price == pytest.approx(0.48)
    assert snapshot.last_trade_size == pytest.approx(12.0)
    assert snapshot.last_trade_side == "buy"
    assert snapshot.best_bid is not None
    assert snapshot.best_bid.price == pytest.approx(0.40)
    assert snapshot.best_ask is not None
    assert snapshot.best_ask.price == pytest.approx(0.60)


def test_market_data_channel_rejects_non_monotonic_sequences() -> None:
    channel = PolymarketMarketDataChannel()
    channel.consume(
        {
            "event_type": "snapshot",
            "sequence": 7,
            "market_id": "m-safe",
            "bids": [{"price": "0.41", "size": "9"}],
            "asks": [{"price": "0.59", "size": "10"}],
        },
        received_at=10.0,
    )

    with pytest.raises(ValueError, match="sequence"):
        channel.consume(
            {
                "event_type": "trade",
                "sequence": 7,
                "market_id": "m-safe",
                "trade": {"price": "0.49", "size": "1", "side": "sell"},
            },
            received_at=11.0,
        )
