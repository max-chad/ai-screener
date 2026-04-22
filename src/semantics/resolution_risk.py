from __future__ import annotations

import re
from dataclasses import dataclass

from src.semantics.title_rules_divergence import assess_title_rules_divergence

_CLARIFICATION_SENSITIVE_PATTERNS = (
    re.compile(r"\bclarif(?:y|ied|ication|ications)\b"),
    re.compile(r"\bdiscretion(?:ary)?\b"),
    re.compile(r"\bsubject to\b"),
    re.compile(r"\bunless otherwise\b"),
    re.compile(r"\binterpret(?:ation|ed|ive)?\b"),
    re.compile(r"\bdeem(?:ed)?\b"),
    re.compile(r"\beditorial\b"),
)


@dataclass(slots=True, frozen=True)
class ResolutionRiskAssessment:
    score: float
    level: str
    flags: tuple[str, ...]
    blocked: bool


def _normalize_text(value: object) -> str:
    return str(value or "").strip()


def _contains_clarification_sensitive_language(*parts: str) -> bool:
    haystack = " \n".join(part.lower() for part in parts if part)
    if not haystack:
        return False
    return any(pattern.search(haystack) for pattern in _CLARIFICATION_SENSITIVE_PATTERNS)


def assess_resolution_risk(
    *,
    question: str = "",
    rules_text: str = "",
    resolution_source: str = "",
    end_date: str = "",
) -> ResolutionRiskAssessment:
    normalized_question = _normalize_text(question)
    normalized_rules = _normalize_text(rules_text)
    normalized_source = _normalize_text(resolution_source)
    normalized_end_date = _normalize_text(end_date)

    flags: list[str] = []
    score = 0.0

    if not normalized_rules:
        flags.append("rules_missing")
        score += 0.6
    elif len(normalized_rules) < 48:
        flags.append("rules_sparse")
        score += 0.15

    if not normalized_source:
        flags.append("resolution_source_missing")
        score += 0.2

    if not normalized_end_date:
        flags.append("end_date_missing")
        score += 0.1

    if not normalized_question:
        flags.append("question_missing")
        score += 0.15

    if _contains_clarification_sensitive_language(normalized_question, normalized_rules):
        flags.append("clarification_sensitive")
        score += 0.3

    divergence = assess_title_rules_divergence(
        question=normalized_question,
        rules_text=normalized_rules,
    )
    for flag in divergence.flags:
        if flag not in flags:
            flags.append(flag)
    score += divergence.score

    score = min(1.0, max(0.0, score))
    blocked = (
        "rules_missing" in flags
        or divergence.blocked
        or score >= 0.75
        or (
            "clarification_sensitive" in flags
            and "resolution_source_missing" in flags
        )
    )

    if blocked:
        level = "blocked"
    elif score >= 0.5:
        level = "high"
    elif score >= 0.25:
        level = "medium"
    else:
        level = "low"

    return ResolutionRiskAssessment(
        score=score,
        level=level,
        flags=tuple(flags),
        blocked=blocked,
    )
