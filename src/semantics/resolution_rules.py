from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

_UTC_PATTERN = re.compile(r"\b(?:UTC|Z|GMT)\b", re.IGNORECASE)
_ET_PATTERN = re.compile(r"\b(?:ET|EST|EDT|Eastern Time)\b", re.IGNORECASE)
_OFFICIAL_SOURCE_PATTERN = re.compile(
    r"\b(?:coinbase|binance|kraken|bureau|department|commission|bls|fed|federal reserve|noaa|nhc|github|sec|fec|cftc|court|secretary of state)\b",
    re.IGNORECASE,
)
_PLATFORM_SOURCE_PATTERN = re.compile(r"\b(?:polymarket|uma|hyperliquid|kalshi)\b", re.IGNORECASE)
_MEDIA_SOURCE_PATTERN = re.compile(r"\b(?:reporting|reported|news|article|media|press)\b", re.IGNORECASE)
_CREDIBLE_REPORTING_PATTERN = re.compile(r"\bcredible reporting\b", re.IGNORECASE)
_PRICE_OBSERVATION_PATTERN = re.compile(r"(?:\b(?:price|spot|mark|oracle|btc|eth|hype|usd)\b|\$)", re.IGNORECASE)
_ANNOUNCE_PATTERN = re.compile(r"\b(?:announce|announced|announcement)\b", re.IGNORECASE)
_LAUNCH_PATTERN = re.compile(r"\b(?:launch|launched|available|availability)\b", re.IGNORECASE)
_CONFIRM_PATTERN = re.compile(r"\b(?:confirm|confirmed|certified|certify)\b", re.IGNORECASE)

_OPERATOR_PATTERNS: tuple[tuple[str, str, str], ...] = (
    ("gte", "inclusive", r"\b(?:at least|at or above|greater than or equal to|no less than)\b"),
    ("lte", "inclusive", r"\b(?:at most|at or below|less than or equal to|no more than)\b"),
    ("gt", "strict", r"\b(?:strictly greater than|greater than|above|exceeds?|more than)\b"),
    ("lt", "strict", r"\b(?:strictly less than|less than|below|under|fewer than)\b"),
    ("eq", "exact", r"\b(?:equals?|exactly|equal to)\b"),
)
_AMBIGUOUS_BOUNDARY_PATTERN = re.compile(r"\b(?:reach(?:es|ed)?|hit(?:s)?|touch(?:es|ed)?|around|about|approximately|near)\b", re.IGNORECASE)


def parse_resolution_rules(row: Mapping[str, Any]) -> dict[str, Any]:
    candidate_key = _text(row.get("candidate_key"))
    market_id = _text(row.get("market_id"))
    rules_text = _text(row.get("rules_text"))
    resolution_source = _text(row.get("resolution_source"))
    end_date = _text(row.get("end_date"))
    combined = "\n".join(part for part in (rules_text, resolution_source, end_date) if part)

    source_type = _classify_source(resolution_source=resolution_source, rules_text=rules_text)
    named_source_missing = not bool(resolution_source)
    operator, boundary_condition = _extract_operator_and_boundary(combined)
    deadline_timezone = _extract_timezone(combined)
    verb_semantics = _extract_verb_semantics(combined)

    blockers: list[str] = []
    if not candidate_key or not market_id:
        blockers.append("missing_candidate_identity")
    if source_type == "missing" or named_source_missing:
        blockers.append("source_missing")
    if _public_source_classification(source_type, named_source_missing=named_source_missing) == "public_source_class_unverified":
        blockers.append("source_class_unverified")
    if _CREDIBLE_REPORTING_PATTERN.search(combined) and source_type != "official":
        blockers.append("credible_reporting_source_unclassified")
    if not end_date and not re.search(r"\b\d{4}-\d{2}-\d{2}\b", combined):
        blockers.append("deadline_missing")
    if not deadline_timezone:
        blockers.append("deadline_timezone_missing")
    if operator == "unknown" or boundary_condition == "ambiguous":
        blockers.append("boundary_condition_ambiguous")
    if not verb_semantics:
        blockers.append("verb_semantics_missing")

    unique_blockers = _unique(blockers)
    status = "blocked" if unique_blockers else "ready"
    return {
        "status": status,
        "candidate_key": candidate_key,
        "market_id": market_id,
        "source_type": source_type,
        "public_source_classification": _public_source_classification(source_type, named_source_missing=named_source_missing),
        "deadline": end_date,
        "deadline_timezone": deadline_timezone,
        "deadline_ambiguity": not bool(deadline_timezone),
        "operator": operator,
        "boundary_condition": boundary_condition,
        "verb_semantics": verb_semantics,
        "resolution_risk_blockers": list(unique_blockers),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def build_resolution_rules_artifact(*, cycle_id: int, rule_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    parsed_rows = [parse_resolution_rules(row) for row in rule_rows]
    ready_rows = [row for row in parsed_rows if row.get("status") == "ready"]
    blocked_rows = [row for row in parsed_rows if row.get("status") == "blocked"]
    blocker_counts: Counter[str] = Counter()
    for row in blocked_rows:
        blockers = row.get("resolution_risk_blockers", ())
        if isinstance(blockers, Sequence) and not isinstance(blockers, (str, bytes, bytearray)):
            blocker_counts.update(str(blocker) for blocker in blockers)
    return {
        "schema_version": 1,
        "artifact_type": "resolution_rules",
        "cycle_id": int(cycle_id),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "row_count": len(parsed_rows),
        "ready_count": len(ready_rows),
        "blocked_count": len(blocked_rows),
        "blocker_counts": _sorted_counts(blocker_counts),
        "ready_rows": ready_rows,
        "blocked_rows": blocked_rows,
    }


def _classify_source(*, resolution_source: str, rules_text: str) -> str:
    del rules_text
    if not resolution_source.strip():
        return "missing"
    if _OFFICIAL_SOURCE_PATTERN.search(resolution_source):
        return "official"
    if _PLATFORM_SOURCE_PATTERN.search(resolution_source):
        return "platform"
    if _MEDIA_SOURCE_PATTERN.search(resolution_source):
        return "media_or_other"
    return "media_or_other"


def _public_source_classification(source_type: str, *, named_source_missing: bool = False) -> str:
    if named_source_missing:
        return "missing_public_source"
    if source_type == "official":
        return "named_public_official_source"
    if source_type == "platform":
        return "named_public_platform_source"
    if source_type == "media_or_other":
        return "public_source_class_unverified"
    return "missing_public_source"


def _extract_operator_and_boundary(text: str) -> tuple[str, str]:
    matched: list[tuple[str, str]] = []
    for operator, boundary, pattern in _OPERATOR_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            matched.append((operator, boundary))
    if len(matched) == 1:
        return matched[0]
    if not matched and _AMBIGUOUS_BOUNDARY_PATTERN.search(text):
        return "unknown", "ambiguous"
    if len(matched) > 1:
        return "unknown", "ambiguous"
    return "unknown", "ambiguous"


def _extract_timezone(text: str) -> str:
    if _UTC_PATTERN.search(text):
        return "UTC"
    if _ET_PATTERN.search(text):
        return "ET"
    return ""


def _extract_verb_semantics(text: str) -> list[str]:
    semantics: list[str] = []
    if _PRICE_OBSERVATION_PATTERN.search(text):
        semantics.append("price_observation")
    if _ANNOUNCE_PATTERN.search(text):
        semantics.append("announcement")
    if _LAUNCH_PATTERN.search(text):
        semantics.append("launch_or_availability")
    if _CONFIRM_PATTERN.search(text):
        semantics.append("confirmation")
    return semantics


def _text(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def _unique(values: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    unique: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return tuple(unique)


def _sorted_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}
