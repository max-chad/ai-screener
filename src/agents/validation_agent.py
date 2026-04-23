from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal, Mapping, Protocol

from src.agents.discovery_agent import Hypothesis

ValidationDecision = Literal["promote", "monitor", "reject"]


def _metadata_bool(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _metadata_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return value


def _clamp_unit(value: object) -> float:
    return max(0.0, min(1.0, _metadata_float(value, 0.0)))


def _unique_tokens(*groups: tuple[str, ...]) -> tuple[str, ...]:
    ordered: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for token in group:
            if token and token not in seen:
                ordered.append(token)
                seen.add(token)
    return tuple(ordered)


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
    base_score: float = 0.0
    semantic_penalty: float = 0.0
    forecast_penalty: float = 0.0
    overlay_reasons: tuple[str, ...] = ()
    promotion_block_reasons: tuple[str, ...] = ()


class ValidationAgentProtocol(Protocol):
    def evaluate(self, hypotheses: list[Hypothesis]) -> list[ValidationResult]:
        ...


def _compute_semantic_overlay(metadata: Mapping[str, object]) -> tuple[float, tuple[str, ...], tuple[str, ...]]:
    ambiguity_score = _clamp_unit(metadata.get("semantic_ambiguity_score", 0.0))
    risk_score = _clamp_unit(metadata.get("semantic_risk_score", 0.0))
    claim_confidence = _clamp_unit(metadata.get("semantic_claim_confidence", 0.0))
    provider_present = bool(
        str(metadata.get("semantic_claim_provider", "")).strip()
        or str(metadata.get("semantic_ambiguity_provider", "")).strip()
    )

    penalty = 0.0
    reasons: list[str] = []
    if ambiguity_score > 0.2:
        penalty += min(0.2, (ambiguity_score - 0.2) * 0.4)
        reasons.append("semantic_ambiguity_penalty")
    if risk_score > 0.25:
        penalty += min(0.2, (risk_score - 0.25) * 0.25)
        reasons.append("semantic_risk_penalty")
    if provider_present and 0.0 < claim_confidence < 0.5:
        penalty += min(0.1, (0.5 - claim_confidence) * 0.2)
        reasons.append("semantic_claim_confidence_penalty")

    block_reasons: list[str] = []
    if _metadata_bool(metadata.get("semantic_ambiguity_blocked", False)):
        block_reasons.append("semantic_ambiguity_blocked")

    return min(0.35, penalty), tuple(reasons), tuple(block_reasons)


def _compute_forecast_overlay(metadata: Mapping[str, object]) -> tuple[float, tuple[str, ...], tuple[str, ...]]:
    evidence_required = _metadata_bool(metadata.get("runtime_shadow_evidence_required", False))
    supported = _metadata_bool(metadata.get("runtime_forecast_supported", False))
    promotion_eligible = _metadata_bool(metadata.get("runtime_forecast_promotion_eligible", False))
    tier = str(metadata.get("runtime_forecast_tier", "")).strip().lower() or "missing"
    explicit_block_reason = str(metadata.get("runtime_forecast_block_reason", "")).strip()
    mean_brier_improvement = _metadata_float(metadata.get("runtime_forecast_mean_brier_improvement", 0.0), 0.0)
    mean_hybrid_net_pnl_bps = _metadata_float(metadata.get("runtime_forecast_mean_hybrid_net_pnl_bps", 0.0), 0.0)

    penalty = 0.0
    reasons: list[str] = []
    if not supported:
        if evidence_required:
            penalty += 0.10
            reasons.append("forecast_shadow_missing")
    else:
        if tier == "warning":
            penalty += 0.15
            reasons.append("forecast_shadow_warning_penalty")
        elif tier == "mixed":
            penalty += 0.08
            reasons.append("forecast_shadow_mixed_penalty")
        if mean_brier_improvement <= 0.0:
            penalty += 0.05
            reasons.append("forecast_shadow_nonpositive_brier")
        if mean_hybrid_net_pnl_bps <= 0.0:
            penalty += 0.05
            reasons.append("forecast_shadow_nonpositive_net_pnl")

    block_reasons: list[str] = []
    if evidence_required and not promotion_eligible:
        if explicit_block_reason:
            block_reasons.append(explicit_block_reason)
        elif not supported:
            block_reasons.append("forecast_shadow_missing")
        elif tier != "robust":
            block_reasons.append("forecast_shadow_not_robust")
        elif mean_brier_improvement <= 0.0:
            block_reasons.append("forecast_shadow_nonpositive_brier")
        elif mean_hybrid_net_pnl_bps <= 0.0:
            block_reasons.append("forecast_shadow_nonpositive_net_pnl")
        else:
            block_reasons.append("forecast_shadow_not_promotion_eligible")

    return min(0.25, penalty), tuple(reasons), tuple(block_reasons)


@dataclass(slots=True)
class ValidationAgent:
    policy: ValidationPolicy

    def evaluate(self, hypotheses: list[Hypothesis]) -> list[ValidationResult]:
        results: list[ValidationResult] = []
        for hypothesis in hypotheses:
            metadata = hypothesis.metadata
            base_score = _clamp_unit(hypothesis.confidence)
            semantic_penalty, semantic_reasons, semantic_block_reasons = _compute_semantic_overlay(metadata)
            forecast_penalty, forecast_reasons, forecast_block_reasons = _compute_forecast_overlay(metadata)
            score = max(0.0, min(1.0, base_score - semantic_penalty - forecast_penalty))
            overlay_reasons = _unique_tokens(semantic_reasons, forecast_reasons)
            promotion_block_reasons = _unique_tokens(semantic_block_reasons, forecast_block_reasons)
            monitor_only = _metadata_bool(metadata.get("monitor_only", False))
            if monitor_only:
                if score >= self.policy.monitor_threshold:
                    decision: ValidationDecision = "monitor"
                    reason = "monitor_only capped to monitor"
                else:
                    decision = "reject"
                    reason = "monitor_only below monitor threshold"
            elif promotion_block_reasons and base_score >= self.policy.promote_threshold:
                if score >= self.policy.monitor_threshold:
                    decision = "monitor"
                    reason = f"promotion blocked by shadow evidence: {','.join(promotion_block_reasons)}"
                else:
                    decision = "reject"
                    reason = f"score below monitor threshold after shadow evidence: {','.join(promotion_block_reasons)}"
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
                    base_score=base_score,
                    semantic_penalty=semantic_penalty,
                    forecast_penalty=forecast_penalty,
                    overlay_reasons=overlay_reasons,
                    promotion_block_reasons=promotion_block_reasons,
                )
            )

        return results
