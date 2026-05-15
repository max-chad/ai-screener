from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.signals.features import MarketFeature


@dataclass(slots=True, frozen=True)
class HypothesisRule:
    id: str
    family: str
    market_id: str
    token_id: str
    market_slug: str
    question: str
    rules_text: str
    condition_id: str
    outcomes: tuple[str, ...]
    outcome_prices: tuple[float, ...]
    outcome: str
    outcome_index: int
    outcome_side: str
    clob_token_ids: tuple[str, ...]
    event_title: str
    end_date: str
    rules_hash: str
    market_snapshot_ts: str
    rules_snapshot_ts: str
    source_type: str
    clarification_seen: bool
    revised_data_sensitive: bool
    late_resolution_source_exposure: bool
    semantic_claim_id: str
    semantic_claim_subject: str
    semantic_claim_comparator: str
    semantic_claim_threshold: str
    semantic_claim_time_scope: str
    semantic_claim_resolution_authority: str
    semantic_claim_confidence: float
    semantic_claim_provider: str
    semantic_ambiguity_score: float
    semantic_ambiguity_level: str
    semantic_ambiguity_flags: tuple[str, ...]
    semantic_ambiguity_blocked: bool
    semantic_ambiguity_provider: str
    claim_cluster_id: str
    claim_graph_peer_count: int
    claim_graph_peer_market_ids: tuple[str, ...]
    claim_graph_relation_types: tuple[str, ...]
    trade_side: str
    signal_strength: float
    reference_price: float
    spread_bps: float
    bid_depth_notional: float
    ask_depth_notional: float
    book_depth_notional: float
    outcome_parity_gap_bps: float
    bid_book_levels: tuple[tuple[float, float], ...]
    ask_book_levels: tuple[tuple[float, float], ...]
    liquidity_score: float
    volume: float
    rule: dict[str, list[dict[str, Any]]]


def _liquidity_multiplier(liquidity_score: float | None) -> float:
    if liquidity_score is None:
        return 1.0
    if liquidity_score <= 0.15:
        return 1.35
    if liquidity_score <= 0.30:
        return 1.15
    return 1.0


def _scaled_threshold(base: float, liquidity_score: float | None, cap: float | None = None) -> float:
    value = base * _liquidity_multiplier(liquidity_score)
    if cap is not None:
        return min(cap, value)
    return value


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _ratio(value: float | None, baseline: float) -> float:
    if value is None or baseline <= 0:
        return 0.0
    return abs(value) / baseline


def _average_strength(*values: float) -> float:
    usable = [v for v in values if v > 0]
    if not usable:
        return 0.0
    return _clamp01(sum(usable) / len(usable))


def _infer_trade_side(family: str, feature: MarketFeature) -> str:
    if family == "spread_dislocation_mean_reversion":
        if feature.dislocation_bps is None or feature.dislocation_bps == 0:
            return ""
        return "buy" if feature.dislocation_bps < 0 else "sell"
    if family == "cross_market_coupling_divergence":
        if feature.cross_market_gap_bps is None or feature.cross_market_gap_bps == 0:
            return ""
        return "buy" if feature.cross_market_gap_bps < 0 else "sell"
    if family == "catalyst_to_price_lag_window":
        if feature.catalyst_price_move_bps is None or feature.catalyst_price_move_bps == 0:
            return ""
        return "buy" if feature.catalyst_price_move_bps > 0 else "sell"
    if family == "orderbook_imbalance_reversion":
        if feature.orderbook_imbalance_ratio is None or feature.orderbook_imbalance_ratio == 0:
            return ""
        return "sell" if feature.orderbook_imbalance_ratio > 0 else "buy"
    if family == "liquidity_vacuum_dislocation":
        if feature.dislocation_bps is None or feature.dislocation_bps == 0:
            return ""
        return "buy" if feature.dislocation_bps < 0 else "sell"
    if family == "momentum_exhaustion_reversal":
        if feature.short_term_momentum_bps is None or feature.short_term_momentum_bps == 0:
            return ""
        return "sell" if feature.short_term_momentum_bps > 0 else "buy"
    return ""


def _signal_strength(family: str, feature: MarketFeature, *, thresholds: dict[str, float]) -> float:
    if family == "oracle_lag_update_lag":
        return _clamp01(_ratio(feature.oracle_lag_seconds, 240.0))
    if family == "spread_dislocation_mean_reversion":
        return _average_strength(
            _ratio(feature.dislocation_bps, max(1.0, thresholds["dislocation_min"])),
            _ratio(feature.spread_bps, max(1.0, thresholds["spread_min"])),
        )
    if family == "cross_market_coupling_divergence":
        return _clamp01(_ratio(feature.cross_market_gap_bps, 180.0))
    if family == "catalyst_to_price_lag_window":
        return _average_strength(
            _ratio(feature.catalyst_price_move_bps, 30.0),
            _ratio(feature.catalyst_lag_seconds, 90.0),
        )
    if family == "orderbook_imbalance_reversion":
        return _average_strength(
            _ratio(feature.orderbook_imbalance_ratio, max(0.01, thresholds["imbalance_min"])),
            _ratio(feature.spread_bps, max(1.0, thresholds["spread_for_imbalance_min"])),
        )
    if family == "liquidity_vacuum_dislocation":
        liquidity_gap = 0.0
        if feature.liquidity_score is not None:
            liquidity_gap = max(0.0, 0.25 - feature.liquidity_score) / 0.25
        return _average_strength(
            liquidity_gap,
            _ratio(feature.dislocation_bps, max(1.0, thresholds["liquidity_vacuum_dislocation_min"])),
        )
    if family == "momentum_exhaustion_reversal":
        return _average_strength(
            _ratio(feature.short_term_momentum_bps, max(1.0, thresholds["momentum_min"])),
            _ratio(feature.trade_pressure_ratio, max(0.01, thresholds["pressure_min"])),
        )
    if family == "outcome_parity_mispricing":
        return _clamp01(_ratio(feature.outcome_parity_gap_bps, 60.0))
    return 0.0


def _append_rule(
    out: list[HypothesisRule],
    *,
    feature: MarketFeature,
    rule_id: str,
    family: str,
    rule: dict[str, list[dict[str, Any]]],
    thresholds: dict[str, float],
) -> None:
    out.append(
        HypothesisRule(
            id=rule_id,
            family=family,
            market_id=feature.market_id,
            token_id=feature.token_id,
            market_slug=feature.market_slug,
            question=feature.question,
            rules_text=feature.rules_text,
            condition_id=feature.condition_id,
            outcomes=feature.outcomes,
            outcome_prices=feature.outcome_prices,
            outcome=feature.outcome,
            outcome_index=feature.outcome_index,
            outcome_side=feature.outcome_side,
            clob_token_ids=feature.clob_token_ids,
            event_title=feature.event_title,
            end_date=feature.end_date,
            rules_hash=feature.rules_hash,
            market_snapshot_ts=feature.market_snapshot_ts,
            rules_snapshot_ts=feature.rules_snapshot_ts,
            source_type=feature.source_type,
            clarification_seen=feature.clarification_seen,
            revised_data_sensitive=feature.revised_data_sensitive,
            late_resolution_source_exposure=feature.late_resolution_source_exposure,
            semantic_claim_id=feature.semantic_claim_id,
            semantic_claim_subject=feature.semantic_claim_subject,
            semantic_claim_comparator=feature.semantic_claim_comparator,
            semantic_claim_threshold=feature.semantic_claim_threshold,
            semantic_claim_time_scope=feature.semantic_claim_time_scope,
            semantic_claim_resolution_authority=feature.semantic_claim_resolution_authority,
            semantic_claim_confidence=float(feature.semantic_claim_confidence or 0.0),
            semantic_claim_provider=feature.semantic_claim_provider,
            semantic_ambiguity_score=float(feature.semantic_ambiguity_score or 0.0),
            semantic_ambiguity_level=feature.semantic_ambiguity_level,
            semantic_ambiguity_flags=feature.semantic_ambiguity_flags,
            semantic_ambiguity_blocked=feature.semantic_ambiguity_blocked,
            semantic_ambiguity_provider=feature.semantic_ambiguity_provider,
            claim_cluster_id=feature.claim_cluster_id,
            claim_graph_peer_count=feature.claim_graph_peer_count,
            claim_graph_peer_market_ids=feature.claim_graph_peer_market_ids,
            claim_graph_relation_types=feature.claim_graph_relation_types,
            trade_side=_infer_trade_side(family, feature),
            signal_strength=_signal_strength(family, feature, thresholds=thresholds),
            reference_price=float(feature.reference_price or 0.0),
            spread_bps=float(feature.spread_bps or 0.0),
            bid_depth_notional=float(feature.bid_depth_notional or 0.0),
            ask_depth_notional=float(feature.ask_depth_notional or 0.0),
            book_depth_notional=float(feature.book_depth_notional or 0.0),
            outcome_parity_gap_bps=float(feature.outcome_parity_gap_bps or 0.0),
            bid_book_levels=feature.bid_book_levels,
            ask_book_levels=feature.ask_book_levels,
            liquidity_score=float(feature.liquidity_score or 0.0),
            volume=float(feature.volume or 0.0),
            rule=rule,
        )
    )


def _hypothesis_scope(feature: MarketFeature) -> str:
    if feature.token_id:
        return f"{feature.market_id}:{feature.token_id}"
    if feature.outcome_index is not None and feature.outcome_index >= 0:
        return f"{feature.market_id}:outcome-{feature.outcome_index}"
    return feature.market_id


def generate_hypotheses(features: list[MarketFeature]) -> list[dict[str, Any]]:
    out: list[HypothesisRule] = []
    for f in features:
        scope = _hypothesis_scope(f)
        spread_min = _scaled_threshold(5, f.liquidity_score)
        dislocation_min = _scaled_threshold(80, f.liquidity_score)
        imbalance_min = _scaled_threshold(0.60, f.liquidity_score, cap=0.95)
        spread_for_imbalance_min = _scaled_threshold(4, f.liquidity_score)
        momentum_min = _scaled_threshold(40, f.liquidity_score)
        pressure_min = _scaled_threshold(0.60, f.liquidity_score, cap=0.95)
        liquidity_vacuum_dislocation_min = _scaled_threshold(60, f.liquidity_score)
        thresholds = {
            "spread_min": spread_min,
            "dislocation_min": dislocation_min,
            "imbalance_min": imbalance_min,
            "spread_for_imbalance_min": spread_for_imbalance_min,
            "momentum_min": momentum_min,
            "pressure_min": pressure_min,
            "liquidity_vacuum_dislocation_min": liquidity_vacuum_dislocation_min,
        }

        if f.oracle_lag_seconds is not None and f.oracle_lag_seconds >= 120:
            _append_rule(
                out,
                feature=f,
                rule_id=f"oracle-lag:{scope}",
                family="oracle_lag_update_lag",
                rule={"all": [{"feature": "oracle_lag_seconds", "op": ">=", "value": 120}]},
                thresholds=thresholds,
            )
        if (
            f.spread_bps is not None
            and f.dislocation_bps is not None
            and f.spread_bps >= spread_min
            and abs(f.dislocation_bps) >= dislocation_min
        ):
            _append_rule(
                out,
                feature=f,
                rule_id=f"spread-mr:{scope}",
                family="spread_dislocation_mean_reversion",
                rule={"all": [
                    {"feature": "spread_bps", "op": ">=", "value": spread_min},
                    {"feature": "abs(dislocation_bps)", "op": ">=", "value": dislocation_min},
                ]},
                thresholds=thresholds,
            )
        if f.cross_market_gap_bps is not None and abs(f.cross_market_gap_bps) >= 90:
            _append_rule(
                out,
                feature=f,
                rule_id=f"cross-div:{scope}",
                family="cross_market_coupling_divergence",
                rule={"all": [{"feature": "abs(cross_market_gap_bps)", "op": ">=", "value": 90}]},
                thresholds=thresholds,
            )
        if f.catalyst_lag_seconds is not None and f.catalyst_price_move_bps is not None and 5 <= f.catalyst_lag_seconds <= 90 and abs(f.catalyst_price_move_bps) >= 15:
            _append_rule(
                out,
                feature=f,
                rule_id=f"cat-lag:{scope}",
                family="catalyst_to_price_lag_window",
                rule={"all": [
                    {"feature": "catalyst_lag_seconds", "op": "between", "value": [5, 90]},
                    {"feature": "abs(catalyst_price_move_bps)", "op": ">=", "value": 15},
                ]},
                thresholds=thresholds,
            )
        if (
            f.orderbook_imbalance_ratio is not None
            and f.spread_bps is not None
            and abs(f.orderbook_imbalance_ratio) >= imbalance_min
            and f.spread_bps >= spread_for_imbalance_min
        ):
            _append_rule(
                out,
                feature=f,
                rule_id=f"ob-imbalance:{scope}",
                family="orderbook_imbalance_reversion",
                rule={"all": [
                    {"feature": "abs(orderbook_imbalance_ratio)", "op": ">=", "value": imbalance_min},
                    {"feature": "spread_bps", "op": ">=", "value": spread_for_imbalance_min},
                ]},
                thresholds=thresholds,
            )
        if (
            f.liquidity_score is not None
            and f.dislocation_bps is not None
            and f.liquidity_score <= 0.25
            and abs(f.dislocation_bps) >= liquidity_vacuum_dislocation_min
        ):
            _append_rule(
                out,
                feature=f,
                rule_id=f"liq-vacuum:{scope}",
                family="liquidity_vacuum_dislocation",
                rule={"all": [
                    {"feature": "liquidity_score", "op": "<=", "value": 0.25},
                    {"feature": "abs(dislocation_bps)", "op": ">=", "value": liquidity_vacuum_dislocation_min},
                ]},
                thresholds=thresholds,
            )
        if (
            f.short_term_momentum_bps is not None
            and f.trade_pressure_ratio is not None
            and abs(f.short_term_momentum_bps) >= momentum_min
            and abs(f.trade_pressure_ratio) >= pressure_min
        ):
            _append_rule(
                out,
                feature=f,
                rule_id=f"momentum-exhaust:{scope}",
                family="momentum_exhaustion_reversal",
                rule={"all": [
                    {"feature": "abs(short_term_momentum_bps)", "op": ">=", "value": momentum_min},
                    {"feature": "abs(trade_pressure_ratio)", "op": ">=", "value": pressure_min},
                ]},
                thresholds=thresholds,
            )
        if f.outcome_parity_gap_bps is not None and abs(f.outcome_parity_gap_bps) >= 30:
            _append_rule(
                out,
                feature=f,
                rule_id=f"parity-gap:{scope}",
                family="outcome_parity_mispricing",
                rule={"all": [{"feature": "abs(outcome_parity_gap_bps)", "op": ">=", "value": 30}]},
                thresholds=thresholds,
            )

    family_order = {
        "oracle_lag_update_lag": 0,
        "spread_dislocation_mean_reversion": 1,
        "cross_market_coupling_divergence": 2,
        "catalyst_to_price_lag_window": 3,
        "orderbook_imbalance_reversion": 4,
        "liquidity_vacuum_dislocation": 5,
        "momentum_exhaustion_reversal": 6,
        "outcome_parity_mispricing": 7,
    }
    out.sort(key=lambda h: (family_order.get(h.family, 99), h.market_id, h.id))
    return [
        {
            "id": h.id,
            "family": h.family,
            "market_id": h.market_id,
            "token_id": h.token_id,
            "market_slug": h.market_slug,
            "question": h.question,
            "rules_text": h.rules_text,
            "condition_id": h.condition_id,
            "outcomes": list(h.outcomes),
            "outcome_prices": list(h.outcome_prices),
            "outcome": h.outcome,
            "outcome_index": h.outcome_index,
            "outcome_side": h.outcome_side,
            "clob_token_ids": list(h.clob_token_ids),
            "event_title": h.event_title,
            "end_date": h.end_date,
            "rules_hash": h.rules_hash,
            "market_snapshot_ts": h.market_snapshot_ts,
            "rules_snapshot_ts": h.rules_snapshot_ts,
            "source_type": h.source_type,
            "clarification_seen": h.clarification_seen,
            "revised_data_sensitive": h.revised_data_sensitive,
            "late_resolution_source_exposure": h.late_resolution_source_exposure,
            "semantic_claim_id": h.semantic_claim_id,
            "semantic_claim_subject": h.semantic_claim_subject,
            "semantic_claim_comparator": h.semantic_claim_comparator,
            "semantic_claim_threshold": h.semantic_claim_threshold,
            "semantic_claim_time_scope": h.semantic_claim_time_scope,
            "semantic_claim_resolution_authority": h.semantic_claim_resolution_authority,
            "semantic_claim_confidence": h.semantic_claim_confidence,
            "semantic_claim_provider": h.semantic_claim_provider,
            "semantic_ambiguity_score": h.semantic_ambiguity_score,
            "semantic_ambiguity_level": h.semantic_ambiguity_level,
            "semantic_ambiguity_flags": list(h.semantic_ambiguity_flags),
            "semantic_ambiguity_blocked": h.semantic_ambiguity_blocked,
            "semantic_ambiguity_provider": h.semantic_ambiguity_provider,
            "claim_cluster_id": h.claim_cluster_id,
            "claim_graph_peer_count": h.claim_graph_peer_count,
            "claim_graph_peer_market_ids": list(h.claim_graph_peer_market_ids),
            "claim_graph_relation_types": list(h.claim_graph_relation_types),
            "trade_side": h.trade_side,
            "signal_strength": h.signal_strength,
            "reference_price": h.reference_price,
            "spread_bps": h.spread_bps,
            "bid_depth_notional": h.bid_depth_notional,
            "ask_depth_notional": h.ask_depth_notional,
            "book_depth_notional": h.book_depth_notional,
            "outcome_parity_gap_bps": round(h.outcome_parity_gap_bps, 6),
            "bid_book_levels": [list(level) for level in h.bid_book_levels],
            "ask_book_levels": [list(level) for level in h.ask_book_levels],
            "liquidity_score": h.liquidity_score,
            "volume": h.volume,
            "rule": h.rule,
        }
        for h in out
    ]
