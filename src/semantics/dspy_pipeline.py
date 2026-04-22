from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Protocol

from src.semantics.dspy_cache import DSPyCacheProtocol, InMemoryDSPyCache
from src.semantics.dspy_signatures import DSPyUnavailableError, build_signature_bundle, dspy_available
from src.semantics.rules_snapshot import build_rules_snapshot
from src.signals.features import MarketFeature

_COMPARATOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("gte", re.compile(r"\b(at least|no less than|not below)\b", re.IGNORECASE)),
    ("gt", re.compile(r"\b(above|over|exceed|exceeds|greater than|more than)\b", re.IGNORECASE)),
    ("lte", re.compile(r"\b(at most|no more than|not above)\b", re.IGNORECASE)),
    ("lt", re.compile(r"\b(below|under|less than|fewer than)\b", re.IGNORECASE)),
)
_THRESHOLD_PATTERN = re.compile(r"(?<!\w)[+-]?\d[\d,]*(?:\.\d+)?%?\b")


@dataclass(slots=True, frozen=True)
class CanonicalClaimResult:
    canonical_claim_id: str
    subject: str
    comparator: str
    threshold: str
    time_scope: str
    resolution_authority: str
    source_type: str
    rules_hash: str
    confidence: float
    notes: tuple[str, ...] = ()
    provider: str = "fallback"


@dataclass(slots=True, frozen=True)
class ResolutionAmbiguityResult:
    risk_score: float
    risk_level: str
    flags: tuple[str, ...]
    blocked: bool
    source_type: str
    rules_hash: str
    notes: tuple[str, ...] = ()
    provider: str = "fallback"


@dataclass(slots=True, frozen=True)
class ClaimRelationResult:
    relation_type: str
    confidence: float
    reasons: tuple[str, ...]
    provider: str = "fallback"


class SemanticShadowModules(Protocol):
    def canonicalize_claim(self, **kwargs: Any) -> Any:
        ...

    def assess_resolution_ambiguity(self, **kwargs: Any) -> Any:
        ...

    def classify_claim_relation(self, **kwargs: Any) -> Any:
        ...


@dataclass(slots=True)
class _DefaultSemanticShadowModules:
    canonicalize_claim: Any
    assess_resolution_ambiguity: Any
    classify_claim_relation: Any


@dataclass(slots=True)
class DSPySemanticPipeline:
    enabled: bool = True
    cache: DSPyCacheProtocol | None = None
    module_builder: Callable[[], SemanticShadowModules] | None = None
    dspy_available: bool | None = None
    _modules: SemanticShadowModules | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.cache is None:
            self.cache = InMemoryDSPyCache()
        if self.dspy_available is None:
            self.dspy_available = True if self.module_builder is not None else dspy_available()

    def _cache_key(self, namespace: str, payload: dict[str, Any], rules_hash: str = "") -> str:
        normalized_hash = str(rules_hash or "").strip()
        if normalized_hash:
            return normalized_hash
        digest = hashlib.sha256(
            json.dumps({"namespace": namespace, **payload}, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return digest

    def _get_modules(self) -> SemanticShadowModules:
        if self._modules is None:
            builder = self.module_builder or self._build_default_modules
            self._modules = builder()
        return self._modules

    def _build_default_modules(self) -> SemanticShadowModules:
        try:
            import dspy  # type: ignore
        except Exception as exc:  # pragma: no cover - dependency missing path.
            raise DSPyUnavailableError("dspy is not installed") from exc
        signatures = build_signature_bundle(dspy)
        return _DefaultSemanticShadowModules(
            canonicalize_claim=dspy.ChainOfThought(signatures.CanonicalizeClaim),
            assess_resolution_ambiguity=dspy.ChainOfThought(signatures.AssessResolutionAmbiguity),
            classify_claim_relation=dspy.ChainOfThought(signatures.ClassifyClaimRelation),
        )

    def canonicalize_claim(
        self,
        *,
        question: str,
        rules_text: str,
        resolution_source: str,
        end_date: str,
        rules_hash: str = "",
    ) -> CanonicalClaimResult:
        payload = {
            "question": question,
            "rules_text": rules_text,
            "resolution_source": resolution_source,
            "end_date": end_date,
        }
        cache_key = self._cache_key("canonicalize_claim", payload, rules_hash)
        if self.cache is not None:
            cached = self.cache.get("canonicalize_claim", cache_key)
            if cached is not None:
                return self._canonical_from_dict(cached, provider="cache")

        snapshot = build_rules_snapshot(
            question=question,
            rules_text=rules_text,
            resolution_source=resolution_source,
            end_date=end_date,
        )
        result: CanonicalClaimResult
        if self.enabled and self.dspy_available:
            try:
                raw = self._get_modules().canonicalize_claim(**payload)
            except Exception:
                result = self._fallback_canonicalize(payload=payload, rules_hash=cache_key, source_type=snapshot.source_type)
            else:
                result = self._canonical_from_raw(raw, rules_hash=cache_key, source_type=snapshot.source_type, provider="dspy")
        else:
            result = self._fallback_canonicalize(payload=payload, rules_hash=cache_key, source_type=snapshot.source_type)

        if self.cache is not None:
            self.cache.set("canonicalize_claim", cache_key, self._canonical_to_dict(result))
        return result

    def assess_resolution_ambiguity(
        self,
        *,
        question: str,
        rules_text: str,
        resolution_source: str,
        end_date: str,
        rules_hash: str = "",
    ) -> ResolutionAmbiguityResult:
        payload = {
            "question": question,
            "rules_text": rules_text,
            "resolution_source": resolution_source,
            "end_date": end_date,
        }
        cache_key = self._cache_key("assess_resolution_ambiguity", payload, rules_hash)
        if self.cache is not None:
            cached = self.cache.get("assess_resolution_ambiguity", cache_key)
            if cached is not None:
                return self._ambiguity_from_dict(cached, provider="cache")

        snapshot = build_rules_snapshot(**payload)
        if self.enabled and self.dspy_available:
            try:
                raw = self._get_modules().assess_resolution_ambiguity(**payload)
            except Exception:
                result = self._fallback_ambiguity(payload=payload, rules_hash=cache_key, source_type=snapshot.source_type)
            else:
                result = self._ambiguity_from_raw(raw, rules_hash=cache_key, source_type=snapshot.source_type, provider="dspy")
        else:
            result = self._fallback_ambiguity(payload=payload, rules_hash=cache_key, source_type=snapshot.source_type)

        if self.cache is not None:
            self.cache.set("assess_resolution_ambiguity", cache_key, self._ambiguity_to_dict(result))
        return result

    def classify_claim_relation(self, *, left: CanonicalClaimResult, right: CanonicalClaimResult) -> ClaimRelationResult:
        payload = {
            "left_claim": self._claim_summary(left),
            "right_claim": self._claim_summary(right),
        }
        cache_key = self._cache_key("classify_claim_relation", payload, f"{left.rules_hash}:{right.rules_hash}")
        if self.cache is not None:
            cached = self.cache.get("classify_claim_relation", cache_key)
            if cached is not None:
                return self._relation_from_dict(cached, provider="cache")

        if self.enabled and self.dspy_available:
            try:
                raw = self._get_modules().classify_claim_relation(**payload)
            except Exception:
                result = self._fallback_relation(left=left, right=right)
            else:
                result = self._relation_from_raw(raw, provider="dspy")
        else:
            result = self._fallback_relation(left=left, right=right)

        if self.cache is not None:
            self.cache.set("classify_claim_relation", cache_key, self._relation_to_dict(result))
        return result

    def _fallback_canonicalize(self, *, payload: dict[str, Any], rules_hash: str, source_type: str) -> CanonicalClaimResult:
        normalized_question = self._normalize_text(payload.get("question", ""))
        canonical_claim_id = hashlib.sha256(
            "\n".join(
                (
                    normalized_question,
                    self._normalize_text(payload.get("rules_text", "")),
                    self._normalize_text(payload.get("resolution_source", "")),
                    self._normalize_text(payload.get("end_date", "")),
                )
            ).encode("utf-8")
        ).hexdigest()[:16]
        return CanonicalClaimResult(
            canonical_claim_id=canonical_claim_id,
            subject=normalized_question,
            comparator=self._extract_comparator(normalized_question),
            threshold=self._extract_threshold(normalized_question),
            time_scope=self._normalize_text(payload.get("end_date", "")),
            resolution_authority=self._normalize_text(payload.get("resolution_source", "")),
            source_type=source_type,
            rules_hash=rules_hash,
            confidence=0.25,
            notes=("fallback_heuristic",),
            provider="fallback",
        )

    def _fallback_ambiguity(self, *, payload: dict[str, Any], rules_hash: str, source_type: str) -> ResolutionAmbiguityResult:
        question = self._normalize_text(payload.get("question", ""))
        rules_text = self._normalize_text(payload.get("rules_text", ""))
        resolution_source = self._normalize_text(payload.get("resolution_source", ""))
        end_date = self._normalize_text(payload.get("end_date", ""))

        flags: list[str] = []
        score = 0.0
        if not rules_text:
            flags.append("rules_missing")
            score += 0.6
        if not resolution_source:
            flags.append("resolution_source_missing")
            score += 0.2
        if not end_date:
            flags.append("end_date_missing")
            score += 0.1
        if "clarif" in rules_text:
            flags.append("clarification_sensitive")
            score += 0.3
        if question and rules_text and question not in rules_text:
            flags.append("title_rules_divergence_unverified")
            score += 0.05

        blocked = "rules_missing" in flags or score >= 0.75 or (
            "clarification_sensitive" in flags and "resolution_source_missing" in flags
        )
        level = "blocked" if blocked else "high" if score >= 0.5 else "medium" if score >= 0.25 else "low"
        return ResolutionAmbiguityResult(
            risk_score=self._clamp_unit(score),
            risk_level=level,
            flags=tuple(flags),
            blocked=blocked,
            source_type=source_type,
            rules_hash=rules_hash,
            notes=("fallback_resolution_heuristic",),
            provider="fallback",
        )

    def _fallback_relation(self, *, left: CanonicalClaimResult, right: CanonicalClaimResult) -> ClaimRelationResult:
        if left.rules_hash and left.rules_hash == right.rules_hash:
            return ClaimRelationResult(
                relation_type="exact_equivalent",
                confidence=0.9,
                reasons=("same_rules_hash",),
                provider="fallback",
            )
        if left.canonical_claim_id == right.canonical_claim_id:
            return ClaimRelationResult(
                relation_type="exact_equivalent",
                confidence=0.85,
                reasons=("same_canonical_claim_id",),
                provider="fallback",
            )
        if (
            left.subject
            and left.subject == right.subject
            and left.time_scope == right.time_scope
            and left.resolution_authority == right.resolution_authority
        ):
            return ClaimRelationResult(
                relation_type="near_equivalent",
                confidence=0.7,
                reasons=("subject_time_authority_match",),
                provider="fallback",
            )
        return ClaimRelationResult(
            relation_type="unrelated",
            confidence=0.25,
            reasons=("fallback_no_match",),
            provider="fallback",
        )

    def _claim_summary(self, claim: CanonicalClaimResult) -> str:
        return " | ".join(
            part
            for part in (
                claim.subject,
                claim.comparator,
                claim.threshold,
                claim.time_scope,
                claim.resolution_authority,
            )
            if part
        )

    def _canonical_from_raw(self, raw: Any, *, rules_hash: str, source_type: str, provider: str) -> CanonicalClaimResult:
        return CanonicalClaimResult(
            canonical_claim_id=str(self._get_value(raw, "canonical_claim_id", "")).strip() or rules_hash[:16],
            subject=str(self._get_value(raw, "subject", "")).strip(),
            comparator=str(self._get_value(raw, "comparator", "unknown")).strip() or "unknown",
            threshold=str(self._get_value(raw, "threshold", "")).strip(),
            time_scope=str(self._get_value(raw, "time_scope", "")).strip(),
            resolution_authority=str(self._get_value(raw, "resolution_authority", "")).strip(),
            source_type=source_type,
            rules_hash=rules_hash,
            confidence=self._clamp_unit(self._get_value(raw, "confidence", 0.0)),
            notes=self._tupleize(self._get_value(raw, "notes", ())),
            provider=provider,
        )

    def _ambiguity_from_raw(self, raw: Any, *, rules_hash: str, source_type: str, provider: str) -> ResolutionAmbiguityResult:
        return ResolutionAmbiguityResult(
            risk_score=self._clamp_unit(self._get_value(raw, "risk_score", 0.0)),
            risk_level=str(self._get_value(raw, "risk_level", "low")).strip() or "low",
            flags=self._tupleize(self._get_value(raw, "flags", ())),
            blocked=self._to_bool(self._get_value(raw, "blocked", False)),
            source_type=source_type,
            rules_hash=rules_hash,
            notes=self._tupleize(self._get_value(raw, "notes", ())),
            provider=provider,
        )

    def _relation_from_raw(self, raw: Any, *, provider: str) -> ClaimRelationResult:
        return ClaimRelationResult(
            relation_type=str(self._get_value(raw, "relation_type", "unrelated")).strip() or "unrelated",
            confidence=self._clamp_unit(self._get_value(raw, "confidence", 0.0)),
            reasons=self._tupleize(self._get_value(raw, "reasons", ())),
            provider=provider,
        )

    def _canonical_to_dict(self, result: CanonicalClaimResult) -> dict[str, Any]:
        return {
            "canonical_claim_id": result.canonical_claim_id,
            "subject": result.subject,
            "comparator": result.comparator,
            "threshold": result.threshold,
            "time_scope": result.time_scope,
            "resolution_authority": result.resolution_authority,
            "source_type": result.source_type,
            "rules_hash": result.rules_hash,
            "confidence": result.confidence,
            "notes": list(result.notes),
            "provider": result.provider,
        }

    def _canonical_from_dict(self, payload: dict[str, Any], *, provider: str) -> CanonicalClaimResult:
        return CanonicalClaimResult(
            canonical_claim_id=str(payload.get("canonical_claim_id", "")),
            subject=str(payload.get("subject", "")),
            comparator=str(payload.get("comparator", "unknown")),
            threshold=str(payload.get("threshold", "")),
            time_scope=str(payload.get("time_scope", "")),
            resolution_authority=str(payload.get("resolution_authority", "")),
            source_type=str(payload.get("source_type", "missing")),
            rules_hash=str(payload.get("rules_hash", "")),
            confidence=self._clamp_unit(payload.get("confidence", 0.0)),
            notes=self._tupleize(payload.get("notes", ())),
            provider=provider,
        )

    def _ambiguity_to_dict(self, result: ResolutionAmbiguityResult) -> dict[str, Any]:
        return {
            "risk_score": result.risk_score,
            "risk_level": result.risk_level,
            "flags": list(result.flags),
            "blocked": result.blocked,
            "source_type": result.source_type,
            "rules_hash": result.rules_hash,
            "notes": list(result.notes),
            "provider": result.provider,
        }

    def _ambiguity_from_dict(self, payload: dict[str, Any], *, provider: str) -> ResolutionAmbiguityResult:
        return ResolutionAmbiguityResult(
            risk_score=self._clamp_unit(payload.get("risk_score", 0.0)),
            risk_level=str(payload.get("risk_level", "low")),
            flags=self._tupleize(payload.get("flags", ())),
            blocked=self._to_bool(payload.get("blocked", False)),
            source_type=str(payload.get("source_type", "missing")),
            rules_hash=str(payload.get("rules_hash", "")),
            notes=self._tupleize(payload.get("notes", ())),
            provider=provider,
        )

    def _relation_to_dict(self, result: ClaimRelationResult) -> dict[str, Any]:
        return {
            "relation_type": result.relation_type,
            "confidence": result.confidence,
            "reasons": list(result.reasons),
            "provider": result.provider,
        }

    def _relation_from_dict(self, payload: dict[str, Any], *, provider: str) -> ClaimRelationResult:
        return ClaimRelationResult(
            relation_type=str(payload.get("relation_type", "unrelated")),
            confidence=self._clamp_unit(payload.get("confidence", 0.0)),
            reasons=self._tupleize(payload.get("reasons", ())),
            provider=provider,
        )

    def _get_value(self, raw: Any, key: str, default: Any) -> Any:
        if isinstance(raw, dict):
            return raw.get(key, default)
        return getattr(raw, key, default)

    def _tupleize(self, raw: Any) -> tuple[str, ...]:
        if isinstance(raw, str):
            tokens = [token.strip() for token in raw.split(",") if token.strip()]
            return tuple(tokens)
        if isinstance(raw, (list, tuple, set)):
            return tuple(str(token).strip() for token in raw if str(token).strip())
        return ()

    def _normalize_text(self, value: Any) -> str:
        return str(value or "").strip().lower()

    def _extract_comparator(self, text: str) -> str:
        for name, pattern in _COMPARATOR_PATTERNS:
            if pattern.search(text):
                return name
        return "unknown"

    def _extract_threshold(self, text: str) -> str:
        match = _THRESHOLD_PATTERN.search(text)
        return match.group(0) if match else ""

    def _clamp_unit(self, value: Any) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return 0.0
        if parsed != parsed or parsed < 0:
            return 0.0
        if parsed > 1:
            return 1.0
        return parsed

    def _to_bool(self, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def annotate_feature_semantics(
    features: list[MarketFeature],
    pipeline: DSPySemanticPipeline | None,
) -> list[MarketFeature]:
    if pipeline is None:
        return list(features)

    annotated: list[MarketFeature] = []
    for feature in features:
        canonical = pipeline.canonicalize_claim(
            question=feature.question,
            rules_text=feature.rules_text,
            resolution_source=feature.resolution_source,
            end_date=feature.end_date,
            rules_hash=feature.rules_hash,
        )
        ambiguity = pipeline.assess_resolution_ambiguity(
            question=feature.question,
            rules_text=feature.rules_text,
            resolution_source=feature.resolution_source,
            end_date=feature.end_date,
            rules_hash=feature.rules_hash,
        )
        annotated.append(
            replace(
                feature,
                semantic_claim_id=canonical.canonical_claim_id,
                semantic_claim_subject=canonical.subject,
                semantic_claim_comparator=canonical.comparator,
                semantic_claim_threshold=canonical.threshold,
                semantic_claim_time_scope=canonical.time_scope,
                semantic_claim_resolution_authority=canonical.resolution_authority,
                semantic_claim_confidence=canonical.confidence,
                semantic_claim_provider=canonical.provider,
                semantic_ambiguity_score=ambiguity.risk_score,
                semantic_ambiguity_level=ambiguity.risk_level,
                semantic_ambiguity_flags=ambiguity.flags,
                semantic_ambiguity_blocked=ambiguity.blocked,
                semantic_ambiguity_provider=ambiguity.provider,
            )
        )
    return annotated
