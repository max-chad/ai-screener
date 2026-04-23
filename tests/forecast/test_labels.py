from __future__ import annotations

from src.forecast.labels import build_horizon_label_map
from src.storage import DecisionJournalEntry


def _entry(cycle_id: int, hypothesis_id: str, *, market_id: str = "m-pos", token_id: str = "tok-pos", price: float = 0.5) -> DecisionJournalEntry:
    return DecisionJournalEntry(
        cycle_id=cycle_id,
        hypothesis_id=hypothesis_id,
        market_id=market_id,
        decision="promote",
        decision_reason="ok",
        validation_score=0.8,
        adjusted_score=0.78,
        regime_state="ok",
        live_allowed=True,
        family="positive_family",
        token_id=token_id,
        trade_side="buy",
        reference_price=price,
        decision_ts=float(cycle_id),
    )


def test_build_horizon_label_map_tracks_multiple_future_horizons() -> None:
    entries = [
        _entry(1, "h1", price=0.41),
        _entry(2, "h2", price=0.63),
        _entry(4, "h3", price=0.74),
        _entry(5, "other", market_id="m-other", token_id="tok-other", price=0.22),
    ]

    labels = build_horizon_label_map(entries, horizons=(1, 2))

    first_horizon = labels[(1, "h1", 1)]
    second_horizon = labels[(1, "h1", 2)]

    assert first_horizon.future_cycle_id == 2
    assert first_horizon.realized_probability == 0.63
    assert second_horizon.future_cycle_id == 4
    assert second_horizon.realized_probability == 0.74
    assert (4, "h3", 1) not in labels
    assert (5, "other", 1) not in labels


def test_build_horizon_label_map_preserves_zero_probability_outcomes() -> None:
    entries = [
        _entry(1, "h1", price=0.41),
        _entry(2, "h2", price=0.0),
    ]

    labels = build_horizon_label_map(entries, horizons=(1,))

    first_horizon = labels[(1, "h1", 1)]
    assert first_horizon.future_cycle_id == 2
    assert first_horizon.realized_probability == 0.0
    assert round(first_horizon.markout_bps, 6) == -10000.0
