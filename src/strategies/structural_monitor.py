from __future__ import annotations

import calendar
from itertools import combinations
import math
import re
from collections import defaultdict
from dataclasses import dataclass, replace

from src.signals.features import MarketFeature
from src.strategies.structural_arb_monitor import (
    compare_structural_assessments,
    assess_structural_pair,
)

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
    "subset": "structural_subset_monitor",
    "superset": "structural_superset_monitor",
}
_RELATION_MONITOR_SIGNAL_BASE = {
    "exact_equivalent": 0.74,
    "near_equivalent": 0.68,
    "complementary_action": 0.74,
    "timeframe_ladder": 0.71,
    "threshold_ladder": 0.69,
    "comparator_split": 0.67,
    "subset": 0.72,
    "superset": 0.64,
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


@dataclass(slots=True, frozen=True)
class _StructuralOpportunityContext:
    gap_bps: float = 0.0
    gap_peer_market_ids: tuple[str, ...] = ()
    dislocation_case: str = ""
    dislocation_summary: str = ""
    opportunity_score: float = 0.0
    trade_template: str = ""
    anchor_market_ids: tuple[str, ...] = ()
    net_edge_bps: float = 0.0
    pair_id: str = ""
    leg_plan: tuple[dict[str, str], ...] = ()
    pair_notional_hint: float = 0.0
    pair_cost_floor_bps: float = 0.0
    pair_displayed_edge_bps: float = 0.0
    pair_effective_spread_bps: float = 0.0
    pair_slippage_reserve_bps: float = 0.0
    pair_fee_floor_bps: float = 0.0
    pair_target_notional: float = 0.0
    pair_executable_notional: float = 0.0
    pair_unfilled_notional: float = 0.0
    pair_fill_ratio: float = 0.0
    pair_partial_fill_status: str = ""
    pair_recommended_notional: float = 0.0
    pair_composition_mode: str = ""
    pair_composition_leg_count: int = 0
    pair_composition_market_ids: tuple[str, ...] = ()
    pair_search_leg_count: int = 0
    pair_search_market_ids: tuple[str, ...] = ()
    pair_excluded_market_ids: tuple[str, ...] = ()
    pair_selection_reason: str = ""
    pair_admissible_combination_count: int = 0
    pair_comparison_mode: str = ""
    pair_comparison_reference_market_ids: tuple[str, ...] = ()
    pair_comparison_reference_leg_count: int = 0
    pair_comparison_reference_partial_fill_status: str = ""
    pair_comparison_reference_viability_status: str = ""
    pair_comparison_reference_score: float = 0.0
    pair_comparison_reference_recommended_notional: float = 0.0
    pair_comparison_reference_recommended_edge_bps: float = 0.0
    pair_comparison_score_delta: float = 0.0
    pair_comparison_recommended_notional_delta: float = 0.0
    pair_comparison_recommended_edge_bps_delta: float = 0.0
    pair_comparison_degraded_market_ids: tuple[str, ...] = ()
    pair_comparison_reasons: tuple[str, ...] = ()
    pair_comparison_reference_stress_leg_market_ids: tuple[str, ...] = ()
    pair_comparison_reference_stress_driver_reasons: tuple[str, ...] = ()
    pair_depth_asymmetry_ratio: float = 0.0
    pair_resize_driver: str = ""
    pair_resize_driver_market_ids: tuple[str, ...] = ()
    pair_stress_leg_market_ids: tuple[str, ...] = ()
    pair_stress_driver_reasons: tuple[str, ...] = ()
    pair_capacity_bottleneck_market_ids: tuple[str, ...] = ()
    pair_depth_capacity_notional: float = 0.0
    pair_depth_utilization: float = 0.0
    pair_executable_edge_bps: float = 0.0
    pair_recommended_edge_bps: float = 0.0
    pair_viability_status: str = ""
    pair_viability_reasons: tuple[str, ...] = ()
    leg_fill_assumptions: tuple[dict[str, object], ...] = ()
    pair_fill_confidence: float = 0.0
    pair_simulated_edge_bps: float = 0.0



def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default



def _normalize_market_ids(market_ids: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted({str(token).strip() for token in market_ids if str(token).strip()}))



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



def _directional_subset_superset_types(
    left_signature: _ClaimSignature,
    right_signature: _ClaimSignature,
    *,
    include_threshold: bool,
    include_comparator: bool,
    include_timeframe: bool,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    votes: list[int] = []
    if include_threshold:
        votes.append(_compare_threshold_strictness(left_signature, right_signature))
    if include_comparator:
        votes.append(_compare_comparator_strictness(left_signature, right_signature))
    if include_timeframe:
        votes.append(_compare_timeframe_strictness(left_signature, right_signature))
    if not votes or any(vote == 0 for vote in votes) or any(vote != votes[0] for vote in votes[1:]):
        return (), ()
    if votes[0] == 1:
        return ("subset",), ("superset",)
    return ("superset",), ("subset",)



def _classify_relation_pair(
    left_signature: _ClaimSignature,
    right_signature: _ClaimSignature,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    left_relation_types: set[str] = set()
    right_relation_types: set[str] = set()
    shared_actions = bool(left_signature.actions & right_signature.actions)
    same_temporal_scope = _same_temporal_scope(left_signature, right_signature)
    same_numeric_scope = _same_numeric_scope(left_signature, right_signature)

    if _actions_conflict(left_signature, right_signature) and same_temporal_scope and same_numeric_scope:
        left_relation_types.add("complementary_action")
        right_relation_types.add("complementary_action")
    include_timeframe = (
        shared_actions
        and _supports_timeframe_ladder(left_signature, right_signature)
        and not same_temporal_scope
        and same_numeric_scope
    )
    if include_timeframe:
        left_relation_types.add("timeframe_ladder")
        right_relation_types.add("timeframe_ladder")
    include_threshold = (
        shared_actions
        and same_temporal_scope
        and left_signature.comparators
        and left_signature.comparators == right_signature.comparators
        and left_signature.numeric_thresholds
        and right_signature.numeric_thresholds
        and left_signature.numeric_thresholds != right_signature.numeric_thresholds
    )
    if include_threshold:
        left_relation_types.add("threshold_ladder")
        right_relation_types.add("threshold_ladder")
    include_comparator = (
        shared_actions
        and same_temporal_scope
        and left_signature.numeric_thresholds
        and left_signature.numeric_thresholds == right_signature.numeric_thresholds
        and left_signature.comparators
        and right_signature.comparators
        and left_signature.comparators != right_signature.comparators
    )
    if include_comparator:
        left_relation_types.add("comparator_split")
        right_relation_types.add("comparator_split")
    left_directional_types, right_directional_types = _directional_subset_superset_types(
        left_signature,
        right_signature,
        include_threshold=include_threshold,
        include_comparator=include_comparator,
        include_timeframe=include_timeframe,
    )
    left_relation_types.update(left_directional_types)
    right_relation_types.update(right_directional_types)
    return tuple(sorted(left_relation_types)), tuple(sorted(right_relation_types))



def _single_threshold(signature: _ClaimSignature) -> float | None:
    if len(signature.numeric_thresholds) != 1:
        return None
    try:
        return float(next(iter(signature.numeric_thresholds)))
    except ValueError:
        return None



def _single_comparator(signature: _ClaimSignature) -> str:
    if len(signature.comparators) != 1:
        return ""
    return next(iter(signature.comparators))



def _temporal_point(signature: _ClaimSignature) -> tuple[tuple[int, int, int] | None, str]:
    family = _temporal_operator_family(signature)
    if len(signature.deadlines) == 1:
        month, year = next(iter(signature.deadlines))
        return (year, month, calendar.monthrange(year, month)[1]), family
    if len(signature.operator_month_days) == 1:
        _, month, day = next(iter(signature.operator_month_days))
        year = next(iter(signature.years)) if len(signature.years) == 1 else 2000
        return (year, month, day), family
    if len(signature.operator_months) == 1:
        _, month = next(iter(signature.operator_months))
        year = next(iter(signature.years)) if len(signature.years) == 1 else 2000
        day = calendar.monthrange(year, month)[1] if family == "deadline" else 1
        return (year, month, day), family
    if len(signature.months) == 1:
        month = next(iter(signature.months))
        year = next(iter(signature.years)) if len(signature.years) == 1 else 2000
        day = calendar.monthrange(year, month)[1] if family == "deadline" else 1
        return (year, month, day), family
    return None, family



def _compare_threshold_strictness(left: _ClaimSignature, right: _ClaimSignature) -> int:
    left_threshold = _single_threshold(left)
    right_threshold = _single_threshold(right)
    comparator = _single_comparator(left)
    if left_threshold is None or right_threshold is None or comparator != _single_comparator(right):
        return 0
    if comparator in {"gt", "gte"}:
        if left_threshold > right_threshold:
            return 1
        if left_threshold < right_threshold:
            return -1
        return 0
    if comparator in {"lt", "lte"}:
        if left_threshold < right_threshold:
            return 1
        if left_threshold > right_threshold:
            return -1
        return 0
    return 0



def _compare_comparator_strictness(left: _ClaimSignature, right: _ClaimSignature) -> int:
    left_threshold = _single_threshold(left)
    right_threshold = _single_threshold(right)
    if left_threshold is None or right_threshold is None or left_threshold != right_threshold:
        return 0
    pair = (_single_comparator(left), _single_comparator(right))
    if pair in {("gt", "gte"), ("lt", "lte")}:
        return 1
    if pair in {("gte", "gt"), ("lte", "lt")}:
        return -1
    return 0



def _compare_timeframe_strictness(left: _ClaimSignature, right: _ClaimSignature) -> int:
    left_point, left_family = _temporal_point(left)
    right_point, right_family = _temporal_point(right)
    if left_point is None or right_point is None or left_family != right_family:
        return 0
    if left_family in {"deadline", "instant"}:
        if left_point < right_point:
            return 1
        if left_point > right_point:
            return -1
        return 0
    if left_family == "after":
        if left_point > right_point:
            return 1
        if left_point < right_point:
            return -1
        return 0
    return 0



def _score_from_executable_capacity(
    *,
    recommended_edge_bps: float,
    recommended_notional: float,
    target_notional: float,
) -> float:
    if recommended_edge_bps <= 0.0 or recommended_notional <= 0.0 or target_notional <= 0.0:
        return 0.0
    size_ratio = min(1.0, recommended_notional / target_notional)
    return round(min(0.99, (recommended_edge_bps / 1000.0) * size_ratio), 3)



def _build_structural_pair_id(template: str, anchor_market_ids: tuple[str, ...]) -> str:
    normalized_anchors = tuple(sorted(str(token).strip() for token in anchor_market_ids if str(token).strip()))
    if not template or len(normalized_anchors) < 2:
        return ""
    return f"structural_pair:{template}:{':'.join(normalized_anchors)}"



def _build_structural_leg_plan(template: str, anchor_market_ids: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    if template == "sell_rich_buy_cheap" or template == "sell_strict_buy_loose":
        if len(anchor_market_ids) < 2:
            return ()
        return (
            {"market_id": anchor_market_ids[0], "action": "sell", "role": "primary"},
            {"market_id": anchor_market_ids[1], "action": "buy", "role": "hedge"},
        )
    if template == "sell_complementary_bundle":
        normalized_anchors = tuple(sorted(str(token).strip() for token in anchor_market_ids if str(token).strip()))
        if len(normalized_anchors) < 2:
            return ()
        return tuple(
            {"market_id": market_id, "action": "sell", "role": "bundle_leg"}
            for market_id in normalized_anchors
        )
    return ()


def _composition_mode(
    trade_template: str,
    anchor_market_ids: tuple[str, ...],
    *,
    search_market_ids: tuple[str, ...] = (),
) -> str:
    normalized_search = _normalize_market_ids(search_market_ids) or anchor_market_ids
    if trade_template == "sell_complementary_bundle" and len(anchor_market_ids) > 2:
        if len(anchor_market_ids) < len(normalized_search):
            return "admissible_sub_bundle"
        return "generalized_bundle"
    if len(anchor_market_ids) >= 2:
        return "pair"
    return ""



def _selection_reason(
    trade_template: str,
    anchor_market_ids: tuple[str, ...],
    *,
    search_market_ids: tuple[str, ...] = (),
) -> str:
    normalized_search = _normalize_market_ids(search_market_ids) or anchor_market_ids
    if not anchor_market_ids:
        return ""
    if trade_template == "sell_complementary_bundle":
        if len(anchor_market_ids) < len(normalized_search):
            return "admissible_sub_basket"
        if len(anchor_market_ids) > 2:
            return "full_bundle"
    if len(anchor_market_ids) >= 2:
        return "pair_only"
    return ""



def _is_complementary_clique(
    market_ids: tuple[str, ...],
    relation_type_peers_by_market: dict[str, dict[str, set[str]]],
) -> bool:
    if len(market_ids) < 2:
        return False
    for left_id, right_id in combinations(market_ids, 2):
        if right_id not in relation_type_peers_by_market.get(left_id, {}).get("complementary_action", set()):
            return False
    return True



def _admissible_complementary_bundle_market_ids(
    *,
    feature_market_id: str,
    peer_ids: list[str],
    relation_type_peers_by_market: dict[str, dict[str, set[str]]],
) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]]:
    search_market_ids = _normalize_market_ids((feature_market_id, *peer_ids))
    if len(search_market_ids) < 2:
        return search_market_ids, ()
    other_market_ids = tuple(market_id for market_id in search_market_ids if market_id != feature_market_id)
    admissible: list[tuple[str, ...]] = []
    for subset_size in range(1, len(other_market_ids) + 1):
        for subset_market_ids in combinations(other_market_ids, subset_size):
            candidate_market_ids = _normalize_market_ids((feature_market_id, *subset_market_ids))
            if _is_complementary_clique(candidate_market_ids, relation_type_peers_by_market):
                admissible.append(candidate_market_ids)
    return search_market_ids, tuple(sorted(set(admissible), key=lambda market_ids: (len(market_ids), market_ids)))



def _candidate_score(arb: _StructuralOpportunityContext) -> float:
    return arb.opportunity_score

def _pair_assessment_context(
    *,
    arb: _StructuralOpportunityContext,
    anchor_market_ids: tuple[str, ...],
    trade_template: str,
    execution_cost_bps: float,
    search_market_ids: tuple[str, ...] = (),
    admissible_combination_count: int = 1,
) -> dict[str, object]:
    normalized_search_market_ids = _normalize_market_ids(search_market_ids) or anchor_market_ids
    normalized_anchor_market_ids = _normalize_market_ids(anchor_market_ids)
    actual_cost_bps = round(
        max(
            0.0,
            arb.pair_effective_spread_bps + arb.pair_slippage_reserve_bps + arb.pair_fee_floor_bps,
        ),
        3,
    )
    return {
        "pair_notional_hint": arb.pair_notional_hint,
        "pair_cost_floor_bps": actual_cost_bps if actual_cost_bps > 0.0 else execution_cost_bps,
        "pair_displayed_edge_bps": arb.pair_displayed_edge_bps,
        "pair_effective_spread_bps": arb.pair_effective_spread_bps,
        "pair_slippage_reserve_bps": arb.pair_slippage_reserve_bps,
        "pair_fee_floor_bps": arb.pair_fee_floor_bps,
        "pair_target_notional": arb.pair_target_notional,
        "pair_executable_notional": arb.pair_executable_notional,
        "pair_unfilled_notional": arb.pair_unfilled_notional,
        "pair_fill_ratio": arb.pair_fill_ratio,
        "pair_partial_fill_status": arb.pair_partial_fill_status,
        "pair_recommended_notional": arb.pair_recommended_notional,
        "pair_composition_mode": _composition_mode(
            trade_template,
            normalized_anchor_market_ids,
            search_market_ids=normalized_search_market_ids,
        ),
        "pair_composition_leg_count": len(normalized_anchor_market_ids),
        "pair_composition_market_ids": normalized_anchor_market_ids,
        "pair_search_leg_count": len(normalized_search_market_ids),
        "pair_search_market_ids": normalized_search_market_ids,
        "pair_excluded_market_ids": tuple(
            market_id for market_id in normalized_search_market_ids if market_id not in normalized_anchor_market_ids
        ),
        "pair_selection_reason": _selection_reason(
            trade_template,
            normalized_anchor_market_ids,
            search_market_ids=normalized_search_market_ids,
        ),
        "pair_admissible_combination_count": max(0, int(admissible_combination_count)),
        "pair_comparison_mode": arb.pair_comparison_mode,
        "pair_comparison_reference_market_ids": arb.pair_comparison_reference_market_ids,
        "pair_comparison_reference_leg_count": arb.pair_comparison_reference_leg_count,
        "pair_comparison_reference_partial_fill_status": arb.pair_comparison_reference_partial_fill_status,
        "pair_comparison_reference_viability_status": arb.pair_comparison_reference_viability_status,
        "pair_comparison_reference_score": arb.pair_comparison_reference_score,
        "pair_comparison_reference_recommended_notional": arb.pair_comparison_reference_recommended_notional,
        "pair_comparison_reference_recommended_edge_bps": arb.pair_comparison_reference_recommended_edge_bps,
        "pair_comparison_score_delta": arb.pair_comparison_score_delta,
        "pair_comparison_recommended_notional_delta": arb.pair_comparison_recommended_notional_delta,
        "pair_comparison_recommended_edge_bps_delta": arb.pair_comparison_recommended_edge_bps_delta,
        "pair_comparison_degraded_market_ids": arb.pair_comparison_degraded_market_ids,
        "pair_comparison_reasons": arb.pair_comparison_reasons,
        "pair_comparison_reference_stress_leg_market_ids": arb.pair_comparison_reference_stress_leg_market_ids,
        "pair_comparison_reference_stress_driver_reasons": arb.pair_comparison_reference_stress_driver_reasons,
        "pair_depth_asymmetry_ratio": arb.pair_depth_asymmetry_ratio,
        "pair_resize_driver": arb.pair_resize_driver,
        "pair_resize_driver_market_ids": arb.pair_resize_driver_market_ids,
        "pair_stress_leg_market_ids": arb.pair_stress_leg_market_ids,
        "pair_stress_driver_reasons": arb.pair_stress_driver_reasons,
        "pair_capacity_bottleneck_market_ids": arb.pair_capacity_bottleneck_market_ids,
        "pair_depth_capacity_notional": arb.pair_depth_capacity_notional,
        "pair_depth_utilization": arb.pair_depth_utilization,
        "pair_executable_edge_bps": arb.pair_executable_edge_bps,
        "pair_recommended_edge_bps": arb.pair_recommended_edge_bps,
        "pair_viability_status": arb.pair_viability_status,
        "pair_viability_reasons": arb.pair_viability_reasons,
        "leg_fill_assumptions": arb.leg_fill_assumptions,
        "pair_fill_confidence": arb.pair_fill_confidence,
        "pair_simulated_edge_bps": arb.pair_simulated_edge_bps,
    }



def _pair_notional_hint(template: str) -> float:
    return 2.0 if template else 0.0



def _assess_structural_arb(
    *,
    pair_id: str,
    trade_template: str,
    displayed_edge_bps: float,
    leg_plan: tuple[dict[str, str], ...],
    features_by_market: dict[str, MarketFeature],
) -> tuple[_StructuralOpportunityContext, object]:
    assessment = assess_structural_pair(
        pair_id=pair_id,
        trade_template=trade_template,
        displayed_edge_bps=displayed_edge_bps,
        leg_plan=leg_plan,
        features_by_market=features_by_market,
    )
    return (
        _StructuralOpportunityContext(
            pair_notional_hint=assessment.notional_hint,
            pair_displayed_edge_bps=assessment.displayed_edge_bps,
            pair_effective_spread_bps=assessment.effective_spread_bps,
            pair_slippage_reserve_bps=assessment.slippage_reserve_bps,
            pair_fee_floor_bps=assessment.fee_floor_bps,
            pair_target_notional=assessment.target_notional,
            pair_executable_notional=assessment.executable_notional,
            pair_unfilled_notional=assessment.unfilled_notional,
            pair_fill_ratio=assessment.fill_ratio,
            pair_partial_fill_status=assessment.partial_fill_status,
            pair_recommended_notional=assessment.recommended_notional,
            pair_depth_asymmetry_ratio=assessment.depth_asymmetry_ratio,
            pair_resize_driver=assessment.resize_driver,
            pair_resize_driver_market_ids=assessment.resize_driver_market_ids,
            pair_stress_leg_market_ids=assessment.stress_leg_market_ids,
            pair_stress_driver_reasons=assessment.stress_driver_reasons,
            pair_capacity_bottleneck_market_ids=assessment.capacity_bottleneck_market_ids,
            pair_depth_capacity_notional=assessment.depth_capacity_notional,
            pair_depth_utilization=assessment.depth_utilization,
            pair_executable_edge_bps=assessment.executable_edge_bps,
            pair_recommended_edge_bps=assessment.recommended_edge_bps,
            pair_viability_status=assessment.viability_status,
            pair_viability_reasons=assessment.viability_reasons,
            leg_fill_assumptions=assessment.leg_fill_assumptions,
            pair_fill_confidence=assessment.fill_confidence,
            pair_simulated_edge_bps=assessment.simulated_edge_bps,
        ),
        assessment,
    )



def _prefer_opportunity_candidate(
    current: _StructuralOpportunityContext,
    candidate: _StructuralOpportunityContext,
) -> _StructuralOpportunityContext:
    if candidate.opportunity_score > current.opportunity_score:
        return candidate
    if candidate.opportunity_score < current.opportunity_score:
        return current
    if candidate.pair_recommended_notional > current.pair_recommended_notional:
        return candidate
    if candidate.pair_recommended_notional < current.pair_recommended_notional:
        return current
    if candidate.gap_bps > current.gap_bps:
        return candidate
    if candidate.gap_bps < current.gap_bps:
        return current
    if candidate.anchor_market_ids and candidate.anchor_market_ids < current.anchor_market_ids:
        return candidate
    return current



def _with_reference_bundle_comparison(
    *,
    selected: _StructuralOpportunityContext,
    selected_assessment: _StructuralOpportunityContext,
    reference: _StructuralOpportunityContext,
    reference_assessment: _StructuralOpportunityContext,
) -> _StructuralOpportunityContext:
    comparison = compare_structural_assessments(
        selected_market_ids=selected.anchor_market_ids,
        selected_score=selected.opportunity_score,
        selected=selected_assessment,
        reference_market_ids=reference.anchor_market_ids,
        reference_score=reference.opportunity_score,
        reference=reference_assessment,
    )
    if not comparison.mode:
        return selected
    return replace(
        selected,
        pair_comparison_mode=comparison.mode,
        pair_comparison_reference_market_ids=comparison.reference_market_ids,
        pair_comparison_reference_leg_count=comparison.reference_leg_count,
        pair_comparison_reference_partial_fill_status=comparison.reference_partial_fill_status,
        pair_comparison_reference_viability_status=comparison.reference_viability_status,
        pair_comparison_reference_score=comparison.reference_score,
        pair_comparison_reference_recommended_notional=comparison.reference_recommended_notional,
        pair_comparison_reference_recommended_edge_bps=comparison.reference_recommended_edge_bps,
        pair_comparison_score_delta=comparison.score_delta,
        pair_comparison_recommended_notional_delta=comparison.recommended_notional_delta,
        pair_comparison_recommended_edge_bps_delta=comparison.recommended_edge_bps_delta,
        pair_comparison_degraded_market_ids=comparison.degraded_market_ids,
        pair_comparison_reasons=comparison.reasons,
        pair_comparison_reference_stress_leg_market_ids=comparison.reference_stress_leg_market_ids,
        pair_comparison_reference_stress_driver_reasons=comparison.reference_stress_driver_reasons,
    )



def _build_structural_opportunity(
    feature: MarketFeature,
    *,
    relation_type: str,
    peer_ids: list[str],
    features_by_market: dict[str, MarketFeature],
    signatures_by_market: dict[str, _ClaimSignature],
    relation_type_peers_by_market: dict[str, dict[str, set[str]]],
) -> _StructuralOpportunityContext:
    current_price = _safe_float(feature.reference_price, 0.0)
    if current_price <= 0.0 or not peer_ids:
        return _StructuralOpportunityContext()

    best = _StructuralOpportunityContext()
    current_signature = signatures_by_market.get(feature.market_id)
    if relation_type == "complementary_action":
        search_market_ids, admissible_bundle_market_ids = _admissible_complementary_bundle_market_ids(
            feature_market_id=feature.market_id,
            peer_ids=peer_ids,
            relation_type_peers_by_market=relation_type_peers_by_market,
        )
        candidates_by_anchor_market_ids: dict[tuple[str, ...], _StructuralOpportunityContext] = {}
        assessments_by_anchor_market_ids: dict[tuple[str, ...], object] = {}
        for anchor_market_ids in admissible_bundle_market_ids:
            bundle_features = [features_by_market.get(market_id) for market_id in anchor_market_ids]
            if any(bundle_feature is None for bundle_feature in bundle_features):
                continue
            bundle_price_sum = sum(
                _safe_float(bundle_feature.reference_price, 0.0)
                for bundle_feature in bundle_features
                if bundle_feature is not None
            )
            gap_bps = max(0.0, (bundle_price_sum - 1.0) * 10_000)
            if gap_bps <= 0.0:
                continue
            execution_cost_bps = sum(
                _safe_float(bundle_feature.spread_bps, 0.0)
                for bundle_feature in bundle_features
                if bundle_feature is not None
            )
            trade_template = "sell_complementary_bundle"
            pair_id = _build_structural_pair_id(trade_template, anchor_market_ids)
            leg_plan = _build_structural_leg_plan(trade_template, anchor_market_ids)
            arb, assessment = _assess_structural_arb(
                pair_id=pair_id,
                trade_template=trade_template,
                displayed_edge_bps=gap_bps,
                leg_plan=leg_plan,
                features_by_market=features_by_market,
            )
            candidate = _StructuralOpportunityContext(
                gap_bps=gap_bps,
                gap_peer_market_ids=tuple(market_id for market_id in anchor_market_ids if market_id != feature.market_id),
                dislocation_case="complement_overround",
                dislocation_summary=(
                    "conflicting bundle sum above 100%"
                    if len(anchor_market_ids) > 2
                    else "conflicting claims sum above 100%"
                ),
                opportunity_score=_score_from_executable_capacity(
                    recommended_edge_bps=arb.pair_recommended_edge_bps,
                    recommended_notional=arb.pair_recommended_notional,
                    target_notional=arb.pair_target_notional,
                ),
                trade_template=trade_template,
                anchor_market_ids=anchor_market_ids,
                net_edge_bps=arb.pair_executable_edge_bps,
                pair_id=pair_id,
                leg_plan=leg_plan,
                **_pair_assessment_context(
                    arb=arb,
                    anchor_market_ids=anchor_market_ids,
                    trade_template=trade_template,
                    execution_cost_bps=execution_cost_bps,
                    search_market_ids=search_market_ids,
                    admissible_combination_count=len(admissible_bundle_market_ids),
                ),
            )
            candidates_by_anchor_market_ids[anchor_market_ids] = candidate
            assessments_by_anchor_market_ids[anchor_market_ids] = assessment
            best = _prefer_opportunity_candidate(best, candidate)
        full_bundle_candidate = candidates_by_anchor_market_ids.get(search_market_ids)
        full_bundle_assessment = assessments_by_anchor_market_ids.get(search_market_ids)
        selected_assessment = assessments_by_anchor_market_ids.get(best.anchor_market_ids)
        if (
            full_bundle_candidate is not None
            and full_bundle_assessment is not None
            and selected_assessment is not None
            and best.anchor_market_ids != search_market_ids
            and len(search_market_ids) > len(best.anchor_market_ids)
        ):
            best = _with_reference_bundle_comparison(
                selected=best,
                selected_assessment=selected_assessment,
                reference=full_bundle_candidate,
                reference_assessment=full_bundle_assessment,
            )
        return best
    for peer_id in peer_ids:
        peer_feature = features_by_market.get(peer_id)
        if peer_feature is None:
            continue
        peer_price = _safe_float(peer_feature.reference_price, 0.0)
        if peer_price <= 0.0:
            continue
        execution_cost_bps = _safe_float(feature.spread_bps, 0.0) + _safe_float(peer_feature.spread_bps, 0.0)

        if relation_type == "complementary_action":
            gap_bps = max(0.0, (current_price + peer_price - 1.0) * 10_000)
            if gap_bps <= 0.0:
                continue
            anchor_market_ids = tuple(sorted((feature.market_id, peer_id)))
            trade_template = "sell_complementary_bundle"
            pair_id = _build_structural_pair_id(trade_template, anchor_market_ids)
            leg_plan = _build_structural_leg_plan(trade_template, anchor_market_ids)
            arb, _ = _assess_structural_arb(
                pair_id=pair_id,
                trade_template=trade_template,
                displayed_edge_bps=gap_bps,
                leg_plan=leg_plan,
                features_by_market=features_by_market,
            )
            candidate = _StructuralOpportunityContext(
                gap_bps=gap_bps,
                gap_peer_market_ids=(peer_id,),
                dislocation_case="complement_overround",
                dislocation_summary="conflicting claims sum above 100%",
                opportunity_score=_score_from_executable_capacity(
                    recommended_edge_bps=arb.pair_recommended_edge_bps,
                    recommended_notional=arb.pair_recommended_notional,
                    target_notional=arb.pair_target_notional,
                ),
                trade_template=trade_template,
                anchor_market_ids=anchor_market_ids,
                net_edge_bps=arb.pair_executable_edge_bps,
                pair_id=pair_id,
                leg_plan=leg_plan,
                **_pair_assessment_context(
                    arb=arb,
                    anchor_market_ids=anchor_market_ids,
                    trade_template=trade_template,
                    execution_cost_bps=execution_cost_bps,
                    search_market_ids=anchor_market_ids,
                    admissible_combination_count=1,
                ),
            )
            best = _prefer_opportunity_candidate(best, candidate)
            continue

        if relation_type in {"exact_equivalent", "near_equivalent"}:
            gap_bps = max(0.0, (current_price - peer_price) * 10_000)
            if gap_bps <= 0.0:
                continue
            case = "equivalent_price_gap" if relation_type == "exact_equivalent" else "near_equivalent_price_gap"
            summary = "equivalent claim priced above peer" if relation_type == "exact_equivalent" else "near-equivalent claim priced above peer"
            trade_template = "sell_rich_buy_cheap"
            anchor_market_ids = (feature.market_id, peer_id)
            pair_id = _build_structural_pair_id(trade_template, anchor_market_ids)
            leg_plan = _build_structural_leg_plan(trade_template, anchor_market_ids)
            arb, _ = _assess_structural_arb(
                pair_id=pair_id,
                trade_template=trade_template,
                displayed_edge_bps=gap_bps,
                leg_plan=leg_plan,
                features_by_market=features_by_market,
            )
            candidate = _StructuralOpportunityContext(
                gap_bps=gap_bps,
                gap_peer_market_ids=(peer_id,),
                dislocation_case=case,
                dislocation_summary=summary,
                opportunity_score=_score_from_executable_capacity(
                    recommended_edge_bps=arb.pair_recommended_edge_bps,
                    recommended_notional=arb.pair_recommended_notional,
                    target_notional=arb.pair_target_notional,
                ),
                trade_template=trade_template,
                anchor_market_ids=anchor_market_ids,
                net_edge_bps=arb.pair_executable_edge_bps,
                pair_id=pair_id,
                leg_plan=leg_plan,
                **_pair_assessment_context(
                    arb=arb,
                    anchor_market_ids=anchor_market_ids,
                    trade_template=trade_template,
                    execution_cost_bps=execution_cost_bps,
                    search_market_ids=anchor_market_ids,
                    admissible_combination_count=1,
                ),
            )
            best = _prefer_opportunity_candidate(best, candidate)
            continue

        peer_signature = signatures_by_market.get(peer_id)
        if current_signature is None or peer_signature is None:
            continue

        if relation_type == "threshold_ladder":
            strictness = _compare_threshold_strictness(current_signature, peer_signature)
            case = "strict_threshold_overpriced"
            summary = "stricter threshold priced above looser threshold"
        elif relation_type == "comparator_split":
            strictness = _compare_comparator_strictness(current_signature, peer_signature)
            case = "strict_comparator_overpriced"
            summary = "stricter comparator priced above looser comparator"
        elif relation_type == "timeframe_ladder":
            strictness = _compare_timeframe_strictness(current_signature, peer_signature)
            case = "strict_timeframe_overpriced"
            summary = "stricter timeframe priced above looser timeframe"
        elif relation_type == "subset":
            strictness = 0
            case = ""
            summary = ""
            for candidate_strictness, candidate_case, candidate_summary in (
                (
                    _compare_threshold_strictness(current_signature, peer_signature),
                    "strict_threshold_overpriced",
                    "stricter threshold priced above looser threshold",
                ),
                (
                    _compare_comparator_strictness(current_signature, peer_signature),
                    "strict_comparator_overpriced",
                    "stricter comparator priced above looser comparator",
                ),
                (
                    _compare_timeframe_strictness(current_signature, peer_signature),
                    "strict_timeframe_overpriced",
                    "stricter timeframe priced above looser timeframe",
                ),
            ):
                if candidate_strictness == 1:
                    strictness = 1
                    case = candidate_case
                    summary = candidate_summary
                    break
        elif relation_type == "superset":
            strictness = 0
            case = ""
            summary = ""
        else:
            strictness = 0
            case = ""
            summary = ""

        if strictness != 1:
            continue
        gap_bps = max(0.0, (current_price - peer_price) * 10_000)
        if gap_bps <= 0.0:
            continue
        trade_template = "sell_strict_buy_loose"
        anchor_market_ids = (feature.market_id, peer_id)
        pair_id = _build_structural_pair_id(trade_template, anchor_market_ids)
        leg_plan = _build_structural_leg_plan(trade_template, anchor_market_ids)
        arb, _ = _assess_structural_arb(
            pair_id=pair_id,
            trade_template=trade_template,
            displayed_edge_bps=gap_bps,
            leg_plan=leg_plan,
            features_by_market=features_by_market,
        )
        candidate = _StructuralOpportunityContext(
            gap_bps=gap_bps,
            gap_peer_market_ids=(peer_id,),
            dislocation_case=case,
            dislocation_summary=summary,
            opportunity_score=_score_from_executable_capacity(
                recommended_edge_bps=arb.pair_recommended_edge_bps,
                recommended_notional=arb.pair_recommended_notional,
                target_notional=arb.pair_target_notional,
            ),
            trade_template=trade_template,
            anchor_market_ids=anchor_market_ids,
            net_edge_bps=arb.pair_executable_edge_bps,
            pair_id=pair_id,
            leg_plan=leg_plan,
            **_pair_assessment_context(
                arb=arb,
                anchor_market_ids=anchor_market_ids,
                trade_template=trade_template,
                execution_cost_bps=execution_cost_bps,
                search_market_ids=anchor_market_ids,
                admissible_combination_count=1,
            ),
        )
        best = _prefer_opportunity_candidate(best, candidate)
    return best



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
                left_relation_types, right_relation_types = _classify_relation_pair(
                    signatures_by_market[left_feature.market_id],
                    signatures_by_market[right_feature.market_id],
                )
                if not left_relation_types and not right_relation_types:
                    continue
                relation_types_by_market[left_feature.market_id].update(left_relation_types)
                relation_types_by_market[right_feature.market_id].update(right_relation_types)
                relation_peers_by_market[left_feature.market_id].add(right_feature.market_id)
                relation_peers_by_market[right_feature.market_id].add(left_feature.market_id)
                for relation_type in left_relation_types:
                    relation_type_peers_by_market[left_feature.market_id][relation_type].add(right_feature.market_id)
                for relation_type in right_relation_types:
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



def _feature_scope(feature: MarketFeature) -> str:
    if feature.outcome_index >= 0:
        if feature.token_id:
            return f"{feature.market_id}:{feature.token_id}"
        return f"{feature.market_id}:outcome-{feature.outcome_index}"
    return feature.market_id


def _append_monitor_row(
    rows: list[dict[str, object]],
    *,
    feature: MarketFeature,
    relation_type: str,
    peer_ids: list[str],
    features_by_market: dict[str, MarketFeature],
    signatures_by_market: dict[str, _ClaimSignature],
    relation_type_peers_by_market: dict[str, dict[str, set[str]]],
) -> None:
    family = _RELATION_MONITOR_FAMILY.get(relation_type)
    if family is None or not peer_ids:
        return
    peer_bonus = min(0.08, 0.02 * max(0, len(peer_ids) - 1))
    signal_strength = min(0.95, _RELATION_MONITOR_SIGNAL_BASE.get(relation_type, 0.65) + peer_bonus)
    opportunity = _build_structural_opportunity(
        feature,
        relation_type=relation_type,
        peer_ids=peer_ids,
        features_by_market=features_by_market,
        signatures_by_market=signatures_by_market,
        relation_type_peers_by_market=relation_type_peers_by_market,
    )
    feature_scope = _feature_scope(feature)
    rows.append(
        {
            "id": f"{family}:{feature_scope}",
            "family": family,
            "market_id": feature.market_id,
            "token_id": feature.token_id,
            "market_slug": feature.market_slug,
            "question": feature.question,
            "rules_text": feature.rules_text,
            "condition_id": feature.condition_id,
            "outcomes": list(feature.outcomes),
            "outcome_prices": list(feature.outcome_prices),
            "outcome": feature.outcome,
            "outcome_index": feature.outcome_index,
            "outcome_side": feature.outcome_side,
            "clob_token_ids": list(feature.clob_token_ids),
            "event_title": feature.event_title,
            "end_date": feature.end_date,
            "bid_depth_notional": _safe_float(feature.bid_depth_notional, 0.0),
            "ask_depth_notional": _safe_float(feature.ask_depth_notional, 0.0),
            "book_depth_notional": _safe_float(feature.book_depth_notional, 0.0),
            "bid_book_levels": [list(level) for level in feature.bid_book_levels],
            "ask_book_levels": [list(level) for level in feature.ask_book_levels],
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
            "structural_gap_bps": opportunity.gap_bps,
            "structural_gap_peer_market_ids": list(opportunity.gap_peer_market_ids),
            "structural_dislocation_case": opportunity.dislocation_case,
            "structural_dislocation_summary": opportunity.dislocation_summary,
            "structural_opportunity_score": opportunity.opportunity_score,
            "structural_opportunity_rank": 0,
            "structural_trade_template": opportunity.trade_template,
            "structural_anchor_market_ids": list(opportunity.anchor_market_ids),
            "structural_net_edge_bps": opportunity.net_edge_bps,
            "structural_pair_id": opportunity.pair_id,
            "structural_leg_plan": [dict(leg) for leg in opportunity.leg_plan],
            "structural_pair_notional_hint": opportunity.pair_notional_hint,
            "structural_pair_cost_floor_bps": opportunity.pair_cost_floor_bps,
            "structural_pair_displayed_edge_bps": opportunity.pair_displayed_edge_bps,
            "structural_pair_effective_spread_bps": opportunity.pair_effective_spread_bps,
            "structural_pair_slippage_reserve_bps": opportunity.pair_slippage_reserve_bps,
            "structural_pair_fee_floor_bps": opportunity.pair_fee_floor_bps,
            "structural_pair_target_notional": opportunity.pair_target_notional,
            "structural_pair_executable_notional": opportunity.pair_executable_notional,
            "structural_pair_unfilled_notional": opportunity.pair_unfilled_notional,
            "structural_pair_fill_ratio": opportunity.pair_fill_ratio,
            "structural_pair_partial_fill_status": opportunity.pair_partial_fill_status,
            "structural_pair_recommended_notional": opportunity.pair_recommended_notional,
            "structural_pair_composition_mode": opportunity.pair_composition_mode,
            "structural_pair_composition_leg_count": opportunity.pair_composition_leg_count,
            "structural_pair_composition_market_ids": list(opportunity.pair_composition_market_ids),
            "structural_pair_search_leg_count": opportunity.pair_search_leg_count,
            "structural_pair_search_market_ids": list(opportunity.pair_search_market_ids),
            "structural_pair_excluded_market_ids": list(opportunity.pair_excluded_market_ids),
            "structural_pair_selection_reason": opportunity.pair_selection_reason,
            "structural_pair_admissible_combination_count": opportunity.pair_admissible_combination_count,
            "structural_pair_comparison_mode": opportunity.pair_comparison_mode,
            "structural_pair_comparison_reference_market_ids": list(opportunity.pair_comparison_reference_market_ids),
            "structural_pair_comparison_reference_leg_count": opportunity.pair_comparison_reference_leg_count,
            "structural_pair_comparison_reference_partial_fill_status": opportunity.pair_comparison_reference_partial_fill_status,
            "structural_pair_comparison_reference_viability_status": opportunity.pair_comparison_reference_viability_status,
            "structural_pair_comparison_reference_score": opportunity.pair_comparison_reference_score,
            "structural_pair_comparison_reference_recommended_notional": opportunity.pair_comparison_reference_recommended_notional,
            "structural_pair_comparison_reference_recommended_edge_bps": opportunity.pair_comparison_reference_recommended_edge_bps,
            "structural_pair_comparison_score_delta": opportunity.pair_comparison_score_delta,
            "structural_pair_comparison_recommended_notional_delta": opportunity.pair_comparison_recommended_notional_delta,
            "structural_pair_comparison_recommended_edge_bps_delta": opportunity.pair_comparison_recommended_edge_bps_delta,
            "structural_pair_comparison_degraded_market_ids": list(opportunity.pair_comparison_degraded_market_ids),
            "structural_pair_comparison_reasons": list(opportunity.pair_comparison_reasons),
            "structural_pair_comparison_reference_stress_leg_market_ids": list(opportunity.pair_comparison_reference_stress_leg_market_ids),
            "structural_pair_comparison_reference_stress_driver_reasons": list(opportunity.pair_comparison_reference_stress_driver_reasons),
            "structural_pair_depth_asymmetry_ratio": opportunity.pair_depth_asymmetry_ratio,
            "structural_pair_resize_driver": opportunity.pair_resize_driver,
            "structural_pair_resize_driver_market_ids": list(opportunity.pair_resize_driver_market_ids),
            "structural_pair_stress_leg_market_ids": list(opportunity.pair_stress_leg_market_ids),
            "structural_pair_stress_driver_reasons": list(opportunity.pair_stress_driver_reasons),
            "structural_pair_capacity_bottleneck_market_ids": list(opportunity.pair_capacity_bottleneck_market_ids),
            "structural_pair_depth_capacity_notional": opportunity.pair_depth_capacity_notional,
            "structural_pair_depth_utilization": opportunity.pair_depth_utilization,
            "structural_pair_executable_edge_bps": opportunity.pair_executable_edge_bps,
            "structural_pair_recommended_edge_bps": opportunity.pair_recommended_edge_bps,
            "structural_pair_viability_status": opportunity.pair_viability_status,
            "structural_pair_viability_reasons": list(opportunity.pair_viability_reasons),
            "structural_leg_fill_assumptions": [dict(leg) for leg in opportunity.leg_fill_assumptions],
            "structural_pair_fill_confidence": opportunity.pair_fill_confidence,
            "structural_pair_simulated_edge_bps": opportunity.pair_simulated_edge_bps,
            "rule": {
                "all": [
                    {"feature": "claim_relation_type", "op": "==", "value": relation_type},
                    {"feature": "monitor_only", "op": "==", "value": True},
                ]
            },
        }
    )



def _apply_opportunity_ranks(rows: list[dict[str, object]]) -> None:
    ranked_rows = sorted(
        [row for row in rows if _safe_float(row.get("structural_opportunity_score", 0.0), 0.0) > 0.0],
        key=lambda row: (
            -_safe_float(row.get("structural_opportunity_score", 0.0), 0.0),
            -_safe_float(row.get("structural_pair_recommended_notional", 0.0), 0.0),
            -_safe_float(row.get("structural_net_edge_bps", 0.0), 0.0),
            str(row.get("id", "")),
        ),
    )
    ranks = {str(row.get("id", "")): index for index, row in enumerate(ranked_rows, start=1)}
    for row in rows:
        row["structural_opportunity_rank"] = ranks.get(str(row.get("id", "")), 0)



def generate_structural_monitor_rows(features: list[MarketFeature]) -> list[dict[str, object]]:
    relation_types_by_market, _, relation_type_peers_by_market = _collect_relation_evidence(features)
    features_by_market = {feature.market_id: feature for feature in features}
    signatures_by_market = {
        feature.market_id: _build_claim_signature(_relation_source_text(feature))
        for feature in features
    }
    rows: list[dict[str, object]] = []
    for feature in features:
        claim_graph_peer_ids = [str(market_id).strip() for market_id in feature.claim_graph_peer_market_ids if str(market_id).strip()]
        for relation_type in sorted({str(token).strip() for token in feature.claim_graph_relation_types if str(token).strip()}):
            _append_monitor_row(
                rows,
                feature=feature,
                relation_type=relation_type,
                peer_ids=claim_graph_peer_ids,
                features_by_market=features_by_market,
                signatures_by_market=signatures_by_market,
                relation_type_peers_by_market=relation_type_peers_by_market,
            )

        relation_type_peers = relation_type_peers_by_market.get(feature.market_id, {})
        for relation_type in sorted(relation_types_by_market.get(feature.market_id, set())):
            peer_ids = sorted(relation_type_peers.get(relation_type, set()))
            _append_monitor_row(
                rows,
                feature=feature,
                relation_type=relation_type,
                peer_ids=peer_ids,
                features_by_market=features_by_market,
                signatures_by_market=signatures_by_market,
                relation_type_peers_by_market=relation_type_peers_by_market,
            )

    _apply_opportunity_ranks(rows)
    rows.sort(key=lambda row: (str(row.get("family", "")), str(row.get("market_id", "")), str(row.get("id", ""))))
    return rows
