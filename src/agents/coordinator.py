from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from src.agents.discovery_agent import DiscoveryAgentProtocol, Hypothesis
from src.agents.governance import (
    GovernanceDecision,
    GovernanceInputs,
    GovernancePolicy,
    apply_governance,
)
from src.agents.validation_agent import ValidationAgentProtocol, ValidationDecision, ValidationResult
from src.live.safe_adapter import LiveOrderDecision, LiveOrderRequest, LiveSafetyConfig, evaluate_live_order
from src.validation.regime_guardrails import RegimeDecision, RegimeInputs, evaluate_regime_state


@dataclass(slots=True)
class DecisionTrace:
    hypothesis_id: str
    market_id: str
    validation_score: float
    validation_decision: ValidationDecision
    validation_reason: str
    governance_decision: ValidationDecision
    governance_reasons: tuple[str, ...]
    regime_state: str
    live_allowed: bool
    live_reasons: tuple[str, ...]


@dataclass(slots=True)
class CycleRecord:
    cycle_id: int
    proposed: tuple[Hypothesis, ...]
    decisions: tuple[ValidationResult, ...]
    promoted: tuple[Hypothesis, ...]
    monitored: tuple[Hypothesis, ...]
    rejected: tuple[Hypothesis, ...]
    regime_decision: RegimeDecision | None = None
    governance_decisions: tuple[GovernanceDecision, ...] = ()
    live_decisions: tuple[LiveOrderDecision, ...] = ()
    decision_traces: tuple[DecisionTrace, ...] = ()


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _build_regime_inputs(regime_metrics: Mapping[str, float] | None) -> RegimeInputs:
    payload = regime_metrics or {}
    return RegimeInputs(
        volatility=_to_float(payload.get("volatility", 0.3)),
        spread_bps=_to_float(payload.get("spread_bps", 30.0)),
        depth_score=_to_float(payload.get("depth_score", 0.7)),
        fill_rate=_to_float(payload.get("fill_rate", 0.75)),
        edge_decay_bps=_to_float(payload.get("edge_decay_bps", 15.0)),
    )


@dataclass(slots=True)
class Coordinator:
    discovery_agent: DiscoveryAgentProtocol
    validation_agent: ValidationAgentProtocol
    governance_policy: GovernancePolicy | None = None
    live_safety_config: LiveSafetyConfig | None = None
    _history: list[CycleRecord] = field(default_factory=list, init=False, repr=False)

    @property
    def history(self) -> tuple[CycleRecord, ...]:
        return tuple(self._history)

    def run_cycle(
        self,
        cycle_id: int,
        regime_metrics: Mapping[str, float] | None = None,
        daily_drawdown_bps: float = 0.0,
    ) -> CycleRecord:
        if cycle_id <= 0:
            raise ValueError("cycle_id must be positive")
        if any(record.cycle_id == cycle_id for record in self._history):
            raise ValueError(f"cycle_id {cycle_id} already exists")

        proposed = tuple(self.discovery_agent.propose(cycle_id=cycle_id))
        decisions = tuple(self.validation_agent.evaluate(list(proposed)))

        regime_decision = evaluate_regime_state(_build_regime_inputs(regime_metrics))

        governance_decisions: list[GovernanceDecision] = []
        promoted: list[Hypothesis] = []
        monitored: list[Hypothesis] = []
        rejected: list[Hypothesis] = []
        validation_by_id = {row.hypothesis.hypothesis_id: row for row in decisions}
        governance_by_id: dict[str, GovernanceDecision] = {}

        for validation_result in decisions:
            requested = validation_result.decision
            if self.governance_policy is None:
                governance = GovernanceDecision(decision=requested, reasons=())
            else:
                governance = apply_governance(
                    requested_decision=requested,
                    inputs=GovernanceInputs(
                        confidence=validation_result.score,
                        robustness_accepted=regime_decision.state != "halt",
                        regime_state=regime_decision.state,
                        daily_drawdown_bps=daily_drawdown_bps,
                    ),
                    policy=self.governance_policy,
                )
            governance_decisions.append(governance)
            governance_by_id[validation_result.hypothesis.hypothesis_id] = governance

            if governance.decision == "promote":
                promoted.append(validation_result.hypothesis)
            elif governance.decision == "monitor":
                monitored.append(validation_result.hypothesis)
            else:
                rejected.append(validation_result.hypothesis)

        live_decisions: list[LiveOrderDecision] = []
        live_by_id: dict[str, LiveOrderDecision] = {}
        if self.live_safety_config is not None:
            for hypothesis in promoted:
                market_id = str(hypothesis.metadata.get("market_id", hypothesis.hypothesis_id))
                notional = _to_float(hypothesis.metadata.get("order_notional", 10.0), 10.0)
                live_decision = evaluate_live_order(
                    request=LiveOrderRequest(market_id=market_id, side="buy", notional=notional),
                    config=self.live_safety_config,
                )
                live_decisions.append(live_decision)
                live_by_id[hypothesis.hypothesis_id] = live_decision

        decision_traces: list[DecisionTrace] = []
        for hypothesis in proposed:
            hypothesis_id = hypothesis.hypothesis_id
            validation_result = validation_by_id[hypothesis_id]
            governance_result = governance_by_id[hypothesis_id]
            live_result = live_by_id.get(hypothesis_id)

            if live_result is None:
                live_allowed = False
                if governance_result.decision != "promote":
                    live_reasons = ("not_promoted_for_live",)
                else:
                    live_reasons = ("live_safety_not_configured",)
            else:
                live_allowed = live_result.allowed
                live_reasons = live_result.reasons

            decision_traces.append(
                DecisionTrace(
                    hypothesis_id=hypothesis_id,
                    market_id=str(hypothesis.metadata.get("market_id", hypothesis_id)),
                    validation_score=validation_result.score,
                    validation_decision=validation_result.decision,
                    validation_reason=validation_result.reason,
                    governance_decision=governance_result.decision,
                    governance_reasons=governance_result.reasons,
                    regime_state=regime_decision.state,
                    live_allowed=live_allowed,
                    live_reasons=live_reasons,
                )
            )

        record = CycleRecord(
            cycle_id=cycle_id,
            proposed=proposed,
            decisions=decisions,
            promoted=tuple(promoted),
            monitored=tuple(monitored),
            rejected=tuple(rejected),
            regime_decision=regime_decision,
            governance_decisions=tuple(governance_decisions),
            live_decisions=tuple(live_decisions),
            decision_traces=tuple(decision_traces),
        )

        self._history.append(record)
        return record

    def run(self, cycles: int) -> list[CycleRecord]:
        if cycles <= 0:
            raise ValueError("cycles must be positive")
        start_cycle_id = self._history[-1].cycle_id + 1 if self._history else 1
        return [self.run_cycle(cycle_id=index) for index in range(start_cycle_id, start_cycle_id + cycles)]
