from __future__ import annotations

from src.forecast.dataset import build_forecast_training_samples, summarize_forecast_training_input_coverage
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
    assert samples[0].horizon == 1
    assert samples[0].label_source == "current_scan"
    assert samples[0].feature_vector.family == "positive_family"
    assert samples[0].feature_vector.market_prior == 0.58
    assert samples[0].feature_vector.feature_values["structural_edge"] > 0.0


def test_build_forecast_training_samples_prefers_future_journal_labels_and_tracks_horizons() -> None:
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
            structural_pair_executable_edge_bps=120.0,
            structural_pair_fill_ratio=0.88,
        ),
        DecisionJournalEntry(
            cycle_id=2,
            hypothesis_id="h-pos-2",
            market_id="m-pos",
            decision="promote",
            decision_reason="ok",
            validation_score=0.86,
            adjusted_score=0.84,
            regime_state="ok",
            live_allowed=True,
            family="positive_family",
            token_id="tok-pos",
            trade_side="buy",
            reference_price=0.67,
            decision_ts=2.0,
        ),
        DecisionJournalEntry(
            cycle_id=3,
            hypothesis_id="h-pos-3",
            market_id="m-pos",
            decision="promote",
            decision_reason="ok",
            validation_score=0.88,
            adjusted_score=0.85,
            regime_state="ok",
            live_allowed=True,
            family="positive_family",
            token_id="tok-pos",
            trade_side="buy",
            reference_price=0.74,
            decision_ts=3.0,
        ),
    ]
    current_scan_rows = [{"market_id": "m-pos", "token_id": "tok-pos", "reference_price": 0.99}]

    samples = build_forecast_training_samples(entries, current_scan_rows, horizons=(1, 2))
    horizon_lookup = {(sample.feature_vector.hypothesis_id, sample.horizon): sample for sample in samples}

    assert len(samples) == 4
    assert horizon_lookup[("h-pos-1", 1)].realized_probability == 0.67
    assert horizon_lookup[("h-pos-1", 1)].label_source == "future_journal"
    assert horizon_lookup[("h-pos-1", 2)].realized_probability == 0.74
    assert horizon_lookup[("h-pos-2", 1)].realized_probability == 0.74
    assert horizon_lookup[("h-pos-3", 1)].realized_probability == 0.99
    assert horizon_lookup[("h-pos-3", 1)].label_source == "current_scan"


def test_build_forecast_training_samples_requires_exact_token_match_for_current_scan_fallback() -> None:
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
            token_id="tok-missing",
            trade_side="buy",
            reference_price=0.58,
            liquidity_score=0.71,
            volume=12_000.0,
            decision_ts=1.0,
            structural_pair_executable_edge_bps=120.0,
            structural_pair_fill_ratio=0.88,
        )
    ]
    current_scan_rows = [
        {"market_id": "m-pos", "token_id": "tok-yes", "reference_price": 0.94},
        {"market_id": "m-pos", "token_id": "tok-no", "reference_price": 0.07},
    ]

    samples = build_forecast_training_samples(entries, current_scan_rows)

    assert samples == ()


def test_build_forecast_training_samples_never_uses_same_cycle_repeats_as_future_labels() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h-pos-1",
            market_id="m-pos",
            decision="monitor",
            decision_reason="ok",
            validation_score=0.60,
            adjusted_score=0.61,
            regime_state="ok",
            live_allowed=False,
            family="neutral_family",
            token_id="tok-pos",
            reference_price=0.58,
            decision_ts=1.0,
        ),
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h-pos-2",
            market_id="m-pos",
            decision="monitor",
            decision_reason="ok",
            validation_score=0.62,
            adjusted_score=0.63,
            regime_state="ok",
            live_allowed=False,
            family="neutral_family",
            token_id="tok-pos",
            reference_price=0.72,
            decision_ts=2.0,
        ),
    ]

    samples = build_forecast_training_samples(
        entries,
        current_scan_rows=[],
        horizons=(1,),
        include_current_scan_fallback=False,
    )
    summary = summarize_forecast_training_input_coverage(entries, horizons=(1,))

    assert samples == ()
    assert summary.journal_entry_count == 2
    assert summary.multi_entry_key_group_count == 1
    assert summary.potential_future_label_count == 0
    assert summary.warning_codes == ("no_future_horizon_labels",)


def test_summarize_forecast_training_input_coverage_explains_empty_dataset() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h-singleton",
            market_id="m-singleton",
            decision="monitor",
            decision_reason="ok",
            validation_score=0.40,
            adjusted_score=0.42,
            regime_state="ok",
            live_allowed=False,
            family="neutral_family",
            token_id="tok-singleton",
            reference_price=0.51,
            decision_ts=1.0,
        ),
        DecisionJournalEntry(
            cycle_id=2,
            hypothesis_id="h-missing-token",
            market_id="m-missing-token",
            decision="monitor",
            decision_reason="ok",
            validation_score=0.41,
            adjusted_score=0.43,
            regime_state="ok",
            live_allowed=False,
            family="neutral_family",
            token_id="",
            reference_price=0.52,
            decision_ts=2.0,
        ),
        DecisionJournalEntry(
            cycle_id=3,
            hypothesis_id="h-bad-price",
            market_id="m-bad-price",
            decision="monitor",
            decision_reason="ok",
            validation_score=0.39,
            adjusted_score=0.40,
            regime_state="ok",
            live_allowed=False,
            family="neutral_family",
            token_id="tok-bad",
            reference_price=0.0,
            decision_ts=3.0,
        ),
    ]

    summary = summarize_forecast_training_input_coverage(entries, horizons=(1, 2))

    assert summary.journal_entry_count == 3
    assert summary.price_eligible_entry_count == 2
    assert summary.missing_token_id_count == 1
    assert summary.key_group_count == 2
    assert summary.singleton_key_group_count == 2
    assert summary.multi_entry_key_group_count == 0
    assert summary.potential_future_label_count == 0
    assert summary.warning_codes == ("no_repeated_market_token_history", "no_future_horizon_labels")
