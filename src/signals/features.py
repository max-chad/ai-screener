from __future__ import annotations
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class MarketFeature:
    market_id: str
    token_id: str = ""
    market_slug: str = ""
    question: str = ""
    rules_text: str = ""
    condition_id: str = ""
    outcomes: tuple[str, ...] = ()
    outcome_prices: tuple[float, ...] = ()
    clob_token_ids: tuple[str, ...] = ()
    resolution_source: str = ""
    end_date: str = ""
    event_id: str = ""
    event_slug: str = ""
    event_title: str = ""
    neg_risk: bool = False
    neg_risk_augmented: bool = False
    rules_hash: str = ""
    market_snapshot_ts: str = ""
    book_received_ts: str = ""
    book_ts: str = ""
    rules_snapshot_ts: str = ""
    source_type: str = "missing"
    clarification_seen: bool = False
    revised_data_sensitive: bool = False
    late_resolution_source_exposure: bool = False
    semantic_claim_id: str = ""
    semantic_claim_subject: str = ""
    semantic_claim_comparator: str = "unknown"
    semantic_claim_threshold: str = ""
    semantic_claim_time_scope: str = ""
    semantic_claim_resolution_authority: str = ""
    semantic_claim_confidence: float = 0.0
    semantic_claim_provider: str = ""
    semantic_ambiguity_score: float = 0.0
    semantic_ambiguity_level: str = "low"
    semantic_ambiguity_flags: tuple[str, ...] = ()
    semantic_ambiguity_blocked: bool = False
    semantic_ambiguity_provider: str = ""
    claim_cluster_id: str = ""
    claim_graph_peer_count: int = 0
    claim_graph_peer_market_ids: tuple[str, ...] = ()
    claim_graph_relation_types: tuple[str, ...] = ()
    claim_relation_count: int = 0
    claim_relation_peer_market_ids: tuple[str, ...] = ()
    claim_relation_types: tuple[str, ...] = ()
    reference_price: float | None = None
    volume: float | None = None
    bid_depth_notional: float | None = None
    ask_depth_notional: float | None = None
    book_depth_notional: float | None = None
    bid_book_levels: tuple[tuple[float, float], ...] = ()
    ask_book_levels: tuple[tuple[float, float], ...] = ()
    minimum_tick_size: float | None = None
    minimum_order_size: float | None = None
    seconds_delay: float | None = None
    maker_base_fee: float | None = None
    taker_base_fee: float | None = None
    rewards_min_size: float | None = None
    rewards_max_spread: float | None = None
    clear_book_on_start: bool = False
    market_tags: tuple[str, ...] = ()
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
