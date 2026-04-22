from __future__ import annotations

import re
from dataclasses import dataclass

from src.signals.features import MarketFeature

_TOKEN_RE = re.compile(r"[a-z0-9%]+")
_GT_TERMS = ("above", "over", "exceed", "exceeds", "greater", "more than", "at least")
_LT_TERMS = ("below", "under", "less", "fewer than", "at most", "no more than")
_AFTER_TERMS = ("after",)
_BEFORE_TERMS = ("before", "by", "until", "through")
_STOPWORDS = {
    "the",
    "a",
    "an",
    "this",
    "that",
    "if",
    "will",
    "market",
    "resolves",
    "resolve",
    "yes",
    "according",
    "official",
    "release",
    "based",
    "on",
    "in",
    "of",
    "to",
    "be",
    "is",
}


@dataclass(slots=True, frozen=True)
class TitleRulesDivergenceSignal:
    score: float
    flags: tuple[str, ...]



def _normalize(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())



def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in text for phrase in phrases)



def _keyword_tokens(text: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(text) if token not in _STOPWORDS and len(token) > 1}



def assess_title_rules_divergence(feature: MarketFeature) -> TitleRulesDivergenceSignal:
    question = _normalize(feature.question)
    rules_text = _normalize(feature.rules_text)
    if not question or not rules_text:
        return TitleRulesDivergenceSignal(score=0.0, flags=())

    flags: set[str] = set()
    if (_contains_any(question, _GT_TERMS) and _contains_any(rules_text, _LT_TERMS)) or (
        _contains_any(question, _LT_TERMS) and _contains_any(rules_text, _GT_TERMS)
    ):
        flags.add("comparator_conflict")
    if (_contains_any(question, _AFTER_TERMS) and _contains_any(rules_text, _BEFORE_TERMS)) or (
        _contains_any(question, _BEFORE_TERMS) and _contains_any(rules_text, _AFTER_TERMS)
    ):
        flags.add("temporal_operator_conflict")

    if flags:
        return TitleRulesDivergenceSignal(score=0.9, flags=tuple(sorted(flags)))

    question_tokens = _keyword_tokens(question)
    rules_tokens = _keyword_tokens(rules_text)
    if question_tokens and rules_tokens:
        overlap = len(question_tokens & rules_tokens) / max(1, len(question_tokens))
        if overlap < 0.35:
            return TitleRulesDivergenceSignal(score=0.35, flags=("low_keyword_overlap",))

    return TitleRulesDivergenceSignal(score=0.0, flags=())
