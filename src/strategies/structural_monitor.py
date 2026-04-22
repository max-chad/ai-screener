from __future__ import annotations

from src.signals.features import MarketFeature

_RELATION_MONITOR_FAMILY = {
    "exact_equivalent": "structural_exact_equivalent_monitor",
    "near_equivalent": "structural_near_equivalent_monitor",
}
_RELATION_MONITOR_SIGNAL_BASE = {
    "exact_equivalent": 0.74,
    "near_equivalent": 0.68,
}


def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default



def generate_structural_monitor_rows(features: list[MarketFeature]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for feature in features:
        peer_ids = [str(market_id).strip() for market_id in feature.claim_graph_peer_market_ids if str(market_id).strip()]
        if not peer_ids:
            continue
        for relation_type in sorted({str(token).strip() for token in feature.claim_graph_relation_types if str(token).strip()}):
            family = _RELATION_MONITOR_FAMILY.get(relation_type)
            if family is None:
                continue
            peer_bonus = min(0.08, 0.02 * max(0, len(peer_ids) - 1))
            signal_strength = min(0.95, _RELATION_MONITOR_SIGNAL_BASE.get(relation_type, 0.65) + peer_bonus)
            rows.append(
                {
                    "id": f"{family}:{feature.market_id}",
                    "family": family,
                    "market_id": feature.market_id,
                    "token_id": feature.token_id,
                    "claim_cluster_id": feature.claim_cluster_id,
                    "claim_graph_peer_count": len(peer_ids),
                    "claim_graph_peer_market_ids": list(peer_ids),
                    "claim_graph_relation_types": [relation_type],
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
                            {"feature": "claim_graph_peer_count", "op": ">=", "value": 1},
                            {"feature": "claim_relation_type", "op": "==", "value": relation_type},
                        ]
                    },
                }
            )
    rows.sort(key=lambda row: (str(row.get("family", "")), str(row.get("market_id", "")), str(row.get("id", ""))))
    return rows
