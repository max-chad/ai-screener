from __future__ import annotations

from src.reporting.post_mortem import summarize_decision_journal
from src.storage import DecisionJournalEntry


def test_post_mortem_summarizes_decisions_regimes_and_reasons() -> None:
    entries = [
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h1",
            market_id="m1",
            decision="promote",
            decision_reason="ok",
            validation_score=0.9,
            adjusted_score=0.8,
            regime_state="ok",
            live_allowed=True,
        ),
        DecisionJournalEntry(
            cycle_id=1,
            hypothesis_id="h2",
            market_id="m1",
            decision="reject",
            decision_reason="drawdown_limit,edge_drift_high",
            validation_score=0.6,
            adjusted_score=0.3,
            regime_state="monitor",
            live_allowed=False,
        ),
        DecisionJournalEntry(
            cycle_id=2,
            hypothesis_id="h3",
            market_id="m2",
            decision="monitor",
            decision_reason="edge_drift_high",
            validation_score=0.7,
            adjusted_score=0.5,
            regime_state="monitor",
            live_allowed=False,
        ),
    ]

    report = summarize_decision_journal(entries)

    assert report.total_entries == 3
    assert report.decision_counts["promote"] == 1
    assert report.decision_counts["monitor"] == 1
    assert report.decision_counts["reject"] == 1
    assert report.regime_counts["monitor"] == 2
    assert report.top_reasons[0][0] == "edge_drift_high"
    assert report.mean_adjusted_score < report.mean_validation_score
