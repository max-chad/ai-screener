from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from src.signals.features import MarketFeature

_CLUSTER_NORMALIZE_PATTERN = re.compile(r"[^a-z0-9]+")


@dataclass(slots=True, frozen=True)
class ClaimGraphContext:
    claim_cluster_id: str
    claim_graph_peer_count: int
    claim_graph_peer_market_ids: tuple[str, ...]
    claim_graph_flags: tuple[str, ...]



def _normalize_fragment(value: object) -> str:
    normalized = str(value or "").strip().lower()
    normalized = _CLUSTER_NORMALIZE_PATTERN.sub("-", normalized).strip("-")
    return normalized



def _identifier_keys(feature: MarketFeature) -> tuple[str, ...]:
    keys: list[str] = []
    if feature.event_id.strip():
        keys.append(f"event:{feature.event_id.strip()}")
    normalized_slug = _normalize_fragment(feature.event_slug)
    if normalized_slug:
        keys.append(f"event-slug:{normalized_slug}")
    normalized_title = _normalize_fragment(feature.event_title)
    if normalized_title:
        keys.append(f"event-title:{normalized_title}")
    if not keys:
        keys.append(f"market:{feature.market_id}")
    return tuple(dict.fromkeys(keys))



def _preferred_cluster_id(identifier_keys: set[str], market_id: str) -> str:
    for prefix in ("event:", "event-slug:", "event-title:", "market:"):
        candidates = sorted(key for key in identifier_keys if key.startswith(prefix))
        if candidates:
            return candidates[0]
    return f"market:{market_id}"



def build_claim_graph(features: list[MarketFeature]) -> dict[str, ClaimGraphContext]:
    parent: dict[str, str] = {feature.market_id: feature.market_id for feature in features}

    def _find(market_id: str) -> str:
        root = parent[market_id]
        while parent[root] != root:
            root = parent[root]
        while parent[market_id] != market_id:
            next_market_id = parent[market_id]
            parent[market_id] = root
            market_id = next_market_id
        return root

    def _union(left: str, right: str) -> None:
        left_root = _find(left)
        right_root = _find(right)
        if left_root == right_root:
            return
        if left_root < right_root:
            parent[right_root] = left_root
        else:
            parent[left_root] = right_root

    identifier_to_market_ids: dict[str, list[str]] = defaultdict(list)
    for feature in features:
        for identifier_key in _identifier_keys(feature):
            identifier_to_market_ids[identifier_key].append(feature.market_id)

    for market_ids in identifier_to_market_ids.values():
        if len(market_ids) < 2:
            continue
        anchor = market_ids[0]
        for market_id in market_ids[1:]:
            _union(anchor, market_id)

    component_members: dict[str, list[MarketFeature]] = defaultdict(list)
    component_identifier_keys: dict[str, set[str]] = defaultdict(set)
    for feature in features:
        root = _find(feature.market_id)
        component_members[root].append(feature)
        component_identifier_keys[root].update(_identifier_keys(feature))

    contexts: dict[str, ClaimGraphContext] = {}
    for root, members in component_members.items():
        member_ids = tuple(sorted({feature.market_id for feature in members if feature.market_id}))
        cluster_has_neg_risk = any(feature.neg_risk or feature.neg_risk_augmented for feature in members)
        cluster_id = _preferred_cluster_id(component_identifier_keys[root], root)
        for feature in members:
            peer_ids = tuple(market_id for market_id in member_ids if market_id != feature.market_id)
            flags: list[str] = []
            if peer_ids:
                flags.append("event_cluster_multi_market")
            if cluster_has_neg_risk:
                flags.append("event_cluster_neg_risk")
            contexts[feature.market_id] = ClaimGraphContext(
                claim_cluster_id=cluster_id,
                claim_graph_peer_count=len(peer_ids),
                claim_graph_peer_market_ids=peer_ids,
                claim_graph_flags=tuple(flags),
            )
    return contexts



def annotate_claim_graph(features: list[MarketFeature]) -> list[MarketFeature]:
    contexts = build_claim_graph(features)
    annotated: list[MarketFeature] = []
    for feature in features:
        context = contexts.get(feature.market_id)
        if context is None:
            annotated.append(feature)
            continue
        annotated.append(
            replace(
                feature,
                claim_cluster_id=context.claim_cluster_id,
                claim_graph_peer_count=context.claim_graph_peer_count,
                claim_graph_peer_market_ids=context.claim_graph_peer_market_ids,
                claim_graph_flags=context.claim_graph_flags,
            )
        )
    return annotated
