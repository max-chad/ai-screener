from types import SimpleNamespace

import pytest

from src.clients.polymarket_constraints import (
    adverse_price_to_tick,
    coerce_price_to_tick,
    estimate_taker_fee_quote,
    is_marketable_limit_order,
    normalize_market_constraints,
    summarize_probability_book_quote,
    validate_probability_book_level,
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


def test_normalize_market_constraints_accepts_official_clob_aliases_and_fee_data() -> None:
    constraints = normalize_market_constraints(
        {
            "mos": "7.5",
            "mts": "0.005",
            "mbf": "1",
            "tbf": "2",
            "fd": {"r": "0.04"},
            "oas": "12",
            "feeSchedule": {"maker": "0", "taker": "0.04"},
            "feesEnabled": True,
        }
    )

    assert constraints["minimum_tick_size"] == pytest.approx(0.005)
    assert constraints["minimum_order_size"] == pytest.approx(7.5)
    assert constraints["maker_base_fee"] == pytest.approx(1.0)
    assert constraints["taker_base_fee"] == pytest.approx(400.0)
    assert constraints["order_amount_step"] == pytest.approx(12.0)
    assert constraints["fee_schedule"] == {"maker": "0", "taker": "0.04"}
    assert constraints["fees_enabled"] is True


def test_estimate_taker_fee_quote_uses_official_polymarket_curve_from_fd_rate() -> None:
    quote = estimate_taker_fee_quote({"fd": {"r": "0.04"}}, price=0.5, notional=10.0, fallback_fee_bps=0.0)

    assert quote.fee_rate_bps == pytest.approx(400.0)
    assert quote.fee_bps == pytest.approx(200.0)
    assert quote.fee_notional == pytest.approx(0.2)
    assert quote.source == "market_info"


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


def test_is_marketable_limit_order_uses_top_of_book() -> None:
    book = {
        "bids": [{"price": "0.49", "size": "10"}],
        "asks": [{"price": "0.51", "size": "8"}],
    }

    assert is_marketable_limit_order(0.51, "buy", book) is True
    assert is_marketable_limit_order(0.50, "buy", book) is False
    assert is_marketable_limit_order(0.49, "sell", book) is True
    assert is_marketable_limit_order(0.50, "sell", book) is False


@pytest.mark.parametrize(
    "level",
    [
        pytest.param({"price": "0.42"}, id="missing-size-dict"),
        pytest.param([0.42], id="missing-size-sequence"),
        pytest.param({"price": "0.42", "size": "0"}, id="zero"),
        pytest.param({"price": "0.42", "size": "-1"}, id="negative"),
        pytest.param({"price": "0.42", "size": "nan"}, id="nan"),
        pytest.param({"price": "0.42", "size": "inf"}, id="inf"),
        pytest.param({"price": "0.42", "size": True}, id="bool-true"),
        pytest.param({"price": "0.42", "size": False}, id="bool-false"),
    ],
)
def test_validate_probability_book_level_rejects_invalid_sizes(level: object) -> None:
    result = validate_probability_book_level(level)

    assert result.level is None
    assert result.block_reason == "invalid_book_size"


def test_validate_probability_book_level_distinguishes_invalid_price_from_size() -> None:
    result = validate_probability_book_level({"price": "1.20", "size": "5"})

    assert result.level is None
    assert result.block_reason == "invalid_book_price"


def test_validate_probability_book_level_accepts_probability_price_and_positive_size_aliases() -> None:
    result = validate_probability_book_level({"px": "1.0", "sz": "7.5"})

    assert result.block_reason is None
    assert result.level is not None
    assert result.level.price == pytest.approx(1.0)
    assert result.level.size == pytest.approx(7.5)


def test_summarize_probability_book_quote_returns_executable_best_prices_and_spread() -> None:
    summary = summarize_probability_book_quote(
        {
            "bids": [{"price": "0.41", "size": "5"}, {"price": "0.43", "size": "2"}],
            "asks": [{"price": "0.47", "size": "4"}, {"price": "0.45", "size": "3"}],
        }
    )

    assert summary.block_reason is None
    assert summary.executable_quote is True
    assert summary.best_bid == pytest.approx(0.43)
    assert summary.best_ask == pytest.approx(0.45)
    assert summary.midpoint == pytest.approx(0.44)
    assert summary.spread == pytest.approx(0.02)
    assert summary.spread_bps == pytest.approx(454.5454545)
    assert summary.bid_count == 2
    assert summary.ask_count == 2


@pytest.mark.parametrize(
    ("book", "expected_reason"),
    [
        (
            {
                "bids": [{"price": "1.20", "size": "0"}],
                "asks": [{"price": "0.45", "size": "3"}],
            },
            "invalid_book_price",
        ),
        (
            {
                "bids": [{"price": "0.48", "size": "0"}],
                "asks": [{"price": "0.45", "size": "3"}],
            },
            "invalid_book_size",
        ),
        (
            {
                "bids": [],
                "asks": [{"price": "0.45", "size": "3"}],
            },
            "one_sided_or_empty_book",
        ),
        (
            {
                "bids": [{"price": "0.48", "size": "5"}],
                "asks": [{"price": "0.45", "size": "3"}],
            },
            "crossed_book",
        ),
    ],
)
def test_summarize_probability_book_quote_blocks_in_fail_closed_order(
    book: dict[str, object],
    expected_reason: str,
) -> None:
    summary = summarize_probability_book_quote(book)

    assert summary.block_reason == expected_reason
    assert summary.executable_quote is False
    assert summary.best_bid is None
    assert summary.best_ask is None
    assert summary.midpoint is None
    assert summary.spread is None
    assert summary.spread_bps is None
