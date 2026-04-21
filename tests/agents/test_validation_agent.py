from __future__ import annotations

from src.agents.discovery_agent import Hypothesis
from src.agents.validation_agent import ValidationAgent, ValidationPolicy


def _hypothesis(*, confidence: float, monitor_only: str = "false") -> Hypothesis:
    return Hypothesis(
        hypothesis_id="h-monitor",
        title="monitor",
        rationale="r",
        confidence=confidence,
        metadata={"market_id": "m-monitor", "monitor_only": monitor_only},
    )


def test_validation_agent_caps_monitor_only_rows_to_monitor() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate([_hypothesis(confidence=0.766, monitor_only="true")])[0]

    assert result.score == 0.766
    assert result.decision == "monitor"
    assert result.reason == "monitor_only capped to monitor"


def test_validation_agent_rejects_monitor_only_rows_below_monitor_threshold() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate([_hypothesis(confidence=0.49, monitor_only="true")])[0]

    assert result.score == 0.49
    assert result.decision == "reject"
    assert result.reason == "monitor_only below monitor threshold"
