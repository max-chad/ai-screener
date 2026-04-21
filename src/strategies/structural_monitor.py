from __future__ import annotations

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



def generate_structural_monitor_rows(features: list[MarketFeature]) -> list[dict[str, object]]:
    relation_types_by_market, _, relation_type_peers_by_market = _collect_relation_evidence(features)
    rows: list[dict[str, object]] = []
    for feature in features:
        relation_type_peers = relation_type_peers_by_market.get(feature.market_id, {})
        for relation_type in sorted(relation_types_by_market.get(feature.market_id, set())):
            peer_market_ids = sorted(relation_type_peers.get(relation_type, set()))
            if not peer_market_ids:
                continue
            peer_bonus = min(0.08, 0.04 * max(0, len(peer_market_ids) - 1))
            family = _RELATION_MONITOR_FAMILY_BY_TYPE.get(relation_type)
            if family is None:
                continue
            signal_strength = min(0.95, _RELATION_MONITOR_SIGNAL_BASE.get(relation_type, 0.65) + peer_bonus)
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
    return rows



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
