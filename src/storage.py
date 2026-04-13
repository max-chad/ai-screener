from __future__ import annotations

from dataclasses import dataclass, field

from src.models import Opportunity


@dataclass(slots=True)
class InMemoryStorage:
    _opportunities: list[Opportunity] = field(default_factory=list)

    def save_opportunity(self, opportunity: Opportunity) -> None:
        self._opportunities.append(opportunity)

    def list_opportunities(self) -> list[Opportunity]:
        return list(self._opportunities)
