from __future__ import annotations

from dataclasses import dataclass, field

from src.agents.discovery_agent import DiscoveryAgentProtocol, Hypothesis
from src.agents.validation_agent import ValidationAgentProtocol, ValidationResult


@dataclass(slots=True)
class CycleRecord:
    cycle_id: int
    proposed: tuple[Hypothesis, ...]
    decisions: tuple[ValidationResult, ...]
    promoted: tuple[Hypothesis, ...]
    monitored: tuple[Hypothesis, ...]
    rejected: tuple[Hypothesis, ...]


@dataclass(slots=True)
class Coordinator:
    discovery_agent: DiscoveryAgentProtocol
    validation_agent: ValidationAgentProtocol
    _history: list[CycleRecord] = field(default_factory=list, init=False, repr=False)

    @property
    def history(self) -> tuple[CycleRecord, ...]:
        return tuple(self._history)

    def run_cycle(self, cycle_id: int) -> CycleRecord:
        if cycle_id <= 0:
            raise ValueError("cycle_id must be positive")
        if any(record.cycle_id == cycle_id for record in self._history):
            raise ValueError(f"cycle_id {cycle_id} already exists")

        proposed = tuple(self.discovery_agent.propose(cycle_id=cycle_id))
        decisions = tuple(self.validation_agent.evaluate(list(proposed)))

        promoted = tuple(result.hypothesis for result in decisions if result.decision == "promote")
        monitored = tuple(result.hypothesis for result in decisions if result.decision == "monitor")
        rejected = tuple(result.hypothesis for result in decisions if result.decision == "reject")

        record = CycleRecord(
            cycle_id=cycle_id,
            proposed=proposed,
            decisions=decisions,
            promoted=promoted,
            monitored=monitored,
            rejected=rejected,
        )

        self._history.append(record)
        return record

    def run(self, cycles: int) -> list[CycleRecord]:
        if cycles <= 0:
            raise ValueError("cycles must be positive")
        start_cycle_id = self._history[-1].cycle_id + 1 if self._history else 1
        return [self.run_cycle(cycle_id=index) for index in range(start_cycle_id, start_cycle_id + cycles)]
