from __future__ import annotations

from dataclasses import dataclass, field

from src.models import Opportunity


@dataclass(slots=True, frozen=True)
class DecisionJournalEntry:
    cycle_id: int
    hypothesis_id: str
    market_id: str
    decision: str
    decision_reason: str
    validation_score: float
    adjusted_score: float
    regime_state: str
    live_allowed: bool


@dataclass(slots=True)
class InMemoryStorage:
    _opportunities: list[Opportunity] = field(default_factory=list)
    _decision_journal: list[DecisionJournalEntry] = field(default_factory=list)

    def save_opportunity(self, opportunity: Opportunity) -> None:
        self._opportunities.append(opportunity)

    def list_opportunities(self) -> list[Opportunity]:
        return list(self._opportunities)

    def save_decision_journal(self, entries: list[DecisionJournalEntry]) -> None:
        self._decision_journal.extend(entries)

    def list_decision_journal(self, cycle_id: int | None = None) -> list[DecisionJournalEntry]:
        if cycle_id is None:
            return list(self._decision_journal)
        return [entry for entry in self._decision_journal if entry.cycle_id == cycle_id]
