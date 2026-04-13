from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Protocol


@dataclass(slots=True)
class Hypothesis:
    hypothesis_id: str
    title: str
    rationale: str
    confidence: float
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.metadata = MappingProxyType(dict(self.metadata))


class DiscoveryAgentProtocol(Protocol):
    def propose(self, cycle_id: int) -> list[Hypothesis]:
        ...


@dataclass(slots=True)
class DiscoveryAgent:
    seed_hypotheses: tuple[Hypothesis, ...]

    def propose(self, cycle_id: int) -> list[Hypothesis]:
        return [
            Hypothesis(
                hypothesis_id=h.hypothesis_id,
                title=h.title,
                rationale=h.rationale,
                confidence=h.confidence,
                metadata={**h.metadata, "cycle_id": str(cycle_id)},
            )
            for h in self.seed_hypotheses
        ]
