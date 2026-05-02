from __future__ import annotations

from src.semantics.resolution_risk import assess_resolution_risk
from src.semantics.title_rules_divergence import assess_title_rules_divergence
from src.signals.features import MarketFeature



def _safe_float(raw: object, default: float = 0.0) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default



def _risk_level(score: float) -> str:
    if score >= 0.95:
        return "blocked"
    if score >= 0.5:
        return "high"
    if score >= 0.25:
        return "medium"
    return "low"



def _feature_scope(feature: MarketFeature) -> str:
    if feature.outcome_index >= 0:
        if feature.token_id:
            return f"{feature.market_id}:{feature.token_id}"
        return f"{feature.market_id}:outcome-{feature.outcome_index}"
    return feature.market_id


def generate_semantic_risk_monitor_rows(features: list[MarketFeature]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for feature in features:
        feature_scope = _feature_scope(feature)
        resolution_signal = assess_resolution_risk(feature)
        if resolution_signal.risk_score >= 0.25:
            rows.append(
                {
                    "id": f"semantic_resolution_risk_monitor:{feature_scope}",
                    "family": "semantic_resolution_risk_monitor",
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
                    "monitor_only": True,
                    "trade_side": "",
                    "semantic_risk_type": "resolution_risk",
                    "semantic_risk_score": resolution_signal.risk_score,
                    "semantic_risk_level": resolution_signal.risk_level,
                    "semantic_risk_flags": list(resolution_signal.flags),
                    "reference_price": _safe_float(feature.reference_price, 0.0),
                    "spread_bps": _safe_float(feature.spread_bps, 0.0),
                    "liquidity_score": _safe_float(feature.liquidity_score, 0.0),
                    "volume": _safe_float(feature.volume, 0.0),
                    "rule": {
                        "all": [
                            {"feature": "semantic_risk_type", "op": "==", "value": "resolution_risk"},
                            {"feature": "semantic_risk_score", "op": ">=", "value": 0.25},
                        ]
                    },
                }
            )

        divergence_signal = assess_title_rules_divergence(feature)
        if divergence_signal.score >= 0.25:
            rows.append(
                {
                    "id": f"semantic_title_rules_divergence_monitor:{feature_scope}",
                    "family": "semantic_title_rules_divergence_monitor",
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
                    "monitor_only": True,
                    "trade_side": "",
                    "semantic_risk_type": "title_rules_divergence",
                    "semantic_risk_score": divergence_signal.score,
                    "semantic_risk_level": _risk_level(divergence_signal.score),
                    "semantic_risk_flags": list(divergence_signal.flags),
                    "reference_price": _safe_float(feature.reference_price, 0.0),
                    "spread_bps": _safe_float(feature.spread_bps, 0.0),
                    "liquidity_score": _safe_float(feature.liquidity_score, 0.0),
                    "volume": _safe_float(feature.volume, 0.0),
                    "rule": {
                        "all": [
                            {"feature": "semantic_risk_type", "op": "==", "value": "title_rules_divergence"},
                            {"feature": "semantic_risk_score", "op": ">=", "value": 0.25},
                        ]
                    },
                }
            )

    rows.sort(key=lambda row: (str(row.get("family", "")), str(row.get("market_id", "")), str(row.get("id", ""))))
    return rows
