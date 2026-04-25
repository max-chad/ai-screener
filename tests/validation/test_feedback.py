from __future__ import annotations

import math
from types import MappingProxyType

import pytest

from src.storage import DecisionJournalEntry
from src.validation.feedback import (
    FeedbackStats,
    FeedbackSummary,
    build_feedback_feature_snapshot,
    score_hypothesis,
    select_dynamic_allowlist,
    summarize_feedback,
)


def test_summarize_feedback_computes_directional_markout_scores() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h1",
            market_id="m-buy",
            decision="promote",
            decision_reason="ok",
            validation_score=0.84,
            adjusted_score=0.84,
            regime_state="ok",
            live_allowed=True,
            family="spread_dislocation_mean_reversion",
            token_id="tok-buy",
            trade_side="buy",
            reference_price=0.40,
        ),
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h2",
            market_id="m-sell",
            decision="promote",
            decision_reason="ok",
            validation_score=0.84,
            adjusted_score=0.84,
            regime_state="ok",
            live_allowed=True,
            family="momentum_exhaustion_reversal",
            token_id="tok-sell",
            trade_side="sell",
            reference_price=0.60,
        ),
    ]
    current_scan_rows = [
        {"market_id": "m-buy", "token_id": "tok-buy", "reference_price": 0.44},
        {"market_id": "m-sell", "token_id": "tok-sell", "reference_price": 0.54},
    ]

    summary = summarize_feedback(entries, current_scan_rows, min_samples=1)

    assert summary.family["spread_dislocation_mean_reversion"].mean_markout_bps > 0
    assert summary.family["momentum_exhaustion_reversal"].mean_markout_bps > 0
    assert summary.market["m-buy"].score > 0.5
    assert summary.market["m-sell"].score > 0.5


def test_summarize_feedback_uses_dynamic_taker_fee_curve_from_scan_rows() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h1",
            market_id="m-buy",
            decision="promote",
            decision_reason="ok",
            validation_score=0.84,
            adjusted_score=0.84,
            regime_state="ok",
            live_allowed=True,
            family="spread_dislocation_mean_reversion",
            token_id="tok-buy",
            trade_side="buy",
            reference_price=0.50,
        )
    ]

    summary = summarize_feedback(
        entries,
        current_scan_rows=[
            {
                "market_id": "m-buy",
                "token_id": "tok-buy",
                "reference_price": 0.52,
                "taker_base_fee": 400,
            }
        ],
        min_samples=1,
        fee_bps=4.0,
    )

    assert summary.market["m-buy"].mean_markout_bps == pytest.approx(200.0)
    assert summary.family["spread_dislocation_mean_reversion"].mean_markout_bps == pytest.approx(200.0)


def test_score_hypothesis_and_dynamic_allowlist_use_feedback_rankings() -> None:
    entries = [
        DecisionJournalEntry(1, "h1", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-top", trade_side="buy", reference_price=0.40),
        DecisionJournalEntry(2, "h2", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-top", trade_side="buy", reference_price=0.42),
        DecisionJournalEntry(1, "h3", "m-low", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-low", trade_side="buy", reference_price=0.40),
        DecisionJournalEntry(2, "h4", "m-low", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-low", trade_side="buy", reference_price=0.42),
    ]
    current_scan_rows = [
        {"market_id": "m-top", "token_id": "tok-top", "reference_price": 0.46},
        {"market_id": "m-low", "token_id": "tok-low", "reference_price": 0.39},
    ]

    summary = summarize_feedback(entries, current_scan_rows, min_samples=1)
    allowlist = select_dynamic_allowlist(summary, limit=1, min_score=0.5, min_samples=1)
    score = score_hypothesis(
        prior_confidence=0.7,
        signal_strength=0.8,
        family="spread_dislocation_mean_reversion",
        market_id="m-top",
        summary=summary,
    )

    assert allowlist == ("m-top",)
    assert score > 0.7


def test_summarize_feedback_ignores_non_finite_scan_prices() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h1",
            market_id="m-buy",
            decision="promote",
            decision_reason="ok",
            validation_score=0.84,
            adjusted_score=0.84,
            regime_state="ok",
            live_allowed=True,
            family="spread_dislocation_mean_reversion",
            token_id="tok-buy",
            trade_side="buy",
            reference_price=0.40,
        )
    ]

    summary = summarize_feedback(
        entries,
        current_scan_rows=[{"market_id": "m-buy", "token_id": "tok-buy", "reference_price": float("inf")}],
        min_samples=1,
    )

    assert "m-buy" not in summary.market
    assert "spread_dislocation_mean_reversion" not in summary.family


def test_summarize_feedback_sanitizes_non_finite_fee_bps() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h1",
            market_id="m-buy",
            decision="promote",
            decision_reason="ok",
            validation_score=0.84,
            adjusted_score=0.84,
            regime_state="ok",
            live_allowed=True,
            family="spread_dislocation_mean_reversion",
            token_id="tok-buy",
            trade_side="buy",
            reference_price=0.40,
        )
    ]
    summary = summarize_feedback(
        entries,
        current_scan_rows=[{"market_id": "m-buy", "token_id": "tok-buy", "reference_price": 0.44}],
        min_samples=1,
        fee_bps=math.inf,
    )

    assert "m-buy" in summary.market
    assert math.isfinite(summary.market["m-buy"].mean_markout_bps)


def test_build_feedback_feature_snapshot_returns_neutral_defaults_when_missing() -> None:
    summary = FeedbackSummary(
        family=MappingProxyType(
            {
                "spread_dislocation_mean_reversion": FeedbackStats(
                    samples=3,
                    mean_markout_bps=20.0,
                    win_rate=2 / 3,
                    score=0.64,
                )
            }
        ),
        market=MappingProxyType({}),
    )

    snapshot = build_feedback_feature_snapshot(
        family="missing_family",
        market_id="missing_market",
        summary=summary,
    )

    assert snapshot.family_score == 0.5
    assert snapshot.market_score == 0.5
    assert snapshot.family_samples == 0
    assert snapshot.market_samples == 0
