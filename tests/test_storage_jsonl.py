from __future__ import annotations

from src.models import Opportunity
from src.storage import DecisionJournalEntry, JsonlStorage


def test_jsonl_storage_roundtrip_for_opportunities_and_journal(tmp_path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)

    storage.save_opportunity(Opportunity(opportunity_id="o1", market_id="m1", score=0.42))
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=7,
                hypothesis_id="h1",
                market_id="m1",
                decision="monitor",
                decision_reason="reason-a",
                validation_score=0.6,
                adjusted_score=0.55,
                regime_state="ok",
                live_allowed=False,
                live_reason="market_not_allowlisted",
                family="spread_dislocation_mean_reversion",
                token_id="tok-1",
                trade_side="buy",
                reference_price=0.42,
                liquidity_score=0.7,
                volume=15000.0,
                decision_ts=1713340000.0,
                market_slug="market-1",
                question="Will X happen?",
                rules_text="Rule text",
                resolution_source="Official source",
                end_date="2026-05-01T00:00:00Z",
                event_id="e-1",
                event_slug="event-1",
                event_title="Event title",
                neg_risk=True,
                neg_risk_augmented=False,
            ),
            DecisionJournalEntry(
                cycle_id=8,
                hypothesis_id="h2",
                market_id="m2",
                decision="reject",
                decision_reason="reason-b",
                validation_score=0.2,
                adjusted_score=0.1,
                regime_state="monitor",
                live_allowed=False,
            ),
        ]
    )

    restored_opportunities = storage.list_opportunities()
    assert len(restored_opportunities) == 1
    assert restored_opportunities[0].opportunity_id == "o1"
    assert restored_opportunities[0].market_id == "m1"

    restored_all = storage.list_decision_journal()
    assert len(restored_all) == 2
    assert {row.cycle_id for row in restored_all} == {7, 8}

    restored_cycle = storage.list_decision_journal(cycle_id=7)
    assert len(restored_cycle) == 1
    assert restored_cycle[0].hypothesis_id == "h1"
    assert restored_cycle[0].live_reason == "market_not_allowlisted"
    assert restored_cycle[0].family == "spread_dislocation_mean_reversion"
    assert restored_cycle[0].token_id == "tok-1"
    assert restored_cycle[0].trade_side == "buy"
    assert restored_cycle[0].reference_price == 0.42
    assert restored_cycle[0].liquidity_score == 0.7
    assert restored_cycle[0].volume == 15000.0
    assert restored_cycle[0].decision_ts == 1713340000.0
    assert restored_cycle[0].market_slug == "market-1"
    assert restored_cycle[0].question == "Will X happen?"
    assert restored_cycle[0].rules_text == "Rule text"
    assert restored_cycle[0].resolution_source == "Official source"
    assert restored_cycle[0].end_date == "2026-05-01T00:00:00Z"
    assert restored_cycle[0].event_id == "e-1"
    assert restored_cycle[0].event_slug == "event-1"
    assert restored_cycle[0].event_title == "Event title"
    assert restored_cycle[0].neg_risk is True
    assert restored_cycle[0].neg_risk_augmented is False
