import pytest

from src.venues.models import NormalizedOrderBook, OutcomeContractKey
from src.venues.polymarket_adapter import polymarket_bundle_to_outcome_markets


def test_normalized_outcome_market_serializes_advisory_not_runtime_payload() -> None:
    key = OutcomeContractKey(
        venue="hyperliquid",
        venue_market_id="42",
        venue_token_id="+420",
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        side="side_0",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
        asset_id="100000420",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="100000420",
        bids=[{"px": "0.497", "sz": "12"}],
        asks=[{"px": "0.503", "sz": "10"}],
        snapshot_ts_ms=1_773_133_200_000,
    )

    row = key.to_normalized_market(
        book=book,
        rules_text="class:priceBinary|underlying:HYPE|expiry:20260310-1100|targetPrice:34.5|period:3m",
        rules_source="outcomeMeta.description",
    )

    payload = row.to_artifact_dict()

    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["venue"] == "hyperliquid"
    assert payload["venue_market_id"] == "42"
    assert payload["venue_token_id"] == "+420"
    assert payload["asset_id"] == "100000420"
    assert payload["quote_evidence_status"] == "executable_two_sided_book"
    assert payload["quote_block_reason"] is None
    assert payload["best_bid"] == pytest.approx(0.497)
    assert payload["best_ask"] == pytest.approx(0.503)
    assert payload["all_mids_executable_evidence"] is False


def test_polymarket_adapter_emits_one_row_per_token_with_contract_keys_and_books() -> None:
    bundle = {
        "market": {
            "id": "pm-1",
            "condition_id": "cond-1",
            "event_id": "event-1",
            "event_slug": "hype-above-35",
            "question": "Will HYPE be above 35?",
            "rules_text": "Resolves from official exchange settlement.",
            "resolution_source": "Example Oracle",
            "end_date": "2026-03-10T11:00:00Z",
            "outcomes": ["Yes", "No"],
            "clob_token_ids": ["tok-yes", "tok-no"],
            "token_outcome_map": {
                "tok-yes": {"outcome": "Yes", "outcome_index": 0, "outcome_price": 0.51},
                "tok-no": {"outcome": "No", "outcome_index": 1, "outcome_price": 0.49},
            },
        },
        "snapshot_ts": "2026-03-10T10:59:00Z",
        "token_data": {
            "tok-yes": {
                "book": {
                    "bids": [{"price": "0.50", "size": "7"}],
                    "asks": [{"price": "0.52", "size": "8"}],
                }
            },
            "tok-no": {
                "book": {
                    "bids": [{"price": "0.48", "size": "5"}],
                    "asks": [{"price": "0.50", "size": "6"}],
                }
            },
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert [row.contract_key.venue_token_id for row in rows] == ["tok-yes", "tok-no"]
    assert [row.contract_key.side for row in rows] == ["yes", "no"]
    assert {row.contract_key.normalized_event_id for row in rows} == {"polymarket:event-1"}
    assert {row.contract_key.settlement_source for row in rows} == {"Example Oracle"}
    assert all(row.quote_evidence_status == "executable_two_sided_book" for row in rows)
    assert all(row.executable_evidence for row in rows)
    assert all(row.advisory_only and row.not_for_runtime_policy for row in rows)
    assert rows[0].book is not None
    assert rows[0].book.best_bid == pytest.approx(0.50)
    assert rows[0].book.best_ask == pytest.approx(0.52)


def test_polymarket_adapter_blocks_missing_or_one_sided_evidence_without_fake_quote() -> None:
    bundle = {
        "market": {
            "id": "pm-bad",
            "condition_id": "cond-bad",
            "question": "Ambiguous market",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-one-sided"],
            "token_outcome_map": {"tok-one-sided": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "tok-one-sided": {
                "book": {
                    "bids": [{"price": "0.44", "size": "5"}],
                    "asks": [],
                }
            }
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert len(rows) == 1
    row = rows[0]
    assert row.executable_evidence is False
    assert row.book is not None
    assert row.book.mid_executable is None
    assert row.quote_evidence_status == "blocked"
    assert row.quote_block_reason == "one_sided_or_empty_book"
    assert row.contract_key.settlement_source is None
    assert row.rules_text == ""


def test_polymarket_adapter_drops_nonfinite_target_price() -> None:
    bundle = {
        "market": {
            "id": "pm-nonfinite-target",
            "condition_id": "cond-nonfinite-target",
            "event_id": "event-nonfinite-target",
            "target_price": "inf",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.target_price is None


def test_normalized_order_book_blocks_crossed_book_without_executable_mid() -> None:
    book = NormalizedOrderBook.from_levels(
        venue="polymarket",
        asset_id="tok-crossed",
        bids=[{"price": "0.60", "size": "10"}],
        asks=[{"price": "0.55", "size": "10"}],
        snapshot_ts_ms=123,
    )

    assert book.is_two_sided is False
    assert book.signal_block_reason == "crossed_book"
    assert book.mid_executable is None
    assert book.spread_bps is None
    assert book.depth_notional_1pct == 0.0


def test_normalized_order_book_rejects_bool_nonfinite_and_out_of_unit_prices() -> None:
    bool_book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="bool-book",
        bids=[{"px": True, "sz": "10"}],
        asks=[{"px": "0.51", "sz": "10"}],
        snapshot_ts_ms=123,
    )
    nan_book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="nan-book",
        bids=[{"px": "0.49", "sz": "10"}],
        asks=[{"px": "nan", "sz": "10"}],
        snapshot_ts_ms=123,
    )
    out_of_unit_book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="bad-price",
        bids=[{"px": "0.49", "sz": "10"}],
        asks=[{"px": "1.5", "sz": "10"}],
        snapshot_ts_ms=123,
    )

    assert bool_book.is_two_sided is False
    assert bool_book.signal_block_reason == "one_sided_or_empty_book"
    assert nan_book.is_two_sided is False
    assert nan_book.signal_block_reason == "one_sided_or_empty_book"
    assert out_of_unit_book.is_two_sided is False
    assert out_of_unit_book.signal_block_reason == "one_sided_or_empty_book"


def test_normalized_order_book_depth_uses_notional_not_raw_size() -> None:
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id="low-price",
        bids=[{"px": "0.0100", "sz": "1000"}],
        asks=[{"px": "0.0101", "sz": "1000"}],
        snapshot_ts_ms=123,
    )

    assert book.is_two_sided is True
    assert book.depth_notional_1pct == pytest.approx(10.0)


def test_polymarket_adapter_blocks_crossed_book_without_executable_evidence() -> None:
    bundle = {
        "market": {
            "id": "pm-crossed",
            "condition_id": "cond-crossed",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-crossed"],
            "token_outcome_map": {"tok-crossed": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "tok-crossed": {
                "book": {
                    "bids": [{"price": "0.60", "size": "10"}],
                    "asks": [{"price": "0.55", "size": "10"}],
                }
            }
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert len(rows) == 1
    row = rows[0]
    assert row.executable_evidence is False
    assert row.book is not None
    assert row.book.is_two_sided is False
    assert row.book.mid_executable is None
    assert row.quote_evidence_status == "blocked"
    assert row.quote_block_reason == "crossed_book"


def test_polymarket_adapter_blocks_invalid_book_size_without_partial_executable_evidence() -> None:
    bundle = {
        "market": {
            "id": "pm-invalid-size",
            "condition_id": "cond-invalid-size",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-invalid-size"],
            "token_outcome_map": {"tok-invalid-size": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "tok-invalid-size": {
                "book": {
                    "bids": [{"price": "0.49", "size": "10"}],
                    "asks": [
                        {"price": "0.51", "size": "0"},
                        {"price": "0.52", "size": "8"},
                    ],
                }
            }
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert len(rows) == 1
    row = rows[0]
    assert row.executable_evidence is False
    assert row.book is None
    assert row.quote_evidence_status == "blocked"
    assert row.quote_block_reason == "invalid_book_size"



def test_polymarket_adapter_extracts_crypto_price_binary_contract_terms_from_question() -> None:
    bundle = {
        "market": {
            "id": "pm-btc-100k",
            "condition_id": "cond-btc-100k",
            "event_slug": "bitcoin-above-100000-on-december-31",
            "question": "Will Bitcoin be above $100,000 on December 31, 2026?",
            "description": "This market resolves Yes if BTC is strictly greater than $100,000 at settlement.",
            "resolution_source": "Coinbase BTC/USD",
            "end_date": "2026-12-31T23:59:00Z",
            "outcomes": ["Yes", "No"],
            "clob_token_ids": ["tok-yes", "tok-no"],
            "token_outcome_map": {
                "tok-yes": {"outcome": "Yes", "outcome_index": 0},
                "tok-no": {"outcome": "No", "outcome_index": 1},
            },
        },
        "token_data": {
            "tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}},
            "tok-no": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}},
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert {row.contract_key.underlying for row in rows} == {"BTC"}
    assert {row.contract_key.target_price for row in rows} == {100000.0}
    assert {row.contract_key.contract_class for row in rows} == {"priceBinary"}
    assert all(row.contract_key.settlement_source == "Coinbase BTC/USD" for row in rows)


def test_polymarket_adapter_extracts_title_and_event_title_contract_terms() -> None:
    bundle = {
        "market": {
            "id": "pm-generic-question-title",
            "condition_id": "cond-title",
            "question": "Will this market resolve Yes?",
            "title": "Bitcoin above or below $80,000 on May 15?",
            "event_title": "Ethereum above or below $4,000 on May 15?",
            "resolution_source": "Coinbase BTC/USD",
            "end_date": "2026-05-15T06:00:00Z",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.underlying == "BTC"
    assert row.contract_key.target_price == 80_000.0
    assert row.contract_key.contract_class == "priceBinary"


def test_polymarket_adapter_does_not_mix_title_and_event_title_contract_terms() -> None:
    bundle = {
        "market": {
            "id": "pm-title-event-mixed-assets",
            "condition_id": "cond-title-event-mixed-assets",
            "question": "Will this market resolve Yes?",
            "title": "Ethereum above or below $4,000 on May 15?",
            "event_title": "Bitcoin above or below $80,000 on May 15?",
            "resolution_source": "Coinbase ETH/USD",
            "end_date": "2026-05-15T06:00:00Z",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.underlying == "ETH"
    assert row.contract_key.target_price == 4_000.0
    assert row.contract_key.contract_class == "priceBinary"


def test_polymarket_adapter_extracts_event_title_contract_terms_when_question_is_generic() -> None:
    bundle = {
        "market": {
            "id": "pm-generic-question-event-title",
            "condition_id": "cond-event-title",
            "question": "Will this market resolve Yes?",
            "event_title": "Ethereum above or below $4,000 on May 15?",
            "resolution_source": "Coinbase ETH/USD",
            "end_date": "2026-05-15T06:00:00Z",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.underlying == "ETH"
    assert row.contract_key.target_price == 4_000.0
    assert row.contract_key.contract_class == "priceBinary"


def test_polymarket_adapter_extracts_compact_suffixes_for_price_binary_terms() -> None:
    bundle = {
        "market": {
            "id": "pm-btc-close-150k",
            "condition_id": "cond-btc-close-150k",
            "question": "Will Bitcoin close above $150k on May 1?",
            "resolution_source": "Coinbase BTC/USD",
            "end_date": "2026-05-01T00:00:00Z",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.underlying == "BTC"
    assert row.contract_key.target_price == 150_000.0
    assert row.contract_key.contract_class == "priceBinary"


def test_polymarket_adapter_extracts_crypto_barrier_contract_terms_without_marking_exact_price_binary() -> None:
    bundle = {
        "market": {
            "id": "pm-btc-reach-150k",
            "condition_id": "cond-btc-reach-150k",
            "question": "Will Bitcoin reach $150k by June 30, 2026?",
            "description": "Path-dependent one-touch market, not a terminal close price binary.",
            "resolution_source": "Coinbase BTC/USD",
            "end_date": "2026-07-01T04:00:00Z",
            "outcomes": ["Yes", "No"],
            "clob_token_ids": ["tok-yes", "tok-no"],
            "token_outcome_map": {
                "tok-yes": {"outcome": "Yes", "outcome_index": 0},
                "tok-no": {"outcome": "No", "outcome_index": 1},
            },
        },
        "token_data": {
            "tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}},
            "tok-no": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}},
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert {row.contract_key.underlying for row in rows} == {"BTC"}
    assert {row.contract_key.target_price for row in rows} == {150000.0}
    assert {row.contract_key.contract_class for row in rows} == {"barrierBinary"}



def test_polymarket_adapter_does_not_infer_spot_binary_from_non_spot_thresholds() -> None:
    bundle = {
        "market": {
            "id": "pm-btc-fees",
            "condition_id": "cond-btc-fees",
            "question": "Will Bitcoin fees exceed $100 before Friday?",
            "description": "The rules mention BTC and a dollar threshold, but this is not a BTC spot-price binary.",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.underlying is None
    assert row.contract_key.target_price is None
    assert row.contract_key.contract_class == "binary_outcome"


def test_polymarket_adapter_does_not_infer_barrier_from_non_spot_crypto_metrics() -> None:
    bundle = {
        "market": {
            "id": "pm-btc-etf-aum",
            "condition_id": "cond-btc-etf-aum",
            "question": "Will Bitcoin ETF AUM hit $100B in 2026?",
            "description": "Non-spot metric threshold; must not become a BTC spot barrier contract.",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {"tok-yes": {"book": {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}}},
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)

    assert row.contract_key.underlying is None
    assert row.contract_key.target_price is None
    assert row.contract_key.contract_class == "binary_outcome"



def test_polymarket_adapter_blocks_duplicate_clob_token_ids_without_silent_dedupe() -> None:
    bundle = {
        "snapshot_ts": "2026-03-10T10:58:20Z",
        "market": {
            "id": "pm-dup",
            "condition_id": "cond-dup",
            "event_slug": "btc-100k",
            "question": "Will Bitcoin be above $100,000 on March 10?",
            "end_date": "2026-03-10T11:00:00Z",
            "resolution_source": "official_exchange_settlement",
            "rules_text": "Resolves from the official exchange mark.",
            "clob_token_ids": ["tok-dup", "tok-dup"],
            "token_outcome_map": {"tok-dup": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "tok-dup": {"book": {"bids": [{"price": "0.49", "size": "100"}], "asks": [{"price": "0.51", "size": "100"}]}}
        },
    }

    rows = polymarket_bundle_to_outcome_markets(bundle)

    assert len(rows) == 1
    assert rows[0].contract_key.venue_token_id == "tok-dup"
    assert rows[0].quote_evidence_status == "blocked"
    assert rows[0].quote_block_reason == "duplicate_clob_token_ids"
    assert rows[0].executable_evidence is False


def test_polymarket_adapter_preserves_source_context_for_identity_triage() -> None:
    bundle = {
        "market": {
            "id": "pm-context",
            "condition_id": "cond-context",
            "event_id": "event-context",
            "question": "Will Bitcoin be above $100,000 on December 31?",
            "title": "BTC above $100k by year end?",
            "event_title": "Bitcoin price markets",
            "slug": "bitcoin-above-100000-december-31",
            "event_slug": "bitcoin-price-markets",
            "rules_text": "Resolves using the official BTC/USD settlement source.",
            "outcomes": ["Yes"],
            "clob_token_ids": ["tok-yes"],
            "token_outcome_map": {"tok-yes": {"outcome": "Yes", "outcome_index": 0}},
        },
        "token_data": {
            "tok-yes": {
                "book": {
                    "bids": [{"price": "0.49", "size": "5"}],
                    "asks": [{"price": "0.51", "size": "5"}],
                }
            }
        },
    }

    [row] = polymarket_bundle_to_outcome_markets(bundle)
    payload = row.to_artifact_dict()

    assert payload["question"] == "Will Bitcoin be above $100,000 on December 31?"
    assert payload["title"] == "BTC above $100k by year end?"
    assert payload["event_title"] == "Bitcoin price markets"
    assert payload["slug"] == "bitcoin-above-100000-december-31"
    assert payload["event_slug"] == "bitcoin-price-markets"
    assert payload["rules_text"] == "Resolves using the official BTC/USD settlement source."
