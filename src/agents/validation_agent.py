from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from src.agents.discovery_agent import Hypothesis

ValidationDecision = Literal["promote", "monitor", "reject"]


def _metadata_bool(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass(slots=True)
class ValidationPolicy:
    promote_threshold: float = 0.8
    monitor_threshold: float = 0.5

    def __post_init__(self) -> None:
        for field_name, value in (
            ("promote_threshold", self.promote_threshold),
            ("monitor_threshold", self.monitor_threshold),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{field_name} must be within [0, 1]")

        if self.monitor_threshold > self.promote_threshold:
            raise ValueError("monitor_threshold must be <= promote_threshold")


@dataclass(slots=True)
class ValidationResult:
    hypothesis: Hypothesis
    score: float
    decision: ValidationDecision
    reason: str


class ValidationAgentProtocol(Protocol):
    def evaluate(self, hypotheses: list[Hypothesis]) -> list[ValidationResult]:
        ...


@dataclass(slots=True)
class ValidationAgent:
    policy: ValidationPolicy

    def evaluate(self, hypotheses: list[Hypothesis]) -> list[ValidationResult]:
        results: list[ValidationResult] = []
        for hypothesis in hypotheses:
            score = max(0.0, min(1.0, hypothesis.confidence))
            monitor_only = _metadata_bool(hypothesis.metadata.get("monitor_only", False))
            if monitor_only:
                if score >= self.policy.monitor_threshold:
                    decision: ValidationDecision = "monitor"
                    reason = "monitor_only capped to monitor"
                else:
                    decision = "reject"
                    reason = "monitor_only below monitor threshold"
            elif score >= self.policy.promote_threshold:
                decision = "promote"
                reason = "score met promote threshold"
            elif score >= self.policy.monitor_threshold:
                decision = "monitor"
                reason = "score met monitor threshold"
            else:
                decision = "reject"
                reason = "score below monitor threshold"

            results.append(
                ValidationResult(
                    hypothesis=hypothesis,
                    score=score,
                    decision=decision,
                    reason=reason,
                )
            )

        return results
