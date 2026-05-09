from __future__ import annotations

import pytest

from src.signals.features import MarketFeature
from src.sim.fill_simulator import simulate_orderbook_fill, simulate_structural_pair_fill


def test_simulate_orderbook_fill_walks_asks_for_full_buy() -> None:
    result = simulate_orderbook_fill(
        action="buy",
        requested_notional=20.0,
        reference_price=0.50,
        bid_book_levels=((0.49, 100.0),),
        ask_book_levels=((0.51, 20.0), (0.52, 30.0)),
        quote_timestamp=100.0,
        as_of_timestamp=130.0,
        max_quote_age_seconds=60.0,
        fee_bps=12.5,
    )

    assert result.action == "buy"
    assert result.side == "buy"
    assert result.status == "full"
    assert result.reasons == ()
    assert result.requested_notional == pytest.approx(20.0)
    assert result.executable_notional == pytest.approx(20.0)
    assert result.unfilled_notional == pytest.approx(0.0)
    assert result.fill_ratio == pytest.approx(1.0)
    assert result.average_fill_price == pytest.approx(0.514851, abs=0.000001)
    assert result.levels_consumed == 2
    assert result.capacity_notional == pytest.approx(25.8)
    assert result.fee_bps == pytest.approx(12.5)
    assert result.fee_notional == pytest.approx(0.025)
    assert result.spread_slippage_bps == pytest.approx(297.02, abs=0.001)
    assert result.quote_age_seconds == pytest.approx(30.0)


def test_simulate_orderbook_fill_walks_bids_for_partial_sell() -> None:
    result = simulate_orderbook_fill(
        action="sell",
        requested_notional=12.0,
        reference_price=0.50,
        bid_book_levels=((0.49, 10.0), (0.48, 10.0)),
        ask_book_levels=((0.51, 100.0),),
        quote_timestamp=100.0,
        as_of_timestamp=101.0,
    )

    assert result.status == "partial"
    assert result.reasons == ("partial_fill",)
    assert result.executable_notional == pytest.approx(9.7)
    assert result.unfilled_notional == pytest.approx(2.3)
    assert result.fill_ratio == pytest.approx(0.808333, abs=0.000001)
    assert result.average_fill_price == pytest.approx(0.485)
    assert result.levels_consumed == 2
    assert result.capacity_notional == pytest.approx(9.7)
    assert result.spread_slippage_bps == pytest.approx(300.0)


def test_simulate_orderbook_fill_blocks_invalid_probability_level() -> None:
    result = simulate_orderbook_fill(
        action="buy",
        requested_notional=5.0,
        reference_price=0.50,
        ask_book_levels=((1.01, 10.0),),
        quote_timestamp=100.0,
        as_of_timestamp=101.0,
    )

    assert result.status == "blocked"
    assert result.reasons == ("invalid_book_level",)
    assert result.executable_notional == pytest.approx(0.0)
    assert result.unfilled_notional == pytest.approx(5.0)
    assert result.average_fill_price is None


def test_simulate_orderbook_fill_blocks_missing_and_stale_quote_age() -> None:
    missing = simulate_orderbook_fill(
        action="buy",
        requested_notional=5.0,
        reference_price=0.50,
        ask_book_levels=((0.51, 20.0),),
        as_of_timestamp=101.0,
    )
    stale = simulate_orderbook_fill(
        action="buy",
        requested_notional=5.0,
        reference_price=0.50,
        ask_book_levels=((0.51, 20.0),),
        quote_timestamp=100.0,
        as_of_timestamp=500.0,
        max_quote_age_seconds=60.0,
    )

    assert missing.status == "blocked"
    assert missing.reasons == ("quote_age_missing",)
    assert missing.quote_age_seconds is None
    assert stale.status == "blocked"
    assert stale.reasons == ("quote_stale",)
    assert stale.quote_age_seconds == pytest.approx(400.0)


def test_simulate_orderbook_fill_blocks_future_quote_age() -> None:
    result = simulate_orderbook_fill(
        action="buy",
        requested_notional=5.0,
        reference_price=0.50,
        ask_book_levels=((0.51, 20.0),),
        quote_timestamp=200.0,
        as_of_timestamp=100.0,
    )

    assert result.status == "blocked"
    assert result.reasons == ("quote_from_future",)
    assert result.quote_age_seconds == pytest.approx(-100.0)
    assert result.executable_notional == pytest.approx(0.0)


def test_simulate_orderbook_fill_applies_min_order_tick_and_fee_terms() -> None:
    filled = simulate_orderbook_fill(
        action="buy",
        requested_notional=6.0,
        reference_price=0.50,
        ask_book_levels=((0.503, 100.0),),
        quote_timestamp=100.0,
        as_of_timestamp=101.0,
        tick_size=0.01,
        minimum_order_size=5.0,
        taker_base_fee=100.0,
    )
    blocked = simulate_orderbook_fill(
        action="buy",
        requested_notional=2.0,
        reference_price=0.50,
        ask_book_levels=((0.503, 100.0),),
        quote_timestamp=100.0,
        as_of_timestamp=101.0,
        tick_size=0.01,
        minimum_order_size=5.0,
        taker_base_fee=100.0,
    )

    assert filled.status == "full"
    assert filled.average_fill_price == pytest.approx(0.51)
    assert filled.tick_size == pytest.approx(0.01)
    assert filled.minimum_order_size == pytest.approx(5.0)
    assert filled.filled_size == pytest.approx(11.764706, abs=0.000001)
    assert filled.fee_bps == pytest.approx(49.0)
    assert filled.fee_notional == pytest.approx(0.0294)
    assert filled.spread_slippage_bps == pytest.approx(200.0)
    assert blocked.status == "blocked"
    assert blocked.reasons == ("below_min_order_size",)
    assert blocked.executable_notional == pytest.approx(0.0)


def test_simulate_structural_pair_fill_estimates_sell_buy_pair() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=12.0,
                liquidity_score=0.71,
                volume=7000.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                reference_price=0.54,
                spread_bps=9.0,
                liquidity_score=0.69,
                volume=7200.0,
            ),
        },
    )

    assert simulation.pair_id == "structural_pair:sell_rich_buy_cheap:m-cheap:m-rich"
    assert simulation.target_notional > 0.0
    assert simulation.depth_capacity_notional > 0.0
    assert simulation.depth_utilization > 0.0
    assert simulation.effective_spread_bps == pytest.approx(10.5, abs=0.001)
    assert simulation.slippage_reserve_bps > 0.0
    assert simulation.simulated_edge_bps > 0.0
    assert simulation.fill_confidence > 0.0
    assert len(simulation.leg_fills) == 2
    assert simulation.leg_fills[0].market_id == "m-rich"
    assert simulation.leg_fills[0].action == "sell"
    assert simulation.leg_fills[0].available_depth_notional > 0.0
    assert simulation.leg_fills[0].target_notional == simulation.target_notional
    assert simulation.leg_fills[0].depth_utilization > 0.0
    assert simulation.leg_fills[1].market_id == "m-cheap"
    assert simulation.leg_fills[1].action == "buy"
    assert simulation.leg_fills[1].available_depth_notional > 0.0
    assert simulation.leg_fills[1].target_notional == simulation.target_notional
    assert simulation.leg_fills[1].depth_utilization > 0.0


def test_simulate_structural_pair_fill_estimates_complementary_bundle() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_complementary_bundle:m-cut:m-hold",
        trade_template="sell_complementary_bundle",
        leg_plan=(
            {"market_id": "m-cut", "action": "sell", "role": "bundle_leg"},
            {"market_id": "m-hold", "action": "sell", "role": "bundle_leg"},
        ),
        features_by_market={
            "m-cut": MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                reference_price=0.62,
                spread_bps=11.0,
                liquidity_score=0.59,
                volume=9000.0,
            ),
            "m-hold": MarketFeature(
                market_id="m-hold",
                token_id="tok-hold",
                reference_price=0.46,
                spread_bps=10.0,
                liquidity_score=0.58,
                volume=9100.0,
            ),
        },
    )

    assert simulation.target_notional > 0.0
    assert simulation.depth_capacity_notional > 0.0
    assert simulation.depth_utilization > 0.0
    assert simulation.simulated_edge_bps > 0.0
    assert simulation.fill_confidence > 0.0
    assert [leg.action for leg in simulation.leg_fills] == ["sell", "sell"]


def test_simulate_structural_pair_fill_fails_closed_when_leg_market_missing() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-missing", "action": "buy", "role": "hedge"},
        ),
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=12.0,
                liquidity_score=0.71,
                volume=7000.0,
            )
        },
    )

    assert simulation.simulated_edge_bps == 0.0
    assert simulation.fill_confidence == 0.0
    assert simulation.leg_fills == ()


def test_simulate_structural_pair_fill_uses_explicit_depth_to_raise_depth_penalty() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=25.0,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=12.0,
                liquidity_score=0.71,
                volume=7000.0,
                bid_depth_notional=20.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                reference_price=0.54,
                spread_bps=9.0,
                liquidity_score=0.69,
                volume=7200.0,
                ask_depth_notional=18.0,
            ),
        },
    )

    assert simulation.depth_capacity_notional == pytest.approx(18.0, abs=0.001)
    assert simulation.depth_utilization > 1.0
    assert simulation.slippage_reserve_bps > simulation.effective_spread_bps
    assert simulation.leg_fills[0].depth_penalty_bps > 0.0
    assert simulation.leg_fills[1].depth_penalty_bps > 0.0
    assert simulation.leg_fills[0].available_depth_notional == pytest.approx(20.0, abs=0.001)
    assert simulation.leg_fills[1].available_depth_notional == pytest.approx(18.0, abs=0.001)


def test_simulate_structural_pair_fill_uses_book_vwap_when_levels_are_available() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=20.0,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=12.0,
                liquidity_score=0.85,
                volume=8000.0,
                bid_book_levels=((0.62, 20.0), (0.61, 30.0)),
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                reference_price=0.54,
                spread_bps=9.0,
                liquidity_score=0.82,
                volume=8200.0,
                ask_book_levels=((0.55, 20.0), (0.56, 20.0)),
            ),
        },
    )

    assert simulation.depth_capacity_notional == pytest.approx(22.2, abs=0.001)
    assert simulation.depth_utilization == pytest.approx(0.900901, abs=0.000001)
    assert simulation.executable_notional == pytest.approx(20.0, abs=0.001)
    assert simulation.unfilled_notional == pytest.approx(0.0, abs=0.001)
    assert simulation.fill_ratio == pytest.approx(1.0, abs=0.001)
    assert simulation.partial_fill_status == "full"
    assert simulation.capacity_bottleneck_market_ids == ()
    assert simulation.recommended_notional == pytest.approx(18.87, abs=0.001)
    assert simulation.effective_spread_bps == pytest.approx(343.915, abs=0.001)
    assert simulation.slippage_reserve_bps == pytest.approx(143.421, abs=0.001)
    assert simulation.leg_fills[0].assumed_fill_price == pytest.approx(0.616162, abs=0.000001)
    assert simulation.leg_fills[0].effective_spread_bps == pytest.approx(158.73, abs=0.01)
    assert simulation.leg_fills[0].depth_penalty_bps == pytest.approx(60.921, abs=0.001)
    assert simulation.leg_fills[0].levels_consumed == 2
    assert simulation.leg_fills[0].filled_notional == pytest.approx(20.0, abs=0.001)
    assert simulation.leg_fills[0].unfilled_notional == pytest.approx(0.0, abs=0.001)
    assert simulation.leg_fills[1].assumed_fill_price == pytest.approx(0.554455, abs=0.000001)
    assert simulation.leg_fills[1].effective_spread_bps == pytest.approx(185.185, abs=0.001)
    assert simulation.leg_fills[1].depth_penalty_bps == pytest.approx(82.5, abs=0.001)
    assert simulation.leg_fills[1].levels_consumed == 2
    assert simulation.leg_fills[1].filled_notional == pytest.approx(20.0, abs=0.001)
    assert simulation.leg_fills[1].unfilled_notional == pytest.approx(0.0, abs=0.001)


def test_simulate_structural_pair_fill_models_tick_rounding_as_adverse_execution() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=20.0,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                reference_price=0.637,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
                bid_depth_notional=100.0,
                minimum_tick_size=0.01,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                reference_price=0.542,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
                ask_depth_notional=100.0,
                minimum_tick_size=0.01,
            ),
        },
    )

    assert simulation.leg_fills[0].assumed_fill_price == pytest.approx(0.63)
    assert simulation.leg_fills[1].assumed_fill_price == pytest.approx(0.55)
    assert simulation.leg_fills[0].tick_size == pytest.approx(0.01)
    assert simulation.leg_fills[1].tick_size == pytest.approx(0.01)
    assert simulation.simulated_edge_bps == pytest.approx(800.0, abs=0.001)
    assert simulation.simulated_edge_bps < (0.637 - 0.542) * 10_000


def test_simulate_structural_pair_fill_blocks_tiny_orders_below_minimum_size() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=0.5,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                reference_price=0.6,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
                bid_depth_notional=100.0,
                minimum_order_size=5.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                reference_price=0.5,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
                ask_depth_notional=100.0,
                minimum_order_size=5.0,
            ),
        },
    )

    assert simulation.partial_fill_status == "blocked"
    assert simulation.executable_notional == pytest.approx(0.0)
    assert simulation.leg_fills[0].minimum_order_size == pytest.approx(5.0)
    assert simulation.leg_fills[0].size_rounded < 5.0
    assert simulation.leg_fills[1].size_rounded < 5.0


def test_simulate_structural_pair_fill_uses_taker_fee_and_delay_terms() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=20.0,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                reference_price=0.6,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
                bid_depth_notional=100.0,
                taker_base_fee=300.0,
                seconds_delay=4.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                reference_price=0.5,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
                ask_depth_notional=100.0,
                taker_base_fee=300.0,
                seconds_delay=4.0,
            ),
        },
    )

    assert simulation.fee_burden_bps == pytest.approx(270.0, abs=0.001)
    assert simulation.delay_penalty_bps == pytest.approx(4.0, abs=0.001)
    assert simulation.slippage_reserve_bps >= simulation.delay_penalty_bps
    assert simulation.leg_fills[0].fee_rate_bps == pytest.approx(300.0)
    assert simulation.leg_fills[0].fee_bps == pytest.approx(120.0, abs=0.001)
    assert simulation.leg_fills[1].fee_bps == pytest.approx(150.0, abs=0.001)
    assert simulation.leg_fills[0].fee_source == "market_info"
    assert simulation.leg_fills[0].delay_seconds == pytest.approx(4.0)
    assert simulation.leg_fills[0].delay_penalty_bps == pytest.approx(2.0)


def test_simulate_structural_pair_fill_marks_missing_economic_inputs_as_stress_blockers() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=20.0,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                reference_price=0.6,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                reference_price=0.5,
                spread_bps=0.0,
                liquidity_score=1.0,
                volume=50000.0,
            ),
        },
    )

    assert "missing_fee_source" in simulation.stress_driver_reasons
    assert "missing_adverse_selection_delay_source" in simulation.stress_driver_reasons
    assert "missing_capacity_source" in simulation.stress_driver_reasons


def test_simulate_structural_pair_fill_reports_clipped_basket_when_one_leg_is_shallow() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        target_notional=20.0,
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=12.0,
                liquidity_score=0.85,
                volume=8000.0,
                bid_book_levels=((0.62, 20.0), (0.61, 30.0)),
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                reference_price=0.54,
                spread_bps=9.0,
                liquidity_score=0.82,
                volume=8200.0,
                ask_book_levels=((0.55, 10.0), (0.56, 15.0)),
            ),
        },
    )

    assert simulation.executable_notional == pytest.approx(13.9, abs=0.001)
    assert simulation.unfilled_notional == pytest.approx(6.1, abs=0.001)
    assert simulation.fill_ratio == pytest.approx(0.695, abs=0.001)
    assert simulation.partial_fill_status == "clipped"
    assert simulation.capacity_bottleneck_market_ids == ("m-cheap",)
    assert simulation.recommended_notional == pytest.approx(13.9, abs=0.001)
    assert simulation.leg_fills[1].filled_notional == pytest.approx(13.9, abs=0.001)
    assert simulation.leg_fills[1].unfilled_notional == pytest.approx(6.1, abs=0.001)
    assert simulation.unwind_penalty_bps > 0.0
    assert simulation.leg_fills[0].residual_unwind_notional == pytest.approx(6.1, abs=0.001)
    assert simulation.leg_fills[0].unwind_penalty_bps > 0.0
    assert "residual_unwind_penalty" in simulation.stress_driver_reasons


def test_simulate_structural_pair_fill_buffers_asymmetric_complementary_bundle() -> None:
    simulation = simulate_structural_pair_fill(
        pair_id="structural_pair:sell_complementary_bundle:m-cut:m-hike:m-hold",
        trade_template="sell_complementary_bundle",
        leg_plan=(
            {"market_id": "m-cut", "action": "sell", "role": "bundle_leg"},
            {"market_id": "m-hold", "action": "sell", "role": "bundle_leg"},
            {"market_id": "m-hike", "action": "sell", "role": "bundle_leg"},
        ),
        target_notional=20.0,
        features_by_market={
            "m-cut": MarketFeature(
                market_id="m-cut",
                token_id="tok-cut",
                reference_price=0.62,
                spread_bps=8.0,
                liquidity_score=0.9,
                volume=8000.0,
                bid_depth_notional=22.0,
            ),
            "m-hold": MarketFeature(
                market_id="m-hold",
                token_id="tok-hold",
                reference_price=0.27,
                spread_bps=8.0,
                liquidity_score=0.9,
                volume=8000.0,
                bid_depth_notional=80.0,
            ),
            "m-hike": MarketFeature(
                market_id="m-hike",
                token_id="tok-hike",
                reference_price=0.21,
                spread_bps=8.0,
                liquidity_score=0.9,
                volume=8000.0,
                bid_depth_notional=90.0,
            ),
        },
    )

    assert simulation.partial_fill_status == "full"
    assert simulation.capacity_bottleneck_market_ids == ()
    assert simulation.depth_asymmetry_ratio == pytest.approx(4.090909, abs=0.000001)
    assert simulation.recommended_notional == pytest.approx(15.895, abs=0.001)
    assert simulation.resize_driver == "asymmetric_bundle_buffer"
    assert simulation.resize_driver_market_ids == ("m-cut",)
    assert simulation.stress_leg_market_ids == ("m-cut",)
    assert "resize_asymmetric_bundle_buffer" in simulation.stress_driver_reasons
    assert "depth_asymmetry" in simulation.stress_driver_reasons
