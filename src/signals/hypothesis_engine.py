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


def generate_hypotheses(features: list[MarketFeature]) -> list[dict[str, Any]]:
    out: list[HypothesisRule] = []
    for f in features:
        spread_min = _scaled_threshold(5, f.liquidity_score)
        dislocation_min = _scaled_threshold(80, f.liquidity_score)
        imbalance_min = _scaled_threshold(0.60, f.liquidity_score, cap=0.95)
        spread_for_imbalance_min = _scaled_threshold(4, f.liquidity_score)
        momentum_min = _scaled_threshold(40, f.liquidity_score)
        pressure_min = _scaled_threshold(0.60, f.liquidity_score, cap=0.95)
        liquidity_vacuum_dislocation_min = _scaled_threshold(60, f.liquidity_score)

        if f.oracle_lag_seconds is not None and f.oracle_lag_seconds >= 120:
            out.append(HypothesisRule(
                id=f"oracle-lag:{f.market_id}", family="oracle_lag_update_lag", market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [{"feature": "oracle_lag_seconds", "op": ">=", "value": 120}]},
            ))
        if (
            f.spread_bps is not None
            and f.dislocation_bps is not None
            and f.spread_bps >= spread_min
            and abs(f.dislocation_bps) >= dislocation_min
        ):
            out.append(HypothesisRule(
                id=f"spread-mr:{f.market_id}", family="spread_dislocation_mean_reversion", market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [
                    {"feature": "spread_bps", "op": ">=", "value": spread_min},
                    {"feature": "abs(dislocation_bps)", "op": ">=", "value": dislocation_min},
                ]},
            ))
        if f.cross_market_gap_bps is not None and abs(f.cross_market_gap_bps) >= 90:
            out.append(HypothesisRule(
                id=f"cross-div:{f.market_id}", family="cross_market_coupling_divergence", market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [{"feature": "abs(cross_market_gap_bps)", "op": ">=", "value": 90}]},
            ))
        if f.catalyst_lag_seconds is not None and f.catalyst_price_move_bps is not None and 5 <= f.catalyst_lag_seconds <= 90 and abs(f.catalyst_price_move_bps) >= 15:
            out.append(HypothesisRule(
                id=f"cat-lag:{f.market_id}", family="catalyst_to_price_lag_window", market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [{"feature": "catalyst_lag_seconds", "op": "between", "value": [5, 90]}, {"feature": "abs(catalyst_price_move_bps)", "op": ">=", "value": 15}]},
            ))
        if (
            f.orderbook_imbalance_ratio is not None
            and f.spread_bps is not None
            and abs(f.orderbook_imbalance_ratio) >= imbalance_min
            and f.spread_bps >= spread_for_imbalance_min
        ):
            out.append(HypothesisRule(
                id=f"ob-imbalance:{f.market_id}",
                family="orderbook_imbalance_reversion",
                market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [
                    {"feature": "abs(orderbook_imbalance_ratio)", "op": ">=", "value": imbalance_min},
                    {"feature": "spread_bps", "op": ">=", "value": spread_for_imbalance_min},
                ]},
            ))
        if (
            f.liquidity_score is not None
            and f.dislocation_bps is not None
            and f.liquidity_score <= 0.25
            and abs(f.dislocation_bps) >= liquidity_vacuum_dislocation_min
        ):
            out.append(HypothesisRule(
                id=f"liq-vacuum:{f.market_id}",
                family="liquidity_vacuum_dislocation",
                market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [
                    {"feature": "liquidity_score", "op": "<=", "value": 0.25},
                    {"feature": "abs(dislocation_bps)", "op": ">=", "value": liquidity_vacuum_dislocation_min},
                ]},
            ))
        if (
            f.short_term_momentum_bps is not None
            and f.trade_pressure_ratio is not None
            and abs(f.short_term_momentum_bps) >= momentum_min
            and abs(f.trade_pressure_ratio) >= pressure_min
        ):
            out.append(HypothesisRule(
                id=f"momentum-exhaust:{f.market_id}",
                family="momentum_exhaustion_reversal",
                market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [
                    {"feature": "abs(short_term_momentum_bps)", "op": ">=", "value": momentum_min},
                    {"feature": "abs(trade_pressure_ratio)", "op": ">=", "value": pressure_min},
                ]},
            ))
        if f.outcome_parity_gap_bps is not None and abs(f.outcome_parity_gap_bps) >= 30:
            out.append(HypothesisRule(
                id=f"parity-gap:{f.market_id}",
                family="outcome_parity_mispricing",
                market_id=f.market_id,
                token_id=f.token_id,
                rule={"all": [{"feature": "abs(outcome_parity_gap_bps)", "op": ">=", "value": 30}]},
            ))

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
        {"id": h.id, "family": h.family, "market_id": h.market_id, "token_id": h.token_id, "rule": h.rule}
        for h in out
    ]
