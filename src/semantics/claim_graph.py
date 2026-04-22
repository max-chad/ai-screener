from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, replace

from src.signals.features import MarketFeature

_NORMALIZE_PATTERN = re.compile(r"[^a-z0-9]+")


@dataclass(slots=True, frozen=True)
class ClaimGraphContext:
    claim_cluster_id: str
    claim_graph_peer_count: int
    claim_graph_peer_market_ids: tuple[str, ...]
    claim_graph_relation_types: tuple[str, ...]


def _normalize_fragment(value: object) -> str:
    normalized = str(value or "").strip().lower()
    return _NORMALIZE_PATTERN.sub("-", normalized).strip("-")


def _exact_key(feature: MarketFeature) -> str:
    claim_id = _normalize_fragment(feature.semantic_claim_id)
    if claim_id:
        return f"semantic:{claim_id}"
    return ""


def _near_key(feature: MarketFeature) -> str:
    subject = _normalize_fragment(feature.semantic_claim_subject)
    time_scope = _normalize_fragment(feature.semantic_claim_time_scope)
    authority = _normalize_fragment(feature.semantic_claim_resolution_authority)
    if not (subject and time_scope and authority):
        return ""
    digest = hashlib.sha256(f"{subject}|{time_scope}|{authority}".encode("utf-8")).hexdigest()[:16]
    return f"semantic-subject:{digest}"


def build_claim_graph(features: list[MarketFeature]) -> dict[str, ClaimGraphContext]:
    exact_groups: dict[str, list[MarketFeature]] = defaultdict(list)
    near_groups: dict[str, list[MarketFeature]] = defaultdict(list)
    contexts: dict[str, ClaimGraphContext] = {}

    for feature in features:
        exact_key = _exact_key(feature)
        if exact_key:
            exact_groups[exact_key].append(feature)
            continue
        near_key = _near_key(feature)
        if near_key:
            near_groups[near_key].append(feature)

    for cluster_id, members in exact_groups.items():
        member_ids = tuple(sorted({feature.market_id for feature in members if feature.market_id}))
        for feature in members:
            peer_ids = tuple(market_id for market_id in member_ids if market_id != feature.market_id)
            contexts[feature.market_id] = ClaimGraphContext(
                claim_cluster_id=cluster_id,
                claim_graph_peer_count=len(peer_ids),
                claim_graph_peer_market_ids=peer_ids,
                claim_graph_relation_types=("exact_equivalent",) if peer_ids else (),
            )

    for cluster_id, members in near_groups.items():
        member_ids = tuple(sorted({feature.market_id for feature in members if feature.market_id}))
        if len(member_ids) < 2:
            continue
        for feature in members:
            if feature.market_id in contexts:
                continue
            peer_ids = tuple(market_id for market_id in member_ids if market_id != feature.market_id)
            contexts[feature.market_id] = ClaimGraphContext(
                claim_cluster_id=cluster_id,
                claim_graph_peer_count=len(peer_ids),
                claim_graph_peer_market_ids=peer_ids,
                claim_graph_relation_types=("near_equivalent",) if peer_ids else (),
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
                claim_graph_relation_types=context.claim_graph_relation_types,
            )
        )
    return annotated
