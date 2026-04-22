from __future__ import annotations
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class MarketFeature:
    market_id: str
    token_id: str = ""
    market_slug: str = ""
    question: str = ""
    rules_text: str = ""
    resolution_source: str = ""
    end_date: str = ""
    event_id: str = ""
    event_slug: str = ""
    event_title: str = ""
    neg_risk: bool = False
    neg_risk_augmented: bool = False
    semantic_risk_score: float = 0.0
    semantic_risk_level: str = "low"
    semantic_risk_flags: tuple[str, ...] = ()
    semantic_risk_blocked: bool = False
    claim_cluster_id: str = ""
    claim_graph_peer_count: int = 0
    claim_graph_peer_market_ids: tuple[str, ...] = ()
    claim_graph_flags: tuple[str, ...] = ()
    claim_relation_count: int = 0
    claim_relation_peer_market_ids: tuple[str, ...] = ()
    claim_relation_types: tuple[str, ...] = ()
    reference_price: float | None = None
    volume: float | None = None
    oracle_lag_seconds: float | None = None
    dislocation_bps: float | None = None
    spread_bps: float | None = None
    cross_market_gap_bps: float | None = None
    catalyst_lag_seconds: float | None = None
    catalyst_price_move_bps: float | None = None
    orderbook_imbalance_ratio: float | None = None
    liquidity_score: float | None = None
    trade_pressure_ratio: float | None = None
    short_term_momentum_bps: float | None = None
    outcome_parity_gap_bps: float | None = None
