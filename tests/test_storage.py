from __future__ import annotations

from src.storage import DecisionJournalEntry, InMemoryStorage


def test_storage_can_filter_decision_journal_by_cycle() -> None:
    storage = InMemoryStorage()
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=1,
                hypothesis_id="h1",
                market_id="m1",
                decision="monitor",
                decision_reason="reason-1",
                validation_score=0.7,
                adjusted_score=0.6,
                regime_state="ok",
                live_allowed=False,
            ),
            DecisionJournalEntry(
                cycle_id=2,
                hypothesis_id="h2",
                market_id="m2",
                decision="reject",
                decision_reason="reason-2",
                validation_score=0.4,
                adjusted_score=0.3,
                regime_state="monitor",
                live_allowed=False,
            ),
        ]
    )

    assert len(storage.list_decision_journal()) == 2
    only_first = storage.list_decision_journal(cycle_id=1)
    assert len(only_first) == 1
    assert only_first[0].hypothesis_id == "h1"
