from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.venues.hyperliquid_outcome_parser import parse_hyperliquid_outcome_description
from src.venues.models import NormalizedOrderBook, OutcomeContractKey


def test_parse_hyperliquid_price_binary_description_into_strict_spec() -> None:
    spec = parse_hyperliquid_outcome_description(
        "class:priceBinary|underlying:HYPE|expiry:20260310-1100|targetPrice:34.5|period:3m"
    )

    assert spec.contract_class == "priceBinary"
    assert spec.underlying == "HYPE"
    assert spec.expiry_ts_utc == int(datetime(2026, 3, 10, 11, 0, tzinfo=UTC).timestamp())
    assert spec.target_price == pytest.approx(34.5)
    assert spec.period == "3m"


def test_parse_hyperliquid_description_fails_closed_on_missing_required_fields() -> None:
    with pytest.raises(ValueError, match="missing required Hyperliquid outcome fields: expiry, targetPrice"):
        parse_hyperliquid_outcome_description("class:priceBinary|underlying:BTC|period:1d")


def test_parse_hyperliquid_description_rejects_ambiguous_duplicate_keys() -> None:
    with pytest.raises(ValueError, match="duplicate Hyperliquid outcome field: underlying"):
        parse_hyperliquid_outcome_description(
            "class:priceBinary|underlying:BTC|underlying:ETH|expiry:20260310-1100|targetPrice:100000|period:1d"
        )


def test_parse_hyperliquid_description_rejects_nonfinite_or_nonpositive_target_price() -> None:
    for raw_target in ("nan", "inf", "-inf", "0", "-1"):
        with pytest.raises(ValueError, match="invalid Hyperliquid outcome targetPrice"):
            parse_hyperliquid_outcome_description(
                f"class:priceBinary|underlying:BTC|expiry:20260310-1100|targetPrice:{raw_target}|period:1d"
            )


def test_outcome_contract_key_encodes_hyperliquid_side_asset_identity() -> None:
    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=123,
        side=1,
        normalized_event_id="priceBinary:BTC:20260310-1100:100000:hypercore_mark",
        underlying="BTC",
        expiry_ts_utc=1773130800,
        target_price=100000.0,
        settlement_source="hypercore_mark",
        contract_class="priceBinary",
    )

    assert key.venue == "hyperliquid"
    assert key.venue_market_id == "123"
    assert key.venue_token_id == "+1231"
    assert key.asset_id == "100001231"
    assert key.side == "side_1"


def test_normalized_order_book_requires_two_sided_executable_book() -> None:
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="100001230",
        bids=[{"px": "0.49", "sz": "120"}],
        asks=[],
        snapshot_ts_ms=1_773_130_800_000,
    )

    assert book.best_bid == pytest.approx(0.49)
    assert book.best_ask is None
    assert book.is_two_sided is False
    assert book.mid_executable is None
    assert book.spread_bps is None
    assert book.depth_notional_1pct == 0.0
    assert book.signal_block_reason == "one_sided_or_empty_book"


def test_normalized_order_book_computes_executable_mid_spread_and_depth() -> None:
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="100001230",
        bids=[{"px": "0.497", "sz": "100"}, {"px": "0.484", "sz": "50"}],
        asks=[{"px": "0.503", "sz": "100"}, {"px": "0.516", "sz": "50"}],
        snapshot_ts_ms=1_773_130_800_000,
    )

    assert book.is_two_sided is True
    assert book.best_bid == pytest.approx(0.497)
    assert book.best_ask == pytest.approx(0.503)
    assert book.mid_executable == pytest.approx(0.50)
    assert book.spread_bps == pytest.approx(120.0)
    assert book.depth_notional_1pct == pytest.approx(49.7)
    assert book.signal_block_reason is None
