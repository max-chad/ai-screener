from __future__ import annotations

from src.forecast.dataset import build_forecast_training_samples
from src.storage import DecisionJournalEntry


def test_build_forecast_training_samples_uses_historical_journal_and_current_prices() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h-pos-1",
            market_id="m-pos",
            decision="promote",
            decision_reason="ok",
            validation_score=0.84,
            adjusted_score=0.82,
            regime_state="ok",
            live_allowed=True,
            family="positive_family",
            token_id="tok-pos",
            trade_side="buy",
            reference_price=0.58,
            liquidity_score=0.71,
            volume=12_000.0,
            decision_ts=1.0,
            semantic_claim_confidence=0.82,
            semantic_risk_score=0.08,
            structural_opportunity_score=0.74,
            structural_pair_executable_edge_bps=120.0,
            structural_pair_fill_ratio=0.88,
        ),
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h-skip",
            market_id="m-missing",
            decision="monitor",
            decision_reason="ok",
            validation_score=0.40,
            adjusted_score=0.42,
            regime_state="ok",
            live_allowed=False,
            family="neutral_family",
            token_id="tok-missing",
            trade_side="buy",
            reference_price=0.51,
            decision_ts=2.0,
        ),
    ]
    current_scan_rows = [
        {"market_id": "m-pos", "token_id": "tok-pos", "reference_price": 0.94},
        {"market_id": "m-other", "token_id": "tok-other", "reference_price": 0.33},
    ]

    samples = build_forecast_training_samples(entries, current_scan_rows)

    assert len(samples) == 1
    assert samples[0].timestamp == 1
    assert samples[0].realized_probability == 0.94
    assert samples[0].feature_vector.family == "positive_family"
    assert samples[0].feature_vector.market_prior == 0.58
    assert samples[0].feature_vector.feature_values["structural_edge"] > 0.0
