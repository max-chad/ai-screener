import pytest

from src.signals.features import MarketFeature
from src.strategies.structural_arb_monitor import assess_structural_pair


def test_assess_structural_pair_computes_execution_aware_metrics() -> None:
    assessment = assess_structural_pair(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        displayed_edge_bps=900.0,
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=10.0,
                liquidity_score=1.0,
                volume=50000.0,
                bid_depth_notional=250.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                reference_price=0.54,
                spread_bps=8.0,
                liquidity_score=1.0,
                volume=50000.0,
                ask_depth_notional=300.0,
            ),
        },
    )

    assert assessment.target_notional == pytest.approx(50.0, abs=0.001)
    assert assessment.depth_capacity_notional == pytest.approx(250.0, abs=0.001)
    assert assessment.depth_utilization == pytest.approx(0.2, abs=0.001)
    assert assessment.effective_spread_bps == pytest.approx(9.0, abs=0.001)
    assert assessment.slippage_reserve_bps == pytest.approx(0.0, abs=0.001)
    assert assessment.fee_floor_bps == pytest.approx(12.0, abs=0.001)
    assert assessment.executable_edge_bps == pytest.approx(879.0, abs=0.001)
    assert assessment.viability_status == "viable"
    assert assessment.viability_reasons == ()
    assert assessment.notional_hint == pytest.approx(2.0, abs=0.001)
    assert assessment.recommended_notional == pytest.approx(50.0, abs=0.001)
    assert assessment.recommended_edge_bps == pytest.approx(879.0, abs=0.001)
    assert assessment.fill_confidence == pytest.approx(1.0, abs=0.001)
    assert len(assessment.leg_fill_assumptions) == 2


def test_assess_structural_pair_blocks_when_depth_and_confidence_are_too_low() -> None:
    assessment = assess_structural_pair(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        displayed_edge_bps=120.0,
        leg_plan=(
            {"market_id": "m-rich", "action": "sell", "role": "primary"},
            {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
        ),
        features_by_market={
            "m-rich": MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                reference_price=0.63,
                spread_bps=16.0,
                liquidity_score=0.31,
                volume=2100.0,
                bid_depth_notional=7.0,
            ),
            "m-cheap": MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                reference_price=0.54,
                spread_bps=14.0,
                liquidity_score=0.28,
                volume=1800.0,
                ask_depth_notional=6.0,
            ),
        },
    )

    assert assessment.depth_capacity_notional == pytest.approx(6.0, abs=0.001)
    assert assessment.depth_utilization > 1.0
    assert assessment.executable_edge_bps == pytest.approx(0.0, abs=0.001)
    assert assessment.viability_status == "blocked"
    assert "executable_edge_non_positive" in assessment.viability_reasons
    assert "fill_confidence_too_low" in assessment.viability_reasons
    assert "pair_partial_fill_clipped" in assessment.viability_reasons
    assert assessment.notional_hint == pytest.approx(0.0, abs=0.001)


def test_assess_structural_pair_uses_book_vwap_and_capacity_reasons() -> None:
    assessment = assess_structural_pair(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        displayed_edge_bps=900.0,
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

    assert assessment.depth_capacity_notional == pytest.approx(22.2, abs=0.001)
    assert assessment.depth_utilization == pytest.approx(0.900901, abs=0.000001)
    assert assessment.executable_notional == pytest.approx(20.0, abs=0.001)
    assert assessment.unfilled_notional == pytest.approx(0.0, abs=0.001)
    assert assessment.fill_ratio == pytest.approx(1.0, abs=0.001)
    assert assessment.partial_fill_status == "full"
    assert assessment.capacity_bottleneck_market_ids == ()
    assert assessment.recommended_notional == pytest.approx(18.87, abs=0.001)
    assert assessment.recommended_edge_bps > assessment.executable_edge_bps
    assert assessment.effective_spread_bps == pytest.approx(343.915, abs=0.001)
    assert assessment.slippage_reserve_bps == pytest.approx(143.421, abs=0.001)
    assert assessment.executable_edge_bps == pytest.approx(400.664, abs=0.01)
    assert assessment.viability_status == "thin"
    assert "depth_capacity_thin" in assessment.viability_reasons
    assert assessment.leg_fill_assumptions[0]["levels_consumed"] == 2
    assert assessment.leg_fill_assumptions[1]["levels_consumed"] == 2


def test_assess_structural_pair_marks_clipped_partial_fill_as_thin() -> None:
    assessment = assess_structural_pair(
        pair_id="structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
        trade_template="sell_rich_buy_cheap",
        displayed_edge_bps=900.0,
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

    assert assessment.executable_notional == pytest.approx(13.9, abs=0.001)
    assert assessment.unfilled_notional == pytest.approx(6.1, abs=0.001)
    assert assessment.fill_ratio == pytest.approx(0.695, abs=0.001)
    assert assessment.partial_fill_status == "clipped"
    assert assessment.capacity_bottleneck_market_ids == ("m-cheap",)
    assert assessment.recommended_notional == pytest.approx(13.9, abs=0.001)
    assert assessment.recommended_edge_bps == pytest.approx(415.593, abs=0.01)
    assert assessment.viability_status == "thin"
    assert "pair_partial_fill_clipped" in assessment.viability_reasons
