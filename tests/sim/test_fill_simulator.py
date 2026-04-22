from __future__ import annotations

import pytest

from src.signals.features import MarketFeature
from src.sim.fill_simulator import simulate_structural_pair_fill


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
    assert simulation.simulated_edge_bps == pytest.approx(889.24, abs=0.001)
    assert simulation.fill_confidence == pytest.approx(0.693, abs=0.001)
    assert len(simulation.leg_fills) == 2
    assert simulation.leg_fills[0].market_id == "m-rich"
    assert simulation.leg_fills[0].action == "sell"
    assert simulation.leg_fills[0].assumed_fill_price == pytest.approx(0.629383, abs=0.000001)
    assert simulation.leg_fills[1].market_id == "m-cheap"
    assert simulation.leg_fills[1].action == "buy"
    assert simulation.leg_fills[1].assumed_fill_price == pytest.approx(0.540459, abs=0.000001)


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

    assert simulation.simulated_edge_bps == pytest.approx(789.71, abs=0.001)
    assert simulation.fill_confidence == pytest.approx(0.692, abs=0.001)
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
