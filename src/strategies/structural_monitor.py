from __future__ import annotations

import calendar
import math
from collections import defaultdict
from dataclasses import dataclass, replace

from src.semantics.title_rules_divergence import (
    _ACTION_GROUP_PATTERNS,
    _COMPARATOR_GROUP_PATTERNS,
    _CONFLICTING_ACTION_GROUPS,
    _collect_groups,
    _extract_equivalent_month_deadlines,
    _extract_months,
    _extract_numeric_thresholds,
    _extract_operator_month_day_markers,
    _extract_operator_month_markers,
    _extract_years,
    _normalize_text,
)
from src.signals.features import MarketFeature

_DEADLINE_OPERATOR_FAMILY = frozenset({"by", "before", "until", "through"})
_INSTANT_OPERATOR_FAMILY = frozenset({"in", "on", "during"})
_AFTER_OPERATOR_FAMILY = frozenset({"after"})
_RELATION_MONITOR_FAMILY_BY_TYPE = {
    "complementary_action": "structural_complementary_action_monitor",
    "timeframe_ladder": "structural_timeframe_ladder_monitor",
    "threshold_ladder": "structural_threshold_ladder_monitor",
    "comparator_split": "structural_comparator_split_monitor",
}
_RELATION_MONITOR_SIGNAL_BASE = {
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



def _clamp_probability(raw: object) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return min(1.0, max(0.0, value))



def _single_numeric_threshold(signature: _ClaimSignature) -> float | None:
    if len(signature.numeric_thresholds) != 1:
        return None
    raw_value = next(iter(signature.numeric_thresholds))
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value



def _single_comparator(signature: _ClaimSignature) -> str | None:
    if len(signature.comparators) != 1:
        return None
    return next(iter(signature.comparators))



def _time_order_key(signature: _ClaimSignature, *, operator_family: str) -> tuple[int, int, int, int] | None:
    years = sorted(signature.years)
    if len(signature.operator_month_days) == 1:
        if len(years) != 1:
            return None
        operator, month, day = next(iter(signature.operator_month_days))
        if operator_family == "deadline" and operator == "before" and day == 1:
            if month == 1:
                normalized_year = years[0] - 1
                normalized_month = 12
            else:
                normalized_year = years[0]
                normalized_month = month - 1
            normalized_day = calendar.monthrange(normalized_year, normalized_month)[1]
            return (normalized_year, normalized_month, normalized_day, 1)
        operator_rank = 0
        if operator_family == "deadline":
            operator_rank = 0 if operator == "before" else 1
        return (years[0], month, day, operator_rank)
    if len(signature.deadlines) == 1:
        month, deadline_year = next(iter(signature.deadlines))
        operator_rank = 1 if operator_family == "deadline" else 0
        return (deadline_year, month, calendar.monthrange(deadline_year, month)[1], operator_rank)
    if len(signature.operator_months) == 1:
        if len(years) != 1:
            return None
        operator, month = next(iter(signature.operator_months))
        default_day = calendar.monthrange(years[0], month)[1] if operator_family in {"deadline", "after"} else 0
        operator_rank = 1 if operator_family == "deadline" else 0
        if operator_family == "deadline" and operator == "before":
            operator_rank = 0
        return (years[0], month, default_day, operator_rank)
    if len(signature.months) == 1 and len(years) == 1:
        month = next(iter(signature.months))
        default_day = calendar.monthrange(years[0], month)[1] if operator_family in {"deadline", "after"} else 0
        operator_rank = 1 if operator_family == "deadline" else 0
        return (years[0], month, default_day, operator_rank)
    return None



def _strict_vs_loose_gap_bps(*, strict_probability: float, loose_probability: float) -> float:
    return max(0.0, strict_probability - loose_probability) * 10_000.0



def _threshold_ladder_gap_bps(
    left_signature: _ClaimSignature,
    right_signature: _ClaimSignature,
    *,
    left_probability: float,
    right_probability: float,
) -> float:
    comparator = _single_comparator(left_signature)
    if comparator is None or comparator != _single_comparator(right_signature):
        return 0.0
    left_threshold = _single_numeric_threshold(left_signature)
    right_threshold = _single_numeric_threshold(right_signature)
    if left_threshold is None or right_threshold is None or left_threshold == right_threshold:
        return 0.0
    if comparator in {"gte", "gt"}:
        left_is_strict = left_threshold > right_threshold
    elif comparator in {"lte", "lt"}:
        left_is_strict = left_threshold < right_threshold
    else:
        return 0.0
    if left_is_strict:
        return _strict_vs_loose_gap_bps(strict_probability=left_probability, loose_probability=right_probability)
    return _strict_vs_loose_gap_bps(strict_probability=right_probability, loose_probability=left_probability)



def _comparator_split_gap_bps(
    left_signature: _ClaimSignature,
    right_signature: _ClaimSignature,
    *,
    left_probability: float,
    right_probability: float,
) -> float:
    left_comparator = _single_comparator(left_signature)
    right_comparator = _single_comparator(right_signature)
    if left_comparator is None or right_comparator is None or left_comparator == right_comparator:
        return 0.0
    comparators = {left_comparator, right_comparator}
    if comparators == {"gte", "gt"}:
        left_is_strict = left_comparator == "gt"
    elif comparators == {"lte", "lt"}:
        left_is_strict = left_comparator == "lt"
    else:
        return 0.0
    if left_is_strict:
        return _strict_vs_loose_gap_bps(strict_probability=left_probability, loose_probability=right_probability)
    return _strict_vs_loose_gap_bps(strict_probability=right_probability, loose_probability=left_probability)



def _timeframe_ladder_gap_bps(
    left_signature: _ClaimSignature,
    right_signature: _ClaimSignature,
    *,
    left_probability: float,
    right_probability: float,
) -> float:
    operator_family = _temporal_operator_family(left_signature)
    if operator_family != _temporal_operator_family(right_signature):
        return 0.0
    if operator_family not in {"deadline", "after"}:
        return 0.0
    left_key = _time_order_key(left_signature, operator_family=operator_family)
    right_key = _time_order_key(right_signature, operator_family=operator_family)
    if left_key is None or right_key is None or left_key == right_key:
        return 0.0
    if operator_family == "deadline":
        left_is_strict = left_key < right_key
    else:
        left_is_strict = left_key > right_key
    if left_is_strict:
        return _strict_vs_loose_gap_bps(strict_probability=left_probability, loose_probability=right_probability)
    return _strict_vs_loose_gap_bps(strict_probability=right_probability, loose_probability=left_probability)



@dataclass(slots=True, frozen=True)
class _DirectionalDislocation:
    gap_bps: float = 0.0
    case: str = ""
    summary: str = ""



def _relation_dislocation_pair(
    relation_type: str,
    left_feature: MarketFeature,
    right_feature: MarketFeature,
    left_signature: _ClaimSignature,
    right_signature: _ClaimSignature,
) -> tuple[_DirectionalDislocation, _DirectionalDislocation]:
    empty = (_DirectionalDislocation(), _DirectionalDislocation())
    left_probability = _clamp_probability(left_feature.reference_price)
    right_probability = _clamp_probability(right_feature.reference_price)
    if relation_type == "complementary_action":
        gap_bps = max(0.0, left_probability + right_probability - 1.0) * 10_000.0
        if gap_bps <= 0.0:
            return empty
        shared = _DirectionalDislocation(
            gap_bps=gap_bps,
            case="complement_overround",
            summary="mutually exclusive pair sums above 100%",
        )
        return shared, shared
    if relation_type == "threshold_ladder":
        comparator = _single_comparator(left_signature)
        if comparator is None or comparator != _single_comparator(right_signature):
            return empty
        left_threshold = _single_numeric_threshold(left_signature)
        right_threshold = _single_numeric_threshold(right_signature)
        if left_threshold is None or right_threshold is None or left_threshold == right_threshold:
            return empty
        if comparator in {"gte", "gt"}:
            left_is_strict = left_threshold > right_threshold
        elif comparator in {"lte", "lt"}:
            left_is_strict = left_threshold < right_threshold
        else:
            return empty
        gap_bps = _strict_vs_loose_gap_bps(
            strict_probability=left_probability if left_is_strict else right_probability,
            loose_probability=right_probability if left_is_strict else left_probability,
        )
        if gap_bps <= 0.0:
            return empty
        strict = _DirectionalDislocation(
            gap_bps=gap_bps,
            case="strict_threshold_overpriced",
            summary="stricter threshold priced above looser threshold",
        )
        return (strict, _DirectionalDislocation()) if left_is_strict else (_DirectionalDislocation(), strict)
    if relation_type == "comparator_split":
        left_comparator = _single_comparator(left_signature)
        right_comparator = _single_comparator(right_signature)
        if left_comparator is None or right_comparator is None or left_comparator == right_comparator:
            return empty
        comparators = {left_comparator, right_comparator}
        if comparators == {"gte", "gt"}:
            left_is_strict = left_comparator == "gt"
        elif comparators == {"lte", "lt"}:
            left_is_strict = left_comparator == "lt"
        else:
            return empty
        gap_bps = _strict_vs_loose_gap_bps(
            strict_probability=left_probability if left_is_strict else right_probability,
            loose_probability=right_probability if left_is_strict else left_probability,
        )
        if gap_bps <= 0.0:
            return empty
        strict = _DirectionalDislocation(
            gap_bps=gap_bps,
            case="strict_comparator_overpriced",
            summary="stricter comparator priced above looser comparator",
        )
        return (strict, _DirectionalDislocation()) if left_is_strict else (_DirectionalDislocation(), strict)
    if relation_type == "timeframe_ladder":
        operator_family = _temporal_operator_family(left_signature)
        if operator_family != _temporal_operator_family(right_signature):
            return empty
        if operator_family not in {"deadline", "after"}:
            return empty
        left_key = _time_order_key(left_signature, operator_family=operator_family)
        right_key = _time_order_key(right_signature, operator_family=operator_family)
        if left_key is None or right_key is None or left_key == right_key:
            return empty
        if operator_family == "deadline":
            left_is_strict = left_key < right_key
            summary = "earlier deadline priced above later deadline"
        else:
            left_is_strict = left_key > right_key
            summary = "later after-window priced above earlier after-window"
        gap_bps = _strict_vs_loose_gap_bps(
            strict_probability=left_probability if left_is_strict else right_probability,
            loose_probability=right_probability if left_is_strict else left_probability,
        )
        if gap_bps <= 0.0:
            return empty
        strict = _DirectionalDislocation(
            gap_bps=gap_bps,
            case="strict_timeframe_overpriced",
            summary=summary,
        )
        return (strict, _DirectionalDislocation()) if left_is_strict else (_DirectionalDislocation(), strict)
    return empty



def _structural_opportunity_score(feature: MarketFeature, *, structural_gap_bps: float) -> float:
    if structural_gap_bps <= 0.0 or feature.semantic_risk_blocked:
        return 0.0
    gap_component = min(1.0, max(0.0, structural_gap_bps) / 2_500.0)
    liquidity_component = _clamp_probability(feature.liquidity_score)
    volume_component = min(1.0, max(0.0, float(feature.volume or 0.0)) / 25_000.0)
    risk_penalty = 1.0 - min(0.8, _clamp_probability(feature.semantic_risk_score) * 0.6)
    raw_score = (0.7 * gap_component) + (0.2 * liquidity_component) + (0.1 * volume_component)
    return round(min(1.0, max(0.0, raw_score * risk_penalty)), 6)



def _structural_trade_template(case: str) -> str:
    return {
        "strict_threshold_overpriced": "sell_strict_buy_loose_threshold",
        "strict_comparator_overpriced": "sell_strict_buy_loose_comparator",
        "strict_timeframe_overpriced": "sell_strict_buy_loose_timeframe",
    }.get(case, "")



def _collect_relation_evidence(
    features: list[MarketFeature],
) -> tuple[
    dict[str, set[str]],
    dict[str, set[str]],
    dict[str, dict[str, set[str]]],
    dict[str, dict[str, float]],
    dict[str, dict[str, set[str]]],
    dict[str, dict[str, str]],
    dict[str, dict[str, str]],
]:
    features_by_cluster: dict[str, list[MarketFeature]] = defaultdict(list)
    features_by_market = {feature.market_id: feature for feature in features}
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
    relation_gap_bps_by_market: dict[str, dict[str, float]] = defaultdict(dict)
    relation_gap_peers_by_market: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    relation_case_by_market: dict[str, dict[str, str]] = defaultdict(dict)
    relation_summary_by_market: dict[str, dict[str, str]] = defaultdict(dict)

    for cluster_features in features_by_cluster.values():
        if len(cluster_features) < 2:
            continue
        for index, left_feature in enumerate(cluster_features):
            for right_feature in cluster_features[index + 1 :]:
                left_signature = signatures_by_market[left_feature.market_id]
                right_signature = signatures_by_market[right_feature.market_id]
                relation_types = _classify_relation_pair(left_signature, right_signature)
                if not relation_types:
                    continue
                relation_types_by_market[left_feature.market_id].update(relation_types)
                relation_types_by_market[right_feature.market_id].update(relation_types)
                relation_peers_by_market[left_feature.market_id].add(right_feature.market_id)
                relation_peers_by_market[right_feature.market_id].add(left_feature.market_id)
                for relation_type in relation_types:
                    relation_type_peers_by_market[left_feature.market_id][relation_type].add(right_feature.market_id)
                    relation_type_peers_by_market[right_feature.market_id][relation_type].add(left_feature.market_id)
                    left_dislocation, right_dislocation = _relation_dislocation_pair(
                        relation_type,
                        left_feature,
                        right_feature,
                        left_signature,
                        right_signature,
                    )
                    existing_left_gap = relation_gap_bps_by_market[left_feature.market_id].get(relation_type, 0.0)
                    existing_right_gap = relation_gap_bps_by_market[right_feature.market_id].get(relation_type, 0.0)
                    existing_left_peers = relation_gap_peers_by_market[left_feature.market_id].get(relation_type, set())
                    existing_right_peers = relation_gap_peers_by_market[right_feature.market_id].get(relation_type, set())
                    existing_left_peer_id = min(existing_left_peers) if existing_left_peers else ""
                    existing_right_peer_id = min(existing_right_peers) if existing_right_peers else ""
                    own_left_spread = max(0.0, float(left_feature.spread_bps or 0.0))
                    own_right_spread = max(0.0, float(right_feature.spread_bps or 0.0))
                    existing_left_peer_spread = (
                        max(0.0, float(features_by_market.get(existing_left_peer_id, MarketFeature(market_id=existing_left_peer_id)).spread_bps or 0.0))
                        if existing_left_peer_id
                        else math.inf
                    )
                    existing_right_peer_spread = (
                        max(0.0, float(features_by_market.get(existing_right_peer_id, MarketFeature(market_id=existing_right_peer_id)).spread_bps or 0.0))
                        if existing_right_peer_id
                        else math.inf
                    )
                    existing_left_net_edge = max(0.0, existing_left_gap - own_left_spread - existing_left_peer_spread)
                    existing_right_net_edge = max(0.0, existing_right_gap - own_right_spread - existing_right_peer_spread)
                    candidate_left_peer_id = right_feature.market_id
                    candidate_right_peer_id = left_feature.market_id
                    candidate_left_peer_spread = max(0.0, float(right_feature.spread_bps or 0.0))
                    candidate_right_peer_spread = max(0.0, float(left_feature.spread_bps or 0.0))
                    candidate_left_net_edge = max(0.0, left_dislocation.gap_bps - own_left_spread - candidate_left_peer_spread)
                    candidate_right_net_edge = max(0.0, right_dislocation.gap_bps - own_right_spread - candidate_right_peer_spread)
                    if left_dislocation.gap_bps > 0.0 and (
                        candidate_left_net_edge > existing_left_net_edge
                        or (
                            candidate_left_net_edge == existing_left_net_edge
                            and (
                                left_dislocation.gap_bps > existing_left_gap
                                or (
                                    left_dislocation.gap_bps == existing_left_gap
                                    and (
                                        candidate_left_peer_spread < existing_left_peer_spread
                                        or (
                                            candidate_left_peer_spread == existing_left_peer_spread
                                            and candidate_left_peer_id < existing_left_peer_id
                                        )
                                    )
                                )
                            )
                        )
                    ):
                        relation_gap_bps_by_market[left_feature.market_id][relation_type] = left_dislocation.gap_bps
                        relation_case_by_market[left_feature.market_id][relation_type] = left_dislocation.case
                        relation_summary_by_market[left_feature.market_id][relation_type] = left_dislocation.summary
                        relation_gap_peers_by_market[left_feature.market_id][relation_type] = {candidate_left_peer_id}
                    if right_dislocation.gap_bps > 0.0 and (
                        candidate_right_net_edge > existing_right_net_edge
                        or (
                            candidate_right_net_edge == existing_right_net_edge
                            and (
                                right_dislocation.gap_bps > existing_right_gap
                                or (
                                    right_dislocation.gap_bps == existing_right_gap
                                    and (
                                        candidate_right_peer_spread < existing_right_peer_spread
                                        or (
                                            candidate_right_peer_spread == existing_right_peer_spread
                                            and candidate_right_peer_id < existing_right_peer_id
                                        )
                                    )
                                )
                            )
                        )
                    ):
                        relation_gap_bps_by_market[right_feature.market_id][relation_type] = right_dislocation.gap_bps
                        relation_case_by_market[right_feature.market_id][relation_type] = right_dislocation.case
                        relation_summary_by_market[right_feature.market_id][relation_type] = right_dislocation.summary
                        relation_gap_peers_by_market[right_feature.market_id][relation_type] = {candidate_right_peer_id}
    return (
        relation_types_by_market,
        relation_peers_by_market,
        relation_type_peers_by_market,
        relation_gap_bps_by_market,
        relation_gap_peers_by_market,
        relation_case_by_market,
        relation_summary_by_market,
    )



def generate_structural_monitor_rows(features: list[MarketFeature]) -> list[dict[str, object]]:
    (
        relation_types_by_market,
        _,
        relation_type_peers_by_market,
        relation_gap_bps_by_market,
        relation_gap_peers_by_market,
        relation_case_by_market,
        relation_summary_by_market,
    ) = _collect_relation_evidence(features)
    features_by_market = {feature.market_id: feature for feature in features}
    rows: list[dict[str, object]] = []
    for feature in features:
        relation_type_peers = relation_type_peers_by_market.get(feature.market_id, {})
        relation_type_gap_bps = relation_gap_bps_by_market.get(feature.market_id, {})
        relation_type_gap_peers = relation_gap_peers_by_market.get(feature.market_id, {})
        relation_type_cases = relation_case_by_market.get(feature.market_id, {})
        relation_type_summaries = relation_summary_by_market.get(feature.market_id, {})
        for relation_type in sorted(relation_types_by_market.get(feature.market_id, set())):
            peer_market_ids = sorted(relation_type_peers.get(relation_type, set()))
            if not peer_market_ids:
                continue
            structural_gap_bps = round(max(0.0, float(relation_type_gap_bps.get(relation_type, 0.0))), 6)
            structural_gap_peer_market_ids = sorted(relation_type_gap_peers.get(relation_type, set()))
            structural_dislocation_case = str(relation_type_cases.get(relation_type, "") or "")
            structural_dislocation_summary = str(relation_type_summaries.get(relation_type, "") or "")
            structural_anchor_market_ids = structural_gap_peer_market_ids
            structural_trade_template = _structural_trade_template(structural_dislocation_case)
            anchor_spread_bps = sum(
                max(0.0, float(features_by_market.get(peer_market_id, MarketFeature(market_id=peer_market_id)).spread_bps or 0.0))
                for peer_market_id in structural_anchor_market_ids
            )
            structural_net_edge_bps = round(
                max(0.0, structural_gap_bps - max(0.0, float(feature.spread_bps or 0.0)) - anchor_spread_bps),
                6,
            )
            structural_opportunity_score = _structural_opportunity_score(
                feature,
                structural_gap_bps=structural_gap_bps,
            )
            peer_bonus = min(0.08, 0.04 * max(0, len(peer_market_ids) - 1))
            gap_bonus = min(0.2, structural_gap_bps / 10_000.0)
            family = _RELATION_MONITOR_FAMILY_BY_TYPE.get(relation_type)
            if family is None:
                continue
            signal_strength = min(
                0.95,
                _RELATION_MONITOR_SIGNAL_BASE.get(relation_type, 0.65) + peer_bonus + gap_bonus,
            )
            rows.append(
                {
                    "id": f"{family}:{feature.market_id}",
                    "family": family,
                    "market_id": feature.market_id,
                    "token_id": feature.token_id,
                    "slug": feature.market_slug,
                    "question": feature.question,
                    "rules_text": feature.rules_text,
                    "resolution_source": feature.resolution_source,
                    "end_date": feature.end_date,
                    "event_id": feature.event_id,
                    "event_slug": feature.event_slug,
                    "event_title": feature.event_title,
                    "neg_risk": feature.neg_risk,
                    "neg_risk_augmented": feature.neg_risk_augmented,
                    "semantic_risk_score": feature.semantic_risk_score,
                    "semantic_risk_level": feature.semantic_risk_level,
                    "semantic_risk_flags": list(feature.semantic_risk_flags),
                    "semantic_risk_blocked": feature.semantic_risk_blocked,
                    "claim_cluster_id": feature.claim_cluster_id,
                    "claim_graph_peer_count": feature.claim_graph_peer_count,
                    "claim_graph_peer_market_ids": list(feature.claim_graph_peer_market_ids),
                    "claim_graph_flags": list(feature.claim_graph_flags),
                    "claim_relation_count": len(peer_market_ids),
                    "claim_relation_peer_market_ids": peer_market_ids,
                    "claim_relation_types": [relation_type],
                    "structural_relation_type": relation_type,
                    "structural_gap_bps": structural_gap_bps,
                    "structural_gap_peer_market_ids": structural_gap_peer_market_ids,
                    "structural_dislocation_case": structural_dislocation_case,
                    "structural_dislocation_summary": structural_dislocation_summary,
                    "structural_trade_template": structural_trade_template,
                    "structural_anchor_market_ids": structural_anchor_market_ids,
                    "structural_net_edge_bps": structural_net_edge_bps,
                    "structural_opportunity_score": structural_opportunity_score,
                    "structural_opportunity_rank": 0,
                    "trade_side": "",
                    "signal_strength": signal_strength,
                    "reference_price": float(feature.reference_price or 0.0),
                    "spread_bps": float(feature.spread_bps or 0.0),
                    "liquidity_score": float(feature.liquidity_score or 0.0),
                    "volume": float(feature.volume or 0.0),
                    "monitor_only": True,
                    "rule": {
                        "all": [
                            {"feature": "claim_relation_type", "op": "==", "value": relation_type},
                            {"feature": "monitor_only", "op": "==", "value": True},
                        ]
                    },
                }
            )
    ranked_rows = sorted(
        (
            row
            for row in rows
            if float(row.get("structural_opportunity_score", 0.0) or 0.0) > 0.0
        ),
        key=lambda row: (
            -float(row.get("structural_opportunity_score", 0.0) or 0.0),
            -float(row.get("structural_gap_bps", 0.0) or 0.0),
            str(row.get("family", "") or ""),
            str(row.get("market_id", "") or ""),
        ),
    )
    for rank, row in enumerate(ranked_rows, start=1):
        row["structural_opportunity_rank"] = rank
    return rows



def annotate_structural_relations(features: list[MarketFeature]) -> list[MarketFeature]:
    relation_types_by_market, relation_peers_by_market, _, _, _, _, _ = _collect_relation_evidence(features)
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
