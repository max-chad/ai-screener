from types import SimpleNamespace

import pytest

from src.clients.polymarket_constraints import (
    adverse_price_to_tick,
    coerce_price_to_tick,
    estimate_taker_fee_quote,
    is_marketable_limit_order,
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


def test_normalize_market_constraints_parses_v2_aliases_and_decimal_fee_rates() -> None:
    constraints = normalize_market_constraints(
        {
            "mts": "0.001",
            "mos": "5",
            "fd": {"takerFeeRate": "0.04", "makerFeeRate": "0"},
        }
    )

    assert constraints["minimum_tick_size"] == pytest.approx(0.001)
    assert constraints["minimum_order_size"] == pytest.approx(5.0)
    assert constraints["taker_base_fee"] == pytest.approx(400.0)
    assert constraints["maker_base_fee"] == pytest.approx(0.0)

    fee_quote = estimate_taker_fee_quote(
        {"feeSchedule": {"takerFeeRate": "0.04"}},
        price=0.5,
        notional=100.0,
    )

    assert fee_quote.fee_rate_bps == pytest.approx(400.0)
    assert fee_quote.fee_bps == pytest.approx(200.0)
    assert fee_quote.fee_notional == pytest.approx(2.0)
    assert fee_quote.source == "market_info"


def test_normalize_market_constraints_parses_fd_r_as_taker_fee_only() -> None:
    constraints = normalize_market_constraints({"fd": {"r": "0.04", "e": "fee-enabled", "to": "collateral"}})

    assert constraints["taker_base_fee"] == pytest.approx(400.0)
    assert constraints["maker_base_fee"] is None

    fee_quote = estimate_taker_fee_quote(
        {"fd": {"r": "0.04", "e": "fee-enabled", "to": "collateral"}},
        price=0.5,
        notional=100.0,
    )

    assert fee_quote.fee_rate_bps == pytest.approx(400.0)
    assert fee_quote.fee_bps == pytest.approx(200.0)
    assert fee_quote.fee_notional == pytest.approx(2.0)


def test_tick_helpers_preserve_submitter_and_simulator_rounding_semantics() -> None:
    assert coerce_price_to_tick(0.031146, 0.001, "sell") == pytest.approx(0.032)
    assert coerce_price_to_tick(0.031146, 0.001, "buy") == pytest.approx(0.031)
    assert adverse_price_to_tick(0.031146, 0.001, "sell") == pytest.approx(0.031)
    assert adverse_price_to_tick(0.031146, 0.001, "buy") == pytest.approx(0.032)

    with pytest.raises(ValueError):
        coerce_price_to_tick(0.0004, 0.001, "buy", strict_bound=True)


def test_estimate_taker_fee_quote_uses_market_curve_before_fallback_floor() -> None:
    dynamic = estimate_taker_fee_quote(
        {"taker_base_fee": 400},
        price=0.5,
        notional=10.0,
        fallback_fee_bps=4.0,
    )
    fallback = estimate_taker_fee_quote(
        {},
        price=0.5,
        notional=10.0,
        fallback_fee_bps=4.0,
    )

    assert dynamic.fee_rate_bps == pytest.approx(400.0)
    assert dynamic.fee_bps == pytest.approx(200.0)
    assert dynamic.fee_notional == pytest.approx(0.2)
    assert dynamic.source == "market_info"
    assert fallback.fee_bps == pytest.approx(4.0)
    assert fallback.fee_notional == pytest.approx(0.004)
    assert fallback.source == "fallback_floor"


def test_estimate_taker_fee_quote_preserves_existing_bps_fee_inputs() -> None:
    quote = estimate_taker_fee_quote(
        {"taker_base_fee": 400},
        price=0.5,
        notional=100.0,
    )

    assert quote.fee_rate_bps == pytest.approx(400.0)
    assert quote.fee_bps == pytest.approx(200.0)
    assert quote.fee_notional == pytest.approx(2.0)


def test_is_marketable_limit_order_uses_top_of_book() -> None:
    book = {
        "bids": [{"price": "0.49", "size": "10"}],
        "asks": [{"price": "0.51", "size": "8"}],
    }

    assert is_marketable_limit_order(0.51, "buy", book) is True
    assert is_marketable_limit_order(0.50, "buy", book) is False
    assert is_marketable_limit_order(0.49, "sell", book) is True
    assert is_marketable_limit_order(0.50, "sell", book) is False
