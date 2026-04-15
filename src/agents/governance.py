from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RequestedDecision = Literal["promote", "monitor", "reject"]


@dataclass(slots=True, frozen=True)
class GovernancePolicy:
    min_promote_confidence: float = 0.8
    max_daily_drawdown_bps: float = 150.0


@dataclass(slots=True, frozen=True)
class GovernanceInputs:
    confidence: float
    robustness_accepted: bool
    regime_state: Literal["ok", "monitor", "halt"]
    daily_drawdown_bps: float


@dataclass(slots=True, frozen=True)
class GovernanceDecision:
    decision: RequestedDecision
    reasons: tuple[str, ...]


def apply_governance(
    requested_decision: RequestedDecision,
    inputs: GovernanceInputs,
    policy: GovernancePolicy,
) -> GovernanceDecision:
    reasons: list[str] = []

    if not inputs.robustness_accepted:
        reasons.append("robustness_failed")

    if inputs.daily_drawdown_bps > policy.max_daily_drawdown_bps:
        reasons.append("drawdown_limit_exceeded")

    if inputs.regime_state == "halt":
        reasons.append("regime_halt")

    if reasons:
        return GovernanceDecision(decision="reject", reasons=tuple(reasons))

    if requested_decision == "promote":
        if inputs.regime_state == "monitor":
            return GovernanceDecision(decision="monitor", reasons=("regime_monitor",))
        if inputs.confidence < policy.min_promote_confidence:
            return GovernanceDecision(decision="monitor", reasons=("confidence_below_promote_floor",))

    return GovernanceDecision(decision=requested_decision, reasons=())
