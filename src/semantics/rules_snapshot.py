from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


_CLARIFICATION_PATTERN = re.compile(r"\bclarif(?:y|ied|ication|ications)\b", re.IGNORECASE)
_REVISED_PATTERN = re.compile(r"\b(revised?|revision|corrected?|amended?|final)\b", re.IGNORECASE)
_LATE_SOURCE_PATTERN = re.compile(
    r"\b(official|certif(?:y|ied|ication)|published|release|reported by|declared by|court order|final vote)\b",
    re.IGNORECASE,
)
_PLATFORM_PATTERN = re.compile(r"\b(polymarket|uma|oracle)\b", re.IGNORECASE)
_OFFICIAL_PATTERN = re.compile(
    r"\b(official|bureau|department|commission|ministry|secretary of state|federal reserve|court|supreme court|election board|bls|sec|fec|cftc|gov)\b",
    re.IGNORECASE,
)


@dataclass(slots=True, frozen=True)
class RulesSnapshot:
    rules_hash: str
    rules_snapshot_ts: str
    source_type: str
    clarification_seen: bool
    revised_data_sensitive: bool
    late_resolution_source_exposure: bool


def _normalize_text(value: object) -> str:
    return str(value or "").strip()


def _infer_source_type(*, resolution_source: str, rules_text: str) -> str:
    combined = " \n".join(part for part in (resolution_source, rules_text) if part)
    if not combined.strip():
        return "missing"
    if _OFFICIAL_PATTERN.search(combined):
        return "official"
    if _PLATFORM_PATTERN.search(combined):
        return "platform"
    return "media_or_other"


def build_rules_snapshot(
    *,
    question: str = "",
    rules_text: str = "",
    resolution_source: str = "",
    end_date: str = "",
    snapshot_ts: str = "",
) -> RulesSnapshot:
    normalized_question = _normalize_text(question)
    normalized_rules = _normalize_text(rules_text)
    normalized_source = _normalize_text(resolution_source)
    normalized_end_date = _normalize_text(end_date)
    normalized_snapshot_ts = _normalize_text(snapshot_ts)

    digest = hashlib.sha256(
        "\n".join(
            (
                normalized_question,
                normalized_rules,
                normalized_source,
                normalized_end_date,
            )
        ).encode("utf-8")
    ).hexdigest()

    combined = " \n".join(part for part in (normalized_rules, normalized_source) if part)
    return RulesSnapshot(
        rules_hash=digest,
        rules_snapshot_ts=normalized_snapshot_ts,
        source_type=_infer_source_type(
            resolution_source=normalized_source,
            rules_text=normalized_rules,
        ),
        clarification_seen=bool(_CLARIFICATION_PATTERN.search(combined)),
        revised_data_sensitive=bool(_REVISED_PATTERN.search(combined)),
        late_resolution_source_exposure=bool(_LATE_SOURCE_PATTERN.search(combined)),
    )
