from __future__ import annotations

import calendar
import re
from collections import defaultdict
from dataclasses import dataclass, replace

from src.signals.features import MarketFeature

_ACTION_GROUP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("win", re.compile(r"\b(win|wins|won|victory|victorious|elected|re-elected|reelected)\b")),
    ("nominate", re.compile(r"\b(nominate|nominates|nominee|nomination|nominated)\b")),
    ("leave", re.compile(r"\b(resign|resigns|resigned|resignation|withdraw|withdraws|withdrew|step down|steps down|leave office|removed|ousted)\b")),
    ("cut", re.compile(r"\b(cut|cuts|lower|lowers|reduce|reduces|reduced)\b")),
    ("hold", re.compile(r"\b(hold|holds|held|unchanged|maintain|maintains|maintained)\b")),
    ("hike", re.compile(r"\b(hike|hikes|raise|raises|raised|increase|increases|increased)\b")),
    ("approve", re.compile(r"\b(approve|approves|approved|pass|passes|passed|enact|enacts|enacted|signed)\b")),
)

_COMPARATOR_GROUP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("gte", re.compile(r"\b(at least|no less than|not below)\b")),
    ("gt", re.compile(r"\b(above|over|exceed|exceeds|greater than|more than)\b")),
    ("lte", re.compile(r"\b(at most|no more than|not above)\b")),
    ("lt", re.compile(r"\b(below|under|less than|fewer than)\b")),
)

_CONTEXT_MONTH_PATTERN = re.compile(
    r"\b(in|by|before|after|during|through|until|on)\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\b"
)
_CONTEXT_MONTH_DAY_PATTERN = re.compile(
    r"\b(in|by|before|after|during|through|until|on)\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?\b"
)
_MONTH_YEAR_PATTERN = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+((?:19|20)\d{2})\b"
)
_MONTH_DAY_YEAR_PATTERN = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+\d{1,2}(?:st|nd|rd|th)?(?:,)?\s+((?:19|20)\d{2})\b"
)
_MONTH_TO_NUMBER = {
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
}
_YEAR_PATTERN = re.compile(r"\b(?:19|20)\d{2}\b")
_TIME_PATTERN = re.compile(r"\b\d{1,2}:\d{2}(?:\s*(?:am|pm))?\b")
_NUMBER_PATTERN = re.compile(r"(?<!\w)[+-]?\d[\d,]*(?:\.\d+)?%?\b")
_BY_MONTH_YEAR_PATTERN = re.compile(
    r"\bby\s+(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+((?:19|20)\d{2})\b"
)
_BEFORE_MONTH_FIRST_PATTERN = re.compile(
    r"\bbefore\s+(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\s+1(?:st)?(?:,)?\s+((?:19|20)\d{2})\b"
)
_CONFLICTING_ACTION_GROUPS: dict[str, set[str]] = {
    "win": {"leave"},
    "nominate": {"leave"},
    "leave": {"win", "nominate", "approve"},
    "cut": {"hold", "hike"},
    "hold": {"cut", "hike"},
    "hike": {"cut", "hold"},
    "approve": {"leave"},
}

_DEADLINE_OPERATOR_FAMILY = frozenset({"by", "before", "until", "through"})
_INSTANT_OPERATOR_FAMILY = frozenset({"in", "on", "during"})
_AFTER_OPERATOR_FAMILY = frozenset({"after"})
_RELATION_MONITOR_FAMILY = {
    "exact_equivalent": "structural_exact_equivalent_monitor",
    "near_equivalent": "structural_near_equivalent_monitor",
    "complementary_action": "structural_complementary_action_monitor",
    "timeframe_ladder": "structural_timeframe_ladder_monitor",
    "threshold_ladder": "structural_threshold_ladder_monitor",
    "comparator_split": "structural_comparator_split_monitor",
}
_RELATION_MONITOR_SIGNAL_BASE = {
    "exact_equivalent": 0.74,
    "near_equivalent": 0.68,
    "complementary_action": 0.74,
    "timeframe_ladder": 0.71,
    "threshold_ladder": 0.69,
    "comparator_split": 0.67,
}


@dataclass(slots=True, frozen=True)
class StructuralRelationContext:
    claim_relation_count: int
    claim_relation_peer_market_ids: tuple[str, ...]
    claim_relation_types: tuple[str, ...]


@dataclass(slots=True, frozen=True)
class _ClaimSignature:
    actions: frozenset[str]
    comparators: frozenset[str]
    months: frozenset[int]
    years: frozenset[int]
    operator_months: frozenset[tuple[str, int]]
    operator_month_days: frozenset[tuple[str, int, int]]
    deadlines: frozenset[tuple[int, int]]
    numeric_thresholds: frozenset[str]



def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default



def _normalize_text(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())



def _collect_groups(text: str, patterns: tuple[tuple[str, re.Pattern[str]], ...]) -> set[str]:
    return {name for name, pattern in patterns if pattern.search(text)}



def _extract_months(text: str) -> set[int]:
    matches = list(_MONTH_YEAR_PATTERN.findall(text)) + list(_MONTH_DAY_YEAR_PATTERN.findall(text))
    contextual = _CONTEXT_MONTH_PATTERN.findall(text)
    contextual_days = _CONTEXT_MONTH_DAY_PATTERN.findall(text)
    months = {_MONTH_TO_NUMBER[month] for month, _ in matches}
    months.update(_MONTH_TO_NUMBER[month] for _, month in contextual)
    months.update(_MONTH_TO_NUMBER[month] for _, month, _ in contextual_days)
    return months



def _extract_operator_month_markers(text: str) -> set[tuple[str, int]]:
    markers = {(operator, _MONTH_TO_NUMBER[month]) for operator, month in _CONTEXT_MONTH_PATTERN.findall(text)}
    markers.update((operator, _MONTH_TO_NUMBER[month]) for operator, month, _ in _CONTEXT_MONTH_DAY_PATTERN.findall(text))
    return markers



def _extract_operator_month_day_markers(text: str) -> set[tuple[str, int, int]]:
    return {
        (operator, _MONTH_TO_NUMBER[month], int(day))
        for operator, month, day in _CONTEXT_MONTH_DAY_PATTERN.findall(text)
    }



def _extract_years(text: str) -> set[int]:
    years = {int(year) for _, year in _MONTH_YEAR_PATTERN.findall(text)}
    years.update(int(year) for _, year in _MONTH_DAY_YEAR_PATTERN.findall(text))
    if years:
        return years
    return {int(match) for match in _YEAR_PATTERN.findall(text)}



def _strip_date_expressions(text: str) -> str:
    without_times = _TIME_PATTERN.sub(" ", text)
    without_contextual_month_day = _CONTEXT_MONTH_DAY_PATTERN.sub(" ", without_times)
    without_month_day_year = _MONTH_DAY_YEAR_PATTERN.sub(" ", without_contextual_month_day)
    return _MONTH_YEAR_PATTERN.sub(" ", without_month_day_year)



def _extract_equivalent_month_deadlines(text: str) -> set[tuple[int, int]]:
    deadlines: set[tuple[int, int]] = set()
    for month, year in _BY_MONTH_YEAR_PATTERN.findall(text):
        deadlines.add((_MONTH_TO_NUMBER[month], int(year)))
    for month, year_text in _BEFORE_MONTH_FIRST_PATTERN.findall(text):
        month_number = _MONTH_TO_NUMBER[month]
        year = int(year_text)
        if month_number == 1:
            deadlines.add((12, year - 1))
        else:
            deadlines.add((month_number - 1, year))
    return deadlines



def _extract_numeric_thresholds(text: str) -> set[str]:
    values: set[str] = set()
    stripped = _strip_date_expressions(text)
    for raw in _NUMBER_PATTERN.findall(stripped):
        token = raw.rstrip("%").replace(",", "")
        if _YEAR_PATTERN.fullmatch(token):
            continue
        try:
            values.add(f"{float(token):g}")
        except ValueError:
            continue
    return values



def _relation_source_text(feature: MarketFeature) -> str:
    normalized_question = _normalize_text(feature.question)
    if normalized_question:
        return normalized_question
    return _normalize_text(feature.rules_text)



def _build_claim_signature(text: str) -> _ClaimSignature:
    normalized_text = _normalize_text(text)
    return _ClaimSignature(
        actions=frozenset(_collect_groups(normalized_text, _ACTION_GROUP_PATTERNS)),
        comparators=frozenset(_collect_groups(normalized_text, _COMPARATOR_GROUP_PATTERNS)),
        months=frozenset(_extract_months(normalized_text)),
        years=frozenset(_extract_years(normalized_text)),
        operator_months=frozenset(_extract_operator_month_markers(normalized_text)),
        operator_month_days=frozenset(_extract_operator_month_day_markers(normalized_text)),
        deadlines=frozenset(_extract_equivalent_month_deadlines(normalized_text)),
        numeric_thresholds=frozenset(_extract_numeric_thresholds(normalized_text)),
    )



def _actions_conflict(left: _ClaimSignature, right: _ClaimSignature) -> bool:
    return any(
        other in _CONFLICTING_ACTION_GROUPS.get(action, set())
        for action in left.actions
        for other in right.actions
        if action != other
    )



def _has_temporal_scope(signature: _ClaimSignature) -> bool:
    return bool(
        signature.operator_month_days
        or signature.deadlines
        or signature.operator_months
        or signature.months
        or signature.years
    )



def _temporal_operators(signature: _ClaimSignature) -> frozenset[str]:
    operators = {operator for operator, _ in signature.operator_months}
    operators.update(operator for operator, _, _ in signature.operator_month_days)
    return frozenset(operators)



def _temporal_operator_family(signature: _ClaimSignature) -> str:
    operators = _temporal_operators(signature)
    if not operators:
        return "plain"
    if operators <= _DEADLINE_OPERATOR_FAMILY:
        return "deadline"
    if operators <= _INSTANT_OPERATOR_FAMILY:
        return "instant"
    if operators <= _AFTER_OPERATOR_FAMILY:
        return "after"
    return "mixed"



def _supports_timeframe_ladder(left: _ClaimSignature, right: _ClaimSignature) -> bool:
    if not (_has_temporal_scope(left) and _has_temporal_scope(right)):
        return False
    left_family = _temporal_operator_family(left)
    right_family = _temporal_operator_family(right)
    return left_family == right_family and left_family != "mixed"



def _same_temporal_scope(left: _ClaimSignature, right: _ClaimSignature) -> bool:
    if left.deadlines and right.deadlines and left.deadlines == right.deadlines:
        return True
    if left.operator_month_days or right.operator_month_days:
        return bool(left.operator_month_days and right.operator_month_days and left.operator_month_days == right.operator_month_days)
    if left.deadlines or right.deadlines:
        return bool(left.deadlines and right.deadlines and left.deadlines == right.deadlines)
    if left.operator_months or right.operator_months:
        return bool(left.operator_months and right.operator_months and left.operator_months == right.operator_months)
    if left.months or right.months:
        if not left.months or not right.months or left.months != right.months:
            return False
        if left.years and right.years and left.years != right.years:
            return False
        return True
    if left.years or right.years:
        return bool(left.years and right.years and left.years == right.years)
    return True



def _same_numeric_scope(left: _ClaimSignature, right: _ClaimSignature) -> bool:
    if left.comparators or right.comparators:
        if not left.comparators or not right.comparators or left.comparators != right.comparators:
            return False
    if left.numeric_thresholds or right.numeric_thresholds:
        if not left.numeric_thresholds or not right.numeric_thresholds or left.numeric_thresholds != right.numeric_thresholds:
            return False
    return True



def _classify_relation_pair(left_signature: _ClaimSignature, right_signature: _ClaimSignature) -> tuple[str, ...]:
    relation_types: set[str] = set()
    shared_actions = bool(left_signature.actions & right_signature.actions)
    same_temporal_scope = _same_temporal_scope(left_signature, right_signature)
    same_numeric_scope = _same_numeric_scope(left_signature, right_signature)

    if _actions_conflict(left_signature, right_signature) and same_temporal_scope and same_numeric_scope:
        relation_types.add("complementary_action")
    if (
        shared_actions
        and _supports_timeframe_ladder(left_signature, right_signature)
        and not same_temporal_scope
        and same_numeric_scope
    ):
        relation_types.add("timeframe_ladder")
    if (
        shared_actions
        and same_temporal_scope
        and left_signature.comparators
        and left_signature.comparators == right_signature.comparators
        and left_signature.numeric_thresholds
        and right_signature.numeric_thresholds
        and left_signature.numeric_thresholds != right_signature.numeric_thresholds
    ):
        relation_types.add("threshold_ladder")
    if (
        shared_actions
        and same_temporal_scope
        and left_signature.numeric_thresholds
        and left_signature.numeric_thresholds == right_signature.numeric_thresholds
        and left_signature.comparators
        and right_signature.comparators
        and left_signature.comparators != right_signature.comparators
    ):
        relation_types.add("comparator_split")
    return tuple(sorted(relation_types))



def _collect_relation_evidence(
    features: list[MarketFeature],
) -> tuple[
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, dict[str, set[str]]],
]:
    features_by_cluster: dict[str, list[MarketFeature]] = defaultdict(list)
    signatures_by_market = {
        feature.market_id: _build_claim_signature(_relation_source_text(feature))
        for feature in features
    }
    for feature in features:
        cluster_id = feature.claim_cluster_id.strip() or f"market:{feature.market_id}"
        features_by_cluster[cluster_id].append(feature)

    relation_types_by_market: dict[str, set[str]] = defaultdict(set)
    relation_peers_by_market: dict[str, set[str]] = defaultdict(set)
    relation_type_peers_by_market: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    for cluster_features in features_by_cluster.values():
        if len(cluster_features) < 2:
            continue
        for index, left_feature in enumerate(cluster_features):
            for right_feature in cluster_features[index + 1 :]:
                relation_types = _classify_relation_pair(
                    signatures_by_market[left_feature.market_id],
                    signatures_by_market[right_feature.market_id],
                )
                if not relation_types:
                    continue
                relation_types_by_market[left_feature.market_id].update(relation_types)
                relation_types_by_market[right_feature.market_id].update(relation_types)
                relation_peers_by_market[left_feature.market_id].add(right_feature.market_id)
                relation_peers_by_market[right_feature.market_id].add(left_feature.market_id)
                for relation_type in relation_types:
                    relation_type_peers_by_market[left_feature.market_id][relation_type].add(right_feature.market_id)
                    relation_type_peers_by_market[right_feature.market_id][relation_type].add(left_feature.market_id)
    return relation_types_by_market, relation_peers_by_market, relation_type_peers_by_market



def annotate_structural_relations(features: list[MarketFeature]) -> list[MarketFeature]:
    relation_types_by_market, relation_peers_by_market, _ = _collect_relation_evidence(features)
    annotated: list[MarketFeature] = []
    for feature in features:
        peer_market_ids = tuple(sorted(relation_peers_by_market.get(feature.market_id, set())))
        relation_types = tuple(sorted(relation_types_by_market.get(feature.market_id, set())))
        annotated.append(
            replace(
                feature,
                claim_relation_count=len(peer_market_ids),
                claim_relation_peer_market_ids=peer_market_ids,
                claim_relation_types=relation_types,
            )
        )
    return annotated



def _append_monitor_row(
    rows: list[dict[str, object]],
    *,
    feature: MarketFeature,
    relation_type: str,
    peer_ids: list[str],
) -> None:
    family = _RELATION_MONITOR_FAMILY.get(relation_type)
    if family is None or not peer_ids:
        return
    peer_bonus = min(0.08, 0.02 * max(0, len(peer_ids) - 1))
    signal_strength = min(0.95, _RELATION_MONITOR_SIGNAL_BASE.get(relation_type, 0.65) + peer_bonus)
    rows.append(
        {
            "id": f"{family}:{feature.market_id}",
            "family": family,
            "market_id": feature.market_id,
            "token_id": feature.token_id,
            "claim_cluster_id": feature.claim_cluster_id,
            "claim_graph_peer_count": feature.claim_graph_peer_count,
            "claim_graph_peer_market_ids": list(feature.claim_graph_peer_market_ids),
            "claim_graph_relation_types": list(feature.claim_graph_relation_types),
            "monitor_only": True,
            "claim_relation_type": relation_type,
            "claim_relation_peer_count": len(peer_ids),
            "claim_relation_peer_market_ids": list(peer_ids),
            "trade_side": "",
            "signal_strength": signal_strength,
            "reference_price": _safe_float(feature.reference_price, 0.0),
            "spread_bps": _safe_float(feature.spread_bps, 0.0),
            "liquidity_score": _safe_float(feature.liquidity_score, 0.0),
            "volume": _safe_float(feature.volume, 0.0),
            "rule": {
                "all": [
                    {"feature": "claim_relation_type", "op": "==", "value": relation_type},
                    {"feature": "monitor_only", "op": "==", "value": True},
                ]
            },
        }
    )



def generate_structural_monitor_rows(features: list[MarketFeature]) -> list[dict[str, object]]:
    relation_types_by_market, _, relation_type_peers_by_market = _collect_relation_evidence(features)
    rows: list[dict[str, object]] = []
    for feature in features:
        claim_graph_peer_ids = [str(market_id).strip() for market_id in feature.claim_graph_peer_market_ids if str(market_id).strip()]
        for relation_type in sorted({str(token).strip() for token in feature.claim_graph_relation_types if str(token).strip()}):
            _append_monitor_row(rows, feature=feature, relation_type=relation_type, peer_ids=claim_graph_peer_ids)

        relation_type_peers = relation_type_peers_by_market.get(feature.market_id, {})
        for relation_type in sorted(relation_types_by_market.get(feature.market_id, set())):
            peer_ids = sorted(relation_type_peers.get(relation_type, set()))
            _append_monitor_row(rows, feature=feature, relation_type=relation_type, peer_ids=peer_ids)

    rows.sort(key=lambda row: (str(row.get("family", "")), str(row.get("market_id", "")), str(row.get("id", ""))))
    return rows
