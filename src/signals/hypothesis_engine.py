from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.signals.features import MarketFeature


@dataclass(slots=True, frozen=True)
class HypothesisRule:
    id: str
    family: str
    market_id: str
    rule: dict[str, list[dict[str, Any]]]


def generate_hypotheses(features: list[MarketFeature]) -> list[dict[str, Any]]:
    out: list[HypothesisRule] = []
    for f in features:
        if f.oracle_lag_seconds is not None and f.oracle_lag_seconds >= 120:
            out.append(HypothesisRule(
                id=f"oracle-lag:{f.market_id}", family="oracle_lag_update_lag", market_id=f.market_id,
                rule={"all": [{"feature": "oracle_lag_seconds", "op": ">=", "value": 120}]},
            ))
        if f.spread_bps is not None and f.dislocation_bps is not None and f.spread_bps >= 5 and abs(f.dislocation_bps) >= 80:
            out.append(HypothesisRule(
                id=f"spread-mr:{f.market_id}", family="spread_dislocation_mean_reversion", market_id=f.market_id,
                rule={"all": [{"feature": "spread_bps", "op": ">=", "value": 5}, {"feature": "abs(dislocation_bps)", "op": ">=", "value": 80}]},
            ))
        if f.cross_market_gap_bps is not None and abs(f.cross_market_gap_bps) >= 90:
            out.append(HypothesisRule(
                id=f"cross-div:{f.market_id}", family="cross_market_coupling_divergence", market_id=f.market_id,
                rule={"all": [{"feature": "abs(cross_market_gap_bps)", "op": ">=", "value": 90}]},
            ))
        if f.catalyst_lag_seconds is not None and f.catalyst_price_move_bps is not None and 5 <= f.catalyst_lag_seconds <= 90 and abs(f.catalyst_price_move_bps) >= 15:
            out.append(HypothesisRule(
                id=f"cat-lag:{f.market_id}", family="catalyst_to_price_lag_window", market_id=f.market_id,
                rule={"all": [{"feature": "catalyst_lag_seconds", "op": "between", "value": [5, 90]}, {"feature": "abs(catalyst_price_move_bps)", "op": ">=", "value": 15}]},
            ))
    family_order = {
        "oracle_lag_update_lag": 0,
        "spread_dislocation_mean_reversion": 1,
        "cross_market_coupling_divergence": 2,
        "catalyst_to_price_lag_window": 3,
    }
    out.sort(key=lambda h: (family_order.get(h.family, 99), h.market_id, h.id))
    return [{"id": h.id, "family": h.family, "market_id": h.market_id, "rule": h.rule} for h in out]
