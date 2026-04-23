from types import SimpleNamespace

import pytest

from src.clients.polymarket_constraints import (
    adverse_price_to_tick,
    coerce_price_to_tick,
    normalize_market_constraints,
)


def test_normalize_market_constraints_uses_market_info_before_book_fallbacks() -> None:
    constraints = normalize_market_constraints(
        {
            "minimum_tick_size": "0.001",
            "minimum_order_size": "5",
            "seconds_delay": "3",
            "maker_base_fee": 0,
            "taker_base_fee": 300,
            "rewards": {"min_size": "20", "max_spread": "3.5"},
            "tags": ["sports", "nba", "sports"],
            "clearBookOnStart": True,
        },
        {"tick_size": "0.01", "min_order_size": "10"},
    )

    assert constraints["minimum_tick_size"] == pytest.approx(0.001)
    assert constraints["minimum_order_size"] == pytest.approx(5.0)
    assert constraints["seconds_delay"] == pytest.approx(3.0)
    assert constraints["maker_base_fee"] == pytest.approx(0.0)
    assert constraints["taker_base_fee"] == pytest.approx(300.0)
    assert constraints["rewards_min_size"] == pytest.approx(20.0)
    assert constraints["rewards_max_spread"] == pytest.approx(3.5)
    assert constraints["market_tags"] == ("sports", "nba")
    assert constraints["clear_book_on_start"] is True


def test_normalize_market_constraints_falls_back_to_order_book_objects() -> None:
    constraints = normalize_market_constraints(
        {},
        SimpleNamespace(tick_size="0.01", min_order_size="1"),
    )

    assert constraints["minimum_tick_size"] == pytest.approx(0.01)
    assert constraints["minimum_order_size"] == pytest.approx(1.0)


def test_tick_helpers_preserve_submitter_and_simulator_rounding_semantics() -> None:
    assert coerce_price_to_tick(0.031146, 0.001, "sell") == pytest.approx(0.032)
    assert coerce_price_to_tick(0.031146, 0.001, "buy") == pytest.approx(0.031)
    assert adverse_price_to_tick(0.031146, 0.001, "sell") == pytest.approx(0.031)
    assert adverse_price_to_tick(0.031146, 0.001, "buy") == pytest.approx(0.032)

    with pytest.raises(ValueError):
        coerce_price_to_tick(0.0004, 0.001, "buy", strict_bound=True)

