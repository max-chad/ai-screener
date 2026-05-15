from src.signals.hyperliquid_parity import build_hyperliquid_parity_artifact
from src.venues.models import NormalizedOrderBook, NormalizedOutcomeMarket, OutcomeContractKey


def _hl_market(
    *,
    event_id: str = "hyperliquid:HYPE:20260310-1100:34.5:3m",
    outcome_id: int = 42,
    side: int,
    bid: float | None,
    ask: float | None,
    depth: float = 100.0,
    snapshot_ts_ms: int = 1_773_133_100_000,
) -> NormalizedOutcomeMarket:
    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=outcome_id,
        side=side,
        normalized_event_id=event_id,
        underlying="HYPE",
        expiry_ts_utc=1_773_133_200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    bids = [] if bid is None else [{"px": str(bid), "sz": str(depth)}]
    asks = [] if ask is None else [{"px": str(ask), "sz": str(depth)}]
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=bids,
        asks=asks,
        snapshot_ts_ms=snapshot_ts_ms,
    )
    return NormalizedOutcomeMarket.from_contract_key(
        contract_key=key,
        book=book,
        rules_text="class:priceBinary|underlying:HYPE|expiry_ts_utc:1773133200|target_price:34.5|settlement_source:hyperliquid_outcome_meta",
        rules_source="hyperliquid.outcomeMeta",
    )


def test_hyperliquid_parity_reports_buy_all_underround_from_executable_asks_only() -> None:
    side0 = _hl_market(side=0, bid=0.47, ask=0.48)
    side1 = _hl_market(side=1, bid=0.49, ask=0.50)

    artifact = build_hyperliquid_parity_artifact(
        [side0, side1],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["schema"] == "hyperliquid_parity_v1"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["generates_signals"] is False
    assert artifact["all_mids_executable_evidence"] is False
    assert artifact["opportunity_count"] == 1
    assert artifact["opportunity_type_counts"] == {"buy_all_underround": 1}
    assert artifact["max_after_cost_edge_bps"] == 175.5
    assert artifact["total_opportunity_capacity_notional"] == 48.0
    assert artifact["max_opportunity_capacity_notional"] == 48.0
    assert artifact["blocked_count"] == 0
    [row] = artifact["rows"]
    assert row["parity_type"] == "buy_all_underround"
    assert row["paper_trade_allowed"] is True
    assert row["ask_sum"] == 0.98
    assert row["fee_cost"] == 0.00245
    assert row["after_cost_edge"] == 0.01755
    assert row["capacity_notional"] == 48.0
    assert row["price_source"] == "best_bid_ask_depth"


def test_hyperliquid_parity_reports_sell_all_overround_from_executable_bids_only() -> None:
    side0 = _hl_market(side=0, bid=0.53, ask=0.55)
    side1 = _hl_market(side=1, bid=0.52, ask=0.54)

    artifact = build_hyperliquid_parity_artifact(
        [side0, side1],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["opportunity_count"] == 1
    [row] = artifact["rows"]
    assert row["parity_type"] == "sell_all_overround"
    assert row["paper_trade_allowed"] is True
    assert row["bid_sum"] == 1.05
    assert row["fee_cost"] == 0.002625
    assert row["after_cost_edge"] == 0.047375
    assert row["capacity_notional"] == 52.0


def test_hyperliquid_parity_blocks_low_price_books_by_notional_not_units() -> None:
    side0 = _hl_market(side=0, bid=0.14, ask=0.15, depth=100.0)
    side1 = _hl_market(side=1, bid=0.83, ask=0.84, depth=100.0)

    artifact = build_hyperliquid_parity_artifact(
        [side0, side1],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=0.0,
    )

    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"insufficient_capacity": 1}
    assert artifact["blocked_capacity_notional_min"] == 14.0
    assert artifact["blocked_capacity_notional_max"] == 14.0
    [row] = artifact["rows"]
    assert row["capacity_notional"] == 14.0


def test_hyperliquid_parity_blocks_one_sided_stale_wide_or_low_capacity_books() -> None:
    one_sided = build_hyperliquid_parity_artifact(
        [_hl_market(side=0, bid=0.47, ask=None), _hl_market(side=1, bid=0.49, ask=0.50)],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )
    stale = build_hyperliquid_parity_artifact(
        [
            _hl_market(side=0, bid=0.47, ask=0.48, snapshot_ts_ms=1_773_000_000_000),
            _hl_market(side=1, bid=0.49, ask=0.50, snapshot_ts_ms=1_773_133_100_000),
        ],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )
    low_capacity = build_hyperliquid_parity_artifact(
        [_hl_market(side=0, bid=0.47, ask=0.48, depth=5.0), _hl_market(side=1, bid=0.49, ask=0.50, depth=5.0)],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )
    wide = build_hyperliquid_parity_artifact(
        [_hl_market(side=0, bid=0.40, ask=0.48), _hl_market(side=1, bid=0.49, ask=0.50)],
        min_notional=20.0,
        max_spread_bps=500.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert one_sided["opportunity_count"] == 0
    assert one_sided["blocked_reason_counts"] == {"missing_two_sided_book": 1}
    assert stale["blocked_reason_counts"] == {"stale_quote": 1}
    assert low_capacity["blocked_reason_counts"] == {"insufficient_capacity": 1}
    assert wide["blocked_reason_counts"] == {"spread_too_wide": 1}


def test_hyperliquid_parity_does_not_pair_incomplete_sides_or_non_hyperliquid_rows() -> None:
    side0 = _hl_market(side=0, bid=0.47, ask=0.48)
    polymarket_like = NormalizedOutcomeMarket.from_contract_key(
        contract_key=OutcomeContractKey(
            venue="polymarket",
            venue_market_id="pm1",
            venue_token_id="pm-yes",
            normalized_event_id=side0.contract_key.normalized_event_id,
            side="side_1",
            underlying="HYPE",
            expiry_ts_utc=1_773_133_200,
            target_price=34.5,
            settlement_source="hyperliquid_outcome_meta",
            contract_class="priceBinary",
            asset_id="pm-yes",
        ),
        book=side0.book,
        rules_text=side0.rules_text,
        rules_source=side0.rules_source,
    )

    artifact = build_hyperliquid_parity_artifact(
        [side0, polymarket_like],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["pair_count"] == 0
    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_count"] == 0
