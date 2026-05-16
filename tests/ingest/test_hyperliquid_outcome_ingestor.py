from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.clients.hyperliquid_client import HyperliquidInfoResult
from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestor

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "hyperliquid"


class FakeHyperliquidClient:
    def __init__(self, *, outcome_meta_payload: dict[str, Any], books_by_coin: dict[str, dict[str, Any]]):
        self.outcome_meta_payload = outcome_meta_payload
        self.books_by_coin = books_by_coin
        self.l2_book_calls: list[str] = []
        self.all_mids_called = False

    def outcome_meta(self) -> HyperliquidInfoResult:
        return HyperliquidInfoResult(payload=self.outcome_meta_payload)

    def l2_book(self, coin: str) -> HyperliquidInfoResult:
        self.l2_book_calls.append(coin)
        payload = self.books_by_coin.get(coin)
        if payload is None:
            return HyperliquidInfoResult(
                payload=None,
                degraded=True,
                schema_miss_counts={"l2Book.levels": 1},
                degradation_reasons=("schema_miss:l2Book.levels",),
            )
        return HyperliquidInfoResult(payload=payload)

    def all_mids(self) -> HyperliquidInfoResult:
        self.all_mids_called = True
        return HyperliquidInfoResult(payload={"mids": {"BTC": "100", "ETH": "50", "#420": "0.5"}})


def _fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _live_outcome_books(*, two_sided: bool = True) -> dict[str, dict[str, Any]]:
    books = _fixture("l2_book_yes_no.json")
    if two_sided:
        return {"#420": books["100000420"], "#421": books["100000421"]}
    one_sided = {"levels": [[{"px": "0.44", "sz": "10"}], []], "time": 1710000000001}
    return {"#420": one_sided, "#421": one_sided}


def test_ingestor_builds_outcome_keys_and_normalized_books_from_outcome_meta() -> None:
    client = FakeHyperliquidClient(
        outcome_meta_payload=_fixture("outcome_meta.json"),
        books_by_coin=_live_outcome_books(),
    )

    report = HyperliquidOutcomeIngestor(client=client, now_ms=1710000060001).ingest()

    assert report.hyperliquid_outcomes_seen == 1
    assert report.hyperliquid_outcomes_parse_failed == 0
    assert report.hyperliquid_books_valid == 2
    assert report.hyperliquid_books_one_sided == 0
    assert report.hyperliquid_books_schema_miss == 0
    assert report.hyperliquid_degraded is False
    assert report.hyperliquid_degradation_reasons == ()
    assert client.all_mids_called is False

    assert client.l2_book_calls == ["#420", "#421"]
    assert len(report.rows) == 2

    yes_row = report.rows[0]
    assert yes_row.contract_key.venue == "hyperliquid"
    assert yes_row.contract_key.venue_market_id == "42"
    assert yes_row.contract_key.venue_token_id == "+420"
    assert yes_row.contract_key.asset_id == "100000420"
    assert yes_row.contract_key.normalized_event_id == "hyperliquid:HYPE:20260310-1100:34.5:3m"
    assert yes_row.contract_key.side == "side_0"
    assert yes_row.contract_key.underlying == "HYPE"
    assert yes_row.contract_key.contract_class == "priceBinary"
    assert yes_row.book is not None
    assert yes_row.book.is_two_sided is True
    assert yes_row.book.best_bid == 0.497
    assert yes_row.book.best_ask == 0.503
    assert yes_row.book.mid_executable == 0.5
    assert yes_row.book.spread_bps == pytest.approx(120.0)
    assert yes_row.executable_evidence is True
    assert yes_row.block_reason is None

    no_row = report.rows[1]
    assert no_row.contract_key.venue_token_id == "+421"
    assert no_row.book is not None
    assert no_row.book.is_two_sided is True
    assert no_row.executable_evidence is True


def test_ingestor_accepts_live_outcome_meta_outcome_id_field() -> None:
    fixture = _fixture("outcome_meta.json")
    payload = {
        "outcomes": [
            {
                "outcome": fixture["outcomes"][0]["id"],
                "name": "Recurring",
                "description": fixture["outcomes"][0]["description"],
            }
        ],
        "questions": [],
    }
    client = FakeHyperliquidClient(
        outcome_meta_payload=payload,
        books_by_coin=_live_outcome_books(),
    )

    report = HyperliquidOutcomeIngestor(client=client, now_ms=1710000060001).ingest()

    assert report.hyperliquid_outcomes_seen == 1
    assert report.hyperliquid_outcomes_parse_failed == 0
    assert report.hyperliquid_books_valid == 2
    assert [row.contract_key.venue_market_id for row in report.rows] == ["42", "42"]


def test_ingestor_blocks_one_sided_books_and_reports_counter() -> None:
    client = FakeHyperliquidClient(
        outcome_meta_payload=_fixture("outcome_meta.json"),
        books_by_coin=_live_outcome_books(two_sided=False),
    )

    report = HyperliquidOutcomeIngestor(client=client, now_ms=1710000060001).ingest()

    assert report.hyperliquid_books_valid == 0
    assert report.hyperliquid_books_one_sided == 2
    assert report.hyperliquid_books_crossed == 0
    assert report.hyperliquid_books_stale == 0
    assert report.hyperliquid_book_block_reason_counts == {"one_sided_or_empty_book": 2}
    assert report.hyperliquid_degraded is True
    assert report.hyperliquid_degradation_reasons == ("one_sided_or_empty_book",)
    blocked = [row for row in report.rows if row.block_reason == "one_sided_or_empty_book"]
    assert len(blocked) == 2
    assert blocked[0].executable_evidence is False
    assert blocked[0].book is not None
    assert blocked[0].book.mid_executable is None


def test_ingestor_blocks_crossed_books_with_typed_counter() -> None:
    crossed = {"levels": [[{"px": "0.60", "sz": "10"}], [{"px": "0.40", "sz": "10"}]], "time": 1710000000001}
    client = FakeHyperliquidClient(
        outcome_meta_payload=_fixture("outcome_meta.json"),
        books_by_coin={"#420": crossed, "#421": crossed},
    )

    report = HyperliquidOutcomeIngestor(client=client, now_ms=1710000060001).ingest()

    assert report.hyperliquid_books_valid == 0
    assert report.hyperliquid_books_one_sided == 0
    assert report.hyperliquid_books_crossed == 2
    assert report.hyperliquid_books_stale == 0
    assert report.hyperliquid_book_block_reason_counts == {"crossed_book": 2}
    assert report.hyperliquid_degradation_reasons == ("crossed_book",)
    assert {row.block_reason for row in report.rows} == {"crossed_book"}
    assert all(row.executable_evidence is False for row in report.rows)


def test_ingestor_blocks_stale_books_with_typed_counter() -> None:
    stale = {"levels": [[{"px": "0.44", "sz": "10"}], [{"px": "0.46", "sz": "10"}]], "time": 1710000000001}
    client = FakeHyperliquidClient(
        outcome_meta_payload=_fixture("outcome_meta.json"),
        books_by_coin={"#420": stale, "#421": stale},
    )

    report = HyperliquidOutcomeIngestor(
        client=client,
        now_ms=1710000200001,
        max_book_age_ms=120_000,
    ).ingest()

    assert report.hyperliquid_books_valid == 0
    assert report.hyperliquid_books_one_sided == 0
    assert report.hyperliquid_books_crossed == 0
    assert report.hyperliquid_books_stale == 2
    assert report.hyperliquid_book_block_reason_counts == {"stale_book_timestamp": 2}
    assert report.hyperliquid_degradation_reasons == ("stale_book_timestamp",)
    assert {row.block_reason for row in report.rows} == {"stale_book_timestamp"}
    assert all(row.executable_evidence is False for row in report.rows)


def test_ingestor_blocks_future_books_with_typed_counter() -> None:
    future = {"levels": [[{"px": "0.44", "sz": "10"}], [{"px": "0.46", "sz": "10"}]], "time": 1710000200001}
    client = FakeHyperliquidClient(
        outcome_meta_payload=_fixture("outcome_meta.json"),
        books_by_coin={"#420": future, "#421": future},
    )

    report = HyperliquidOutcomeIngestor(
        client=client,
        now_ms=1710000060001,
        max_book_age_ms=120_000,
    ).ingest()

    assert report.hyperliquid_books_valid == 0
    assert report.hyperliquid_books_future == 2
    assert report.hyperliquid_books_stale == 0
    assert report.hyperliquid_book_block_reason_counts == {"future_book_timestamp": 2}
    assert report.hyperliquid_degradation_reasons == ("future_book_timestamp",)
    assert {row.block_reason for row in report.rows} == {"future_book_timestamp"}
    assert all(row.executable_evidence is False for row in report.rows)


def test_ingestor_fail_closed_on_invalid_descriptions_without_fetching_books() -> None:
    payload = {
        "outcomes": [
            {"id": 42, "description": "class:priceBinary|underlying:HYPE|expiry:20260310-1100|period:3m"},
            {"id": 43, "description": "class:priceBinary|class:duplicate|underlying:HYPE|expiry:20260310-1100|targetPrice:34.5|period:3m"},
        ]
    }
    client = FakeHyperliquidClient(outcome_meta_payload=payload, books_by_coin={})

    report = HyperliquidOutcomeIngestor(client=client, now_ms=1710000060001).ingest()

    assert report.rows == []
    assert client.l2_book_calls == []
    assert report.hyperliquid_outcomes_seen == 2
    assert report.hyperliquid_outcomes_parse_failed == 2
    assert report.hyperliquid_books_valid == 0
    assert report.hyperliquid_degraded is True
    assert report.hyperliquid_degradation_reasons == ("outcome_description_parse_failed",)


def test_ingestor_preserves_endpoint_and_schema_degradation_counts() -> None:
    class DegradedClient(FakeHyperliquidClient):
        def outcome_meta(self) -> HyperliquidInfoResult:
            return HyperliquidInfoResult(
                payload=None,
                degraded=True,
                endpoint_error_counts={"outcomeMeta": 1},
                degradation_reasons=("endpoint_error:outcomeMeta",),
            )

    report = HyperliquidOutcomeIngestor(
        client=DegradedClient(outcome_meta_payload={}, books_by_coin={})
    ).ingest()

    assert report.rows == []
    assert report.hyperliquid_outcomes_seen == 0
    assert report.hyperliquid_degraded is True
    assert report.endpoint_error_counts == {"outcomeMeta": 1}
    assert report.schema_miss_counts == {}
    assert report.hyperliquid_degradation_reasons == ("endpoint_error:outcomeMeta",)


def test_ingestor_counts_l2_book_schema_miss_without_fake_executable_book() -> None:
    client = FakeHyperliquidClient(
        outcome_meta_payload=_fixture("outcome_meta.json"),
        books_by_coin={},
    )

    report = HyperliquidOutcomeIngestor(client=client, now_ms=1710000060001).ingest()

    assert len(report.rows) == 2
    assert report.hyperliquid_books_valid == 0
    assert report.hyperliquid_books_schema_miss == 2
    assert report.hyperliquid_degraded is True
    assert report.schema_miss_counts == {"l2Book.levels": 2}
    assert client.l2_book_calls == ["#420", "#421"]
    missing_books = [row for row in report.rows if row.book is None]
    assert len(missing_books) == 2
    assert missing_books[0].executable_evidence is False
    assert missing_books[0].block_reason == "schema_miss:l2Book.levels"


def test_ingestor_reports_parseable_scope_and_all_mids_reference_count_without_executable_promotion() -> None:
    payload = {
        "outcomes": [
            {"id": 42, "description": "class:priceBinary|underlying:HYPE|expiry:20260310-1100|targetPrice:34.5|period:3m"},
            {"id": 43, "description": "other"},
            {"id": 44, "description": "index:0"},
        ]
    }
    client = FakeHyperliquidClient(outcome_meta_payload=payload, books_by_coin=_live_outcome_books())

    report = HyperliquidOutcomeIngestor(
        client=client,
        now_ms=1710000060001,
        reference_diagnostics_enabled=True,
    ).ingest()

    assert report.hyperliquid_outcomes_seen == 3
    assert report.hyperliquid_outcomes_parse_success == 1
    assert report.hyperliquid_outcomes_parse_failed == 2
    assert report.hyperliquid_outcome_parse_failure_reason_counts == {"non_machine_readable_description": 2}
    assert report.hyperliquid_outcome_parse_failure_samples == ("other", "index:0")
    assert report.hyperliquid_all_mids_reference_key_count == 3
    assert client.all_mids_called is True
    assert len(report.rows) == 2
    assert all(row.executable_evidence for row in report.rows)
