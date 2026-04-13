from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class Opportunity:
    opportunity_id: str
    market_id: str
    score: float
