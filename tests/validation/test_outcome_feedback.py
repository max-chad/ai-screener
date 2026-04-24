from __future__ import annotations

import pytest

from src.validation.outcome_feedback import OutcomeResolution, apply_outcome_feedback, join_outcome_feedback
from src.validation.shadow_pnl import ShadowTradeObservation


def _observation(
    *,
    market_id: str = "market-1",
    token_id: str = "token-1",
    side: str = "buy",
    entry_price: float = 0.40,
    executable_notional: float = 10.0,
    fee_notional: float = 0.10,
) -> ShadowTradeObservation:
    return ShadowTradeObservation(
        cycle_id=1,
        candidate_key="candidate-1",
        market_id=market_id,
        token_id=token_id,
        family="fam",
        trade_side=side,
        observation_status="observed",
        entry_price=entry_price,
        simulated_fill_price=entry_price,
        requested_notional=executable_notional,
        executable_notional=executable_notional,
        fee_notional=fee_notional,
        spread_slippage_bps=0.0,
        executable_edge_bps=0.0,
        net_entry_edge_bps=0.0,
        blocked_reasons=(),
    )


def test_outcome_feedback_computes_buy_resolution_pnl_after_fees() -> None:
    observation = _observation(entry_price=0.40, executable_notional=10.0, fee_notional=0.10)
    resolved = apply_outcome_feedback(
        observation,
        [OutcomeResolution(market_id="market-1", token_id="token-1", resolution_status="resolved", resolution_price=1.0, outcome_source="fixture", outcome_checked_ts=2000.0)],
    )

    assert resolved.resolution_status == "resolved"
    assert resolved.resolution_price == 1.0
    assert resolved.resolved_win_loss == "win"
    assert resolved.gross_resolution_pnl == pytest.approx(15.0)
    assert resolved.net_resolution_pnl == pytest.approx(14.9)
    assert resolved.outcome_source == "fixture"
    assert resolved.outcome_checked_ts == pytest.approx(2000.0)


def test_outcome_feedback_is_direction_aware_for_sell_resolution() -> None:
    observation = _observation(side="sell", entry_price=0.60, executable_notional=12.0, fee_notional=0.05)
    resolved = apply_outcome_feedback(
        observation,
        [OutcomeResolution(market_id="market-1", token_id="token-1", resolution_status="resolved", resolution_price=0.0, outcome_source="fixture")],
    )

    assert resolved.resolved_win_loss == "win"
    assert resolved.gross_resolution_pnl == pytest.approx(12.0)
    assert resolved.net_resolution_pnl == pytest.approx(11.95)


def test_outcome_feedback_fails_closed_on_unresolved_missing_or_ambiguous_outcomes() -> None:
    observation = _observation()

    pending = apply_outcome_feedback(observation, [])
    unresolved = apply_outcome_feedback(
        observation,
        [OutcomeResolution(market_id="market-1", token_id="token-1", resolution_status="unresolved", resolution_price=None)],
    )
    ambiguous = apply_outcome_feedback(
        observation,
        [
            OutcomeResolution(market_id="market-1", token_id="token-1", resolution_status="resolved", resolution_price=1.0),
            OutcomeResolution(market_id="market-1", token_id="token-1", resolution_status="resolved", resolution_price=0.0),
        ],
    )

    assert pending.resolution_status == "pending"
    assert pending.net_resolution_pnl is None
    assert unresolved.resolution_status == "pending"
    assert unresolved.net_resolution_pnl is None
    assert ambiguous.resolution_status == "ambiguous"
    assert ambiguous.net_resolution_pnl is None


def test_join_outcome_feedback_preserves_order_and_matches_by_market_and_token() -> None:
    observations = [
        _observation(market_id="market-1", token_id="token-yes"),
        _observation(market_id="market-1", token_id="token-no"),
    ]
    joined = join_outcome_feedback(
        observations,
        [OutcomeResolution(market_id="market-1", token_id="token-no", resolution_status="resolved", resolution_price=0.0)],
    )

    assert [row.token_id for row in joined] == ["token-yes", "token-no"]
    assert joined[0].resolution_status == "pending"
    assert joined[1].resolution_status == "resolved"
