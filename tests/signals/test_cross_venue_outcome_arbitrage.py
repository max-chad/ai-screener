from src.signals.cross_venue_outcome_arbitrage import build_cross_venue_outcome_arbitrage_artifact
from src.venues.models import NormalizedOrderBook, NormalizedOutcomeMarket, OutcomeContractKey


def _market(
    *,
    venue: str,
    side: str,
    bid: float | None,
    ask: float | None,
    depth: float = 100.0,
    snapshot_ts_ms: int = 1_773_133_100_000,
    settlement_source: str | None = "official_exchange_settlement",
    rules_text: str = "Resolves against the official exchange mark at expiry.",
    rules_source: str = "official_rules",
    underlying: str | None = "HYPE",
    contract_class: str | None = "priceBinary",
    target: float | None = 34.5,
    source_context: dict[str, str] | None = None,
) -> NormalizedOutcomeMarket:
    asset_id = f"{venue}-{side}"
    book = NormalizedOrderBook.from_levels(
        venue=venue,
        asset_id=asset_id,
        bids=[] if bid is None else [{"price": str(bid), "size": str(depth)}],
        asks=[] if ask is None else [{"price": str(ask), "size": str(depth)}],
        snapshot_ts_ms=snapshot_ts_ms,
    )
    key = OutcomeContractKey(
        venue=venue,
        venue_market_id=f"{venue}-market",
        venue_token_id=asset_id,
        normalized_event_id=f"{venue}:HYPE:20260310-1100:34.5",
        side=side,
        underlying=underlying,
        expiry_ts_utc=1_773_133_200,
        target_price=target,
        settlement_source=settlement_source,
        contract_class=contract_class,
        asset_id=asset_id,
    )
    return NormalizedOutcomeMarket.from_contract_key(
        contract_key=key,
        book=book,
        rules_text=rules_text,
        rules_source=rules_source,
        source_context=source_context,
    )


def test_cross_venue_outcome_arbitrage_reports_exact_buy_low_sell_high_only() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
        fee_state="market_fee",
        fee_source_url_or_artifact="artifacts/fees/polymarket-market-fees.json",
        fee_last_verified_at="2026-05-14T00:00:00Z",
    )

    assert artifact["schema"] == "cross_venue_outcome_arbitrage_v1"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["generates_signals"] is False
    assert artifact["all_mids_executable_evidence"] is False
    assert artifact["requires_exact_equivalence"] is True
    assert artifact["pair_count"] == 1
    assert artifact["exact_pair_count"] == 1
    assert artifact["opportunity_count"] == 1
    assert artifact["blocked_count"] == 0
    [row] = artifact["rows"]
    assert row["paper_trade_allowed"] is True
    assert row["arbitrage_type"] == "buy_left_sell_right"
    assert row["buy_venue"] == "polymarket"
    assert row["sell_venue"] == "hyperliquid"
    assert row["buy_price"] == 0.48
    assert row["sell_price"] == 0.52
    assert row["fee_cost"] == 0.0025
    assert row["after_cost_edge"] == 0.0375
    assert row["capacity_notional"] == 48.0
    assert row["equivalence_class"] == "EXACT"
    assert row["price_source"] == "best_bid_ask_depth"
    assert row["fee_state"] == "market_fee"
    assert row["fee_bps"] == 25.0
    assert row["fee_source"] == "artifacts/fees/polymarket-market-fees.json"
    assert row["fee_provenance_ready"] is True
    assert row["fee_provenance_reason"] == "ready"
    assert row["fee_mechanics"]["fee_side"] == "taker"
    assert row["fee_mechanics"]["fee_source_url_or_artifact"] == "artifacts/fees/polymarket-market-fees.json"
    assert row["fee_mechanics"]["fee_last_verified_at"] == "2026-05-14T00:00:00Z"
    assert row["quote_freshness_ready"] is True
    assert row["quote_age_seconds"] == 10.0
    assert row["max_quote_age_seconds"] == 120.0


def test_cross_venue_outcome_arbitrage_fallback_fee_blocks_opportunity_readiness() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
        fee_state="fallback_fee",
    )

    assert artifact["fee_state"] == "fallback_fee"
    assert artifact["fee_provenance_ready"] is False
    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"fallback_fee": 1}
    [row] = artifact["rows"]
    assert row["paper_trade_allowed"] is False
    assert row["blocked_reason"] == "fallback_fee"
    assert row["fee_state"] == "fallback_fee"
    assert row["fee_source"] == "fallback_config"
    assert row["fee_provenance_ready"] is False
    assert row["fee_provenance_reason"] == "fallback_fee_blocks_ev"


def test_cross_venue_outcome_arbitrage_reports_non_exact_reason_samples() -> None:
    polymarket = _market(
        venue="polymarket",
        side="yes",
        bid=0.47,
        ask=0.48,
        source_context={
            "question": "Will Bitcoin be above $100,000 on December 31?",
            "title": "BTC year-end price",
            "slug": "bitcoin-above-100000-december-31",
        },
    )
    hyperliquid = _market(
        venue="hyperliquid",
        side="side_0",
        bid=0.52,
        ask=0.53,
        underlying=None,
        target=None,
        settlement_source=None,
    )

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
        fee_state="market_fee",
        fee_source_url_or_artifact="artifacts/fees/polymarket-market-fees.json",
        fee_last_verified_at="2026-05-14T00:00:00Z",
    )

    samples = artifact["non_exact_reason_samples"]
    assert set(samples) >= {"missing_underlying", "missing_target_price", "missing_settlement_source"}
    sample = samples["missing_underlying"][0]
    assert sample["advisory_only"] is True
    assert sample["not_for_runtime_policy"] is True
    assert sample["reason"] == "missing_underlying"
    assert sample["left"]["venue"] == "polymarket"
    assert sample["right"]["venue"] == "hyperliquid"
    assert sample["right"]["underlying"] is None
    assert sample["left"]["question"] == "Will Bitcoin be above $100,000 on December 31?"
    assert sample["left"]["title"] == "BTC year-end price"
    assert sample["left"]["slug"] == "bitcoin-above-100000-december-31"
    assert "rules_text" not in sample["left"]
    assert len(samples["missing_target_price"]) == 1


def test_cross_venue_outcome_arbitrage_missing_fee_default_blocks_opportunity_readiness() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["fee_state"] == "missing_fee"
    assert artifact["fee_provenance_ready"] is False
    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"missing_fee": 1}
    [row] = artifact["rows"]
    assert row["paper_trade_allowed"] is False
    assert row["blocked_reason"] == "missing_fee"


def test_cross_venue_outcome_arbitrage_rejects_malformed_fee_source_or_timestamp() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
        fee_state="market_fee",
        fee_source_url_or_artifact="not-a-url-or-artifact",
        fee_last_verified_at="not-a-timestamp",
    )

    assert artifact["fee_provenance_ready"] is False
    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"market_fee": 1}
    [row] = artifact["rows"]
    assert row["paper_trade_allowed"] is False
    assert row["blocked_reason"] == "market_fee"
    assert row["fee_provenance_ready"] is False
    assert row["fee_provenance_reason"] == "fee_metadata_missing_or_unverified"


def test_cross_venue_outcome_arbitrage_price_aware_fee_does_not_charge_on_units_only() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.01, ask=0.02, depth=10_000.0)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.04, ask=0.05, depth=10_000.0)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=20_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=100.0,
        fee_state="market_fee",
        fee_source_url_or_artifact="artifacts/fees/polymarket-market-fees.json",
        fee_last_verified_at="2026-05-14T00:00:00Z",
    )

    [row] = artifact["rows"]
    assert row["paper_trade_allowed"] is True
    assert row["fee_cost"] == 0.0006
    assert row["after_cost_edge"] == 0.0194
    assert row["capacity_notional"] == 200.0


def test_cross_venue_outcome_arbitrage_blocks_low_price_books_by_notional_not_units() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.14, ask=0.15, depth=100.0)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.20, ask=0.21, depth=100.0)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=0.0,
    )

    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"insufficient_capacity": 1}
    [row] = artifact["rows"]
    assert row["capacity_notional"] == 14.0


def test_cross_venue_outcome_arbitrage_blocks_non_exact_equivalence_even_when_prices_cross() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48, settlement_source="polymarket_rules")
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53, settlement_source="hyperliquid_outcome_meta")

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocked_reason_counts"] == {"settlement_source_mismatch": 1}
    assert artifact["non_exact_reason_counts"] == {"settlement_source_mismatch": 1}
    [row] = artifact["rows"]
    assert row["paper_trade_allowed"] is False
    assert row["equivalence_class"] == "SOURCE_MISMATCH"
    assert row["blocked_reason"] == "settlement_source_mismatch"


def test_cross_venue_outcome_arbitrage_prioritizes_equivalence_for_diagnostics() -> None:
    polymarket = _market(
        venue="polymarket",
        side="yes",
        bid=0.40,
        ask=0.80,
        snapshot_ts_ms=1_773_000_000_000,
        settlement_source="polymarket_rules",
    )
    hyperliquid = _market(
        venue="hyperliquid",
        side="side_0",
        bid=0.52,
        ask=0.53,
        depth=0.1,
        settlement_source="hyperliquid_outcome_meta",
    )

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"settlement_source_mismatch": 1}
    [row] = artifact["rows"]
    assert row["equivalence_class"] == "SOURCE_MISMATCH"
    assert row["blocked_reason"] == "settlement_source_mismatch"


def test_cross_venue_outcome_arbitrage_reports_specific_non_exact_reasons() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48, settlement_source=None)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"missing_settlement_source": 1}
    assert artifact["non_exact_reason_counts"] == {"missing_settlement_source": 1}
    [row] = artifact["rows"]
    assert row["blocked_reason"] == "missing_settlement_source"
    assert row["equivalence_class"] == "SOURCE_MISMATCH"


def test_cross_venue_outcome_arbitrage_prefilters_known_implausible_pairs_but_preserves_missing_diagnostics() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48, underlying="HYPE")
    hyperliquid_known_mismatch = _market(
        venue="hyperliquid",
        side="side_0",
        bid=0.52,
        ask=0.53,
        underlying="BTC",
    )
    hyperliquid_missing_underlying = _market(
        venue="hyperliquid",
        side="side_0",
        bid=0.52,
        ask=0.53,
        underlying=None,
    )

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid_known_mismatch, hyperliquid_missing_underlying],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["candidate_pair_count"] == 2
    assert artifact["pair_count"] == 1
    assert artifact["prefiltered_pair_count"] == 1
    assert artifact["prefilter_blocker_counts"] == {"prefilter_underlying_mismatch": 1}
    assert artifact["prefilter_preserves_diagnostics"] is True
    assert artifact["blocked_reason_counts"] == {"missing_underlying": 1}
    assert artifact["non_exact_reason_counts"] == {"missing_underlying": 1}
    [row] = artifact["rows"]
    assert row["blocked_reason"] == "missing_underlying"


def test_cross_venue_outcome_arbitrage_prefilter_respects_contract_class_aliases() -> None:
    polymarket = _market(
        venue="polymarket",
        side="yes",
        bid=0.47,
        ask=0.48,
        contract_class="priceBinary",
    )
    hyperliquid = _market(
        venue="hyperliquid",
        side="side_0",
        bid=0.52,
        ask=0.53,
        contract_class="price_binary",
    )

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
        fee_state="market_fee",
        fee_source_url_or_artifact="artifacts/fees/polymarket-market-fees.json",
        fee_last_verified_at="2026-05-14T00:00:00Z",
    )

    assert artifact["candidate_pair_count"] == 1
    assert artifact["prefiltered_pair_count"] == 0
    assert artifact["prefilter_blocker_counts"] == {}
    assert artifact["pair_count"] == 1
    assert artifact["exact_pair_count"] == 1
    assert artifact["opportunity_count"] == 1


def test_cross_venue_outcome_arbitrage_blocks_missing_stale_wide_or_low_capacity_books() -> None:
    cases = {
        "missing_two_sided_book": (
            _market(venue="polymarket", side="yes", bid=0.47, ask=None),
            _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53),
        ),
        "stale_quote": (
            _market(venue="polymarket", side="yes", bid=0.47, ask=0.48, snapshot_ts_ms=1_773_000_000_000),
            _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53),
        ),
        "spread_too_wide": (
            _market(venue="polymarket", side="yes", bid=0.40, ask=0.48),
            _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53),
        ),
        "insufficient_capacity": (
            _market(venue="polymarket", side="yes", bid=0.47, ask=0.48, depth=5.0),
            _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53, depth=5.0),
        ),
    }

    for expected_reason, rows in cases.items():
        artifact = build_cross_venue_outcome_arbitrage_artifact(
            list(rows),
            min_notional=20.0,
            max_spread_bps=1_000.0,
            max_quote_age_ms=120_000,
            as_of_ts_ms=1_773_133_110_000,
            taker_fee_bps=25.0,
        )
        assert artifact["opportunity_count"] == 0
        assert artifact["blocked_reason_counts"] == {expected_reason: 1}


def test_cross_venue_outcome_arbitrage_blocks_future_quote_books() -> None:
    polymarket = _market(venue="polymarket", side="yes", bid=0.47, ask=0.48, snapshot_ts_ms=1_773_133_111_000)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.52, ask=0.53)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_reason_counts"] == {"future_quote": 1}


def test_cross_venue_outcome_arbitrage_ignores_same_venue_pairs_and_non_positive_edges() -> None:
    polymarket_yes = _market(venue="polymarket", side="yes", bid=0.47, ask=0.51)
    polymarket_no = _market(venue="polymarket", side="no", bid=0.48, ask=0.50)
    hyperliquid = _market(venue="hyperliquid", side="side_0", bid=0.50, ask=0.52)

    artifact = build_cross_venue_outcome_arbitrage_artifact(
        [polymarket_yes, polymarket_no, hyperliquid],
        min_notional=20.0,
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=1_773_133_110_000,
        taker_fee_bps=25.0,
    )

    assert artifact["pair_count"] == 2
    assert artifact["opportunity_count"] == 0
    assert artifact["blocked_count"] == 1
    assert artifact["blocked_reason_counts"] == {"side_polarity_mismatch": 1}
    assert len(artifact["rows"]) == 1
    assert artifact["rows"][0]["blocked_reason"] == "side_polarity_mismatch"
