from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isclose
from typing import Any

from src.venues.models import NormalizedOutcomeMarket


class EquivalenceClass(str, Enum):
    EXACT = "EXACT"
    SOURCE_MISMATCH = "SOURCE_MISMATCH"
    TIME_MISMATCH = "TIME_MISMATCH"
    THRESHOLD_MISMATCH = "THRESHOLD_MISMATCH"
    AMBIGUOUS_RULES = "AMBIGUOUS_RULES"
    NEAR_EQUIVALENT = "NEAR_EQUIVALENT"
    NO_MATCH = "NO_MATCH"


@dataclass(slots=True, frozen=True)
class VenueEquivalenceResult:
    left: NormalizedOutcomeMarket
    right: NormalizedOutcomeMarket
    match_class: EquivalenceClass
    reasons: tuple[str, ...]
    cross_venue_trade_allowed: bool = False
    advisory_only: bool = True
    not_for_runtime_policy: bool = True

    def to_artifact_dict(self) -> dict[str, Any]:
        strict_fields = _strict_settlement_fields(self.reasons)
        return {
            "advisory_only": self.advisory_only,
            "not_for_runtime_policy": self.not_for_runtime_policy,
            "cross_venue_trade_allowed": self.cross_venue_trade_allowed,
            "match_class": self.match_class.value,
            "exact_settlement_match": self.match_class is EquivalenceClass.EXACT,
            "strict_settlement_match_required": True,
            "title_similarity_match_used": False,
            "reasons": list(self.reasons),
            "strict_settlement_fields": strict_fields,
            "left": _row_identity(self.left),
            "right": _row_identity(self.right),
        }


def classify_venue_equivalence(
    left: NormalizedOutcomeMarket,
    right: NormalizedOutcomeMarket,
) -> VenueEquivalenceResult:
    """Classify cross-venue settlement equivalence for advisory reporting only.

    This is deliberately fail-closed: only strict equality across settlement source,
    rules evidence, economic terms, and executable book evidence can produce EXACT.
    The result is not a signal and is not runtime-policy input.
    """

    if left.contract_key.venue == right.contract_key.venue:
        return _result(left, right, EquivalenceClass.NO_MATCH, ("same_venue_pair",))

    reasons: list[str] = []
    left_key = left.contract_key
    right_key = right.contract_key

    if _blank(left_key.underlying) or _blank(right_key.underlying):
        reasons.append("missing_underlying")
    elif _norm(left_key.underlying) != _norm(right_key.underlying):
        reasons.append("underlying_mismatch")

    if _blank(left_key.contract_class) or _blank(right_key.contract_class):
        reasons.append("missing_contract_class")
    elif _norm_contract_class(left_key.contract_class) != _norm_contract_class(right_key.contract_class):
        reasons.append("contract_class_mismatch")

    if left_key.expiry_ts_utc is None or right_key.expiry_ts_utc is None:
        reasons.append("missing_expiry")
    elif int(left_key.expiry_ts_utc) != int(right_key.expiry_ts_utc):
        reasons.append("expiry_mismatch")

    if left_key.target_price is None or right_key.target_price is None:
        reasons.append("missing_target_price")
    elif not isclose(float(left_key.target_price), float(right_key.target_price), rel_tol=0.0, abs_tol=1e-9):
        reasons.append("target_price_mismatch")

    if _blank(left_key.settlement_source) or _blank(right_key.settlement_source):
        reasons.append("missing_settlement_source")
    elif _norm(left_key.settlement_source) != _norm(right_key.settlement_source):
        reasons.append("settlement_source_mismatch")

    left_side = _canonical_side(left_key.side)
    right_side = _canonical_side(right_key.side)
    if left_side is None or right_side is None:
        reasons.append("side_polarity_unknown")
    elif left_side != right_side:
        reasons.append("side_polarity_mismatch")

    if _blank(left.rules_text) or _blank(right.rules_text) or _blank(left.rules_source) or _blank(right.rules_source):
        reasons.append("missing_rules_evidence")

    if not left.executable_evidence or not right.executable_evidence:
        reasons.append("missing_executable_evidence")

    match_class = _class_from_reasons(reasons)
    if match_class is EquivalenceClass.EXACT:
        reasons_tuple = ("exact_settlement_equivalence",)
    else:
        reasons_tuple = tuple(dict.fromkeys(reasons)) or ("no_exact_match",)
    return _result(left, right, match_class, reasons_tuple)


def _result(
    left: NormalizedOutcomeMarket,
    right: NormalizedOutcomeMarket,
    match_class: EquivalenceClass,
    reasons: tuple[str, ...],
) -> VenueEquivalenceResult:
    return VenueEquivalenceResult(
        left=left,
        right=right,
        match_class=match_class,
        reasons=reasons,
        cross_venue_trade_allowed=match_class is EquivalenceClass.EXACT,
    )


def _class_from_reasons(reasons: list[str]) -> EquivalenceClass:
    if not reasons:
        return EquivalenceClass.EXACT
    reason_set = set(reasons)
    if "settlement_source_mismatch" in reason_set or "missing_settlement_source" in reason_set:
        return EquivalenceClass.SOURCE_MISMATCH
    if "side_polarity_unknown" in reason_set or "side_polarity_mismatch" in reason_set:
        return EquivalenceClass.NO_MATCH
    if "expiry_mismatch" in reason_set or "missing_expiry" in reason_set:
        return EquivalenceClass.TIME_MISMATCH
    if "target_price_mismatch" in reason_set or "missing_target_price" in reason_set:
        return EquivalenceClass.THRESHOLD_MISMATCH
    if "missing_rules_evidence" in reason_set or "rules_evidence_mismatch" in reason_set:
        return EquivalenceClass.AMBIGUOUS_RULES
    if "missing_executable_evidence" in reason_set:
        return EquivalenceClass.NEAR_EQUIVALENT
    return EquivalenceClass.NO_MATCH


def _row_identity(row: NormalizedOutcomeMarket) -> dict[str, Any]:
    key = row.contract_key
    return {
        "venue": key.venue,
        "venue_market_id": key.venue_market_id,
        "venue_token_id": key.venue_token_id,
        "asset_id": key.asset_id,
        "normalized_event_id": key.normalized_event_id,
        "side": key.side,
        "canonical_side": _canonical_side(key.side),
        "underlying": key.underlying,
        "expiry_ts_utc": key.expiry_ts_utc,
        "target_price": key.target_price,
        "settlement_source": key.settlement_source,
        "contract_class": key.contract_class,
        "rules_source": row.rules_source,
        "executable_evidence": row.executable_evidence,
    }


def _strict_settlement_fields(reasons: tuple[str, ...]) -> dict[str, bool]:
    reason_set = set(reasons)
    if "exact_settlement_equivalence" in reason_set:
        return {
            "underlying": True,
            "contract_class": True,
            "expiry": True,
            "target_price": True,
            "settlement_source": True,
            "side_polarity": True,
            "rules_evidence": True,
            "executable_evidence": True,
        }
    return {
        "underlying": not bool({"missing_underlying", "underlying_mismatch"} & reason_set),
        "contract_class": not bool({"missing_contract_class", "contract_class_mismatch"} & reason_set),
        "expiry": not bool({"missing_expiry", "expiry_mismatch"} & reason_set),
        "target_price": not bool({"missing_target_price", "target_price_mismatch"} & reason_set),
        "settlement_source": not bool(
            {"missing_settlement_source", "settlement_source_mismatch"} & reason_set
        ),
        "side_polarity": not bool({"side_polarity_unknown", "side_polarity_mismatch"} & reason_set),
        "rules_evidence": not bool({"missing_rules_evidence"} & reason_set),
        "executable_evidence": "missing_executable_evidence" not in reason_set,
    }


def _blank(value: object) -> bool:
    return value is None or str(value).strip() == ""


def _norm(value: object) -> str:
    return " ".join(str(value).strip().casefold().split())


def _canonical_side(value: object) -> str | None:
    normalized = _norm(value)
    yes_aliases = {"yes", "y", "true", "1", "side_0", "outcome_0", "long", "above", "over"}
    no_aliases = {"no", "n", "false", "0", "side_1", "outcome_1", "short", "below", "under"}
    if normalized in yes_aliases:
        return "yes"
    if normalized in no_aliases:
        return "no"
    return None


def _norm_contract_class(value: object) -> str:
    normalized = _norm(value)
    aliases = {
        "binary_outcome": "pricebinary",
        "price_binary": "pricebinary",
        "pricebinary": "pricebinary",
    }
    return aliases.get(normalized, normalized)
