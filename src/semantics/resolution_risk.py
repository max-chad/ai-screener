from __future__ import annotations

from dataclasses import dataclass

from src.signals.features import MarketFeature


@dataclass(slots=True, frozen=True)
class ResolutionRiskSignal:
    risk_score: float
    risk_level: str
    flags: tuple[str, ...]



def _round_score(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 2)



def assess_resolution_risk(feature: MarketFeature) -> ResolutionRiskSignal:
    score = max(0.0, float(feature.semantic_ambiguity_score or 0.0))
    flags = {str(flag).strip() for flag in feature.semantic_ambiguity_flags if str(flag).strip()}
    rules_text = str(feature.rules_text or "").strip().lower()

    clarification_seen = feature.clarification_seen or ("clarif" in rules_text)
    revised_data_sensitive = feature.revised_data_sensitive or ("revised data" in rules_text)
    late_resolution_source_exposure = feature.late_resolution_source_exposure

    if clarification_seen:
        flags.add("clarification_seen")
        score += 0.10
    if revised_data_sensitive:
        flags.add("revised_data_sensitive")
        score += 0.20
    if late_resolution_source_exposure:
        flags.add("late_resolution_source_exposure")
        score += 0.15
    if str(feature.source_type or "").strip() in {"", "missing"}:
        flags.add("source_type_missing")
        score += 0.20
    if feature.semantic_ambiguity_blocked:
        flags.add("semantic_ambiguity_blocked")
        score += 0.45

    risk_score = _round_score(score)
    if feature.semantic_ambiguity_blocked or risk_score >= 0.95:
        risk_level = "blocked"
    elif risk_score >= 0.5:
        risk_level = "high"
    elif risk_score >= 0.25:
        risk_level = "medium"
    else:
        risk_level = "low"
    return ResolutionRiskSignal(
        risk_score=risk_score,
        risk_level=risk_level,
        flags=tuple(sorted(flags)),
    )
