from __future__ import annotations

import pytest

from src.agents.discovery_agent import Hypothesis
from src.agents.validation_agent import ValidationAgent, ValidationPolicy


def _hypothesis(
    *,
    confidence: float,
    monitor_only: str = "false",
    metadata: dict[str, str] | None = None,
) -> Hypothesis:
    payload = {"market_id": "m-monitor", "monitor_only": monitor_only}
    if metadata:
        payload.update(metadata)
    return Hypothesis(
        hypothesis_id="h-monitor",
        title="monitor",
        rationale="r",
        confidence=confidence,
        metadata=payload,
    )


def test_validation_agent_caps_monitor_only_rows_to_monitor() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate([_hypothesis(confidence=0.91, monitor_only="true")])[0]

    assert result.score == 0.91
    assert result.decision == "monitor"
    assert result.reason == "monitor_only capped to monitor"


def test_validation_agent_rejects_monitor_only_rows_below_monitor_threshold() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate([_hypothesis(confidence=0.49, monitor_only="true")])[0]

    assert result.score == 0.49
    assert result.decision == "reject"
    assert result.reason == "monitor_only below monitor threshold"


def test_validation_agent_semantic_penalties_lower_confidence() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate(
        [
            _hypothesis(
                confidence=0.91,
                metadata={
                    "semantic_ambiguity_score": "0.60",
                    "semantic_risk_score": "0.50",
                },
            )
        ]
    )[0]

    assert result.base_score == pytest.approx(0.91)
    assert result.score < result.base_score
    assert result.semantic_penalty > 0.0
    assert result.decision == "monitor"
    assert "semantic_ambiguity_penalty" in result.overlay_reasons
    assert "semantic_risk_penalty" in result.overlay_reasons


def test_validation_agent_caps_promotion_when_semantic_overlay_marks_row_blocked() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate(
        [
            _hypothesis(
                confidence=0.91,
                metadata={
                    "semantic_ambiguity_score": "0.25",
                    "semantic_ambiguity_blocked": "true",
                },
            )
        ]
    )[0]

    assert result.decision == "monitor"
    assert result.reason.startswith("promotion blocked by shadow evidence")
    assert result.promotion_block_reasons == ("semantic_ambiguity_blocked",)
    assert result.semantic_penalty > 0.0


def test_validation_agent_caps_promotion_when_forecast_shadow_evidence_is_missing() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate(
        [
            _hypothesis(
                confidence=0.91,
                metadata={
                    "runtime_shadow_evidence_required": "true",
                    "runtime_forecast_supported": "false",
                    "runtime_forecast_promotion_eligible": "false",
                    "runtime_forecast_tier": "missing",
                },
            )
        ]
    )[0]

    assert result.decision == "monitor"
    assert result.reason.startswith("promotion blocked by shadow evidence")
    assert result.forecast_penalty > 0.0
    assert result.promotion_block_reasons == ("forecast_shadow_missing",)


def test_validation_agent_allows_promotion_with_robust_forecast_shadow_evidence() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate(
        [
            _hypothesis(
                confidence=0.91,
                metadata={
                    "runtime_shadow_evidence_required": "true",
                    "runtime_forecast_supported": "true",
                    "runtime_forecast_promotion_eligible": "true",
                    "runtime_forecast_tier": "robust",
                    "runtime_forecast_mean_brier_improvement": "0.04",
                    "runtime_forecast_mean_hybrid_net_pnl_bps": "12.0",
                },
            )
        ]
    )[0]

    assert result.decision == "promote"
    assert result.forecast_penalty == pytest.approx(0.0)
    assert result.promotion_block_reasons == ()


def test_validation_agent_preserves_explicit_runtime_forecast_block_reason() -> None:
    result = ValidationAgent(
        policy=ValidationPolicy(promote_threshold=0.75, monitor_threshold=0.5)
    ).evaluate(
        [
            _hypothesis(
                confidence=0.91,
                metadata={
                    "runtime_shadow_evidence_required": "true",
                    "runtime_forecast_supported": "true",
                    "runtime_forecast_promotion_eligible": "false",
                    "runtime_forecast_tier": "robust",
                    "runtime_forecast_block_reason": "forecast_global_shadow_not_accepted",
                    "runtime_forecast_mean_brier_improvement": "0.04",
                    "runtime_forecast_mean_hybrid_net_pnl_bps": "12.0",
                },
            )
        ]
    )[0]

    assert result.decision == "monitor"
    assert result.reason.startswith("promotion blocked by shadow evidence")
    assert result.promotion_block_reasons == ("forecast_global_shadow_not_accepted",)
