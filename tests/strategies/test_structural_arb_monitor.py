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
    assert "depth_utilization_too_high" in assessment.viability_reasons
    assert assessment.notional_hint == pytest.approx(0.0, abs=0.001)
