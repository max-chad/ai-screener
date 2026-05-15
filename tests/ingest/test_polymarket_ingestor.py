import datetime as dt

from src.clients.polymarket_client import PolymarketClient
from src.ingest.polymarket_ingestor import (
    IngestReport,
    MarketDiscoveryReport,
    PolymarketIngestor,
    _assess_quote_book_timestamp_health,
    _batch_quote_rank_key,
    _cheap_probe_rank_key,
    _coerce_timestamp_seconds,
    _derive_book_prices,
)


class _DiscoveryClient:
    def __init__(self, markets: list[dict], events: list[dict] | None = None) -> None:
        self.markets = markets
        self.events = events or []
        self.calls: list[tuple] = []

    def get_markets(self, limit: int = 50, offset: int = 0) -> list[dict]:
        self.calls.append(("markets", limit) if offset == 0 else ("markets", limit, offset))
        return self.markets[offset : offset + limit]

    def get_events(self, limit: int = 50, offset: int = 0) -> list[dict]:
        self.calls.append(("events", limit) if offset == 0 else ("events", limit, offset))
        return self.events[offset : offset + limit]

    def parse_market(self, market: dict) -> dict:
        return dict(market)


class _RecentEventDiscoveryClient(_DiscoveryClient):
    def __init__(self, markets: list[dict], recent_events: list[dict]) -> None:
        super().__init__(markets=markets, events=[])
        self.recent_events = recent_events

    def get_recent_events(self, limit: int = 50, offset: int = 0) -> list[dict]:
        self.calls.append(("recent_events", limit) if offset == 0 else ("recent_events", limit, offset))
        return self.recent_events[offset : offset + limit]


class _KeysetDiscoveryClient(_DiscoveryClient):
    def __init__(self, market_pages: list[tuple[list[dict], str]], event_pages: list[tuple[list[dict], str]] | None = None) -> None:
        super().__init__(markets=[], events=[])
        self.market_pages = market_pages
        self.event_pages = event_pages or []
        self.market_index = 0
        self.event_index = 0

    def get_markets_keyset(self, limit: int = 50, cursor: str | None = None) -> tuple[list[dict], str]:
        self.calls.append(("markets_keyset", limit, cursor or ""))
        if self.market_index >= len(self.market_pages):
            return [], ""
        rows, next_cursor = self.market_pages[self.market_index]
        self.market_index += 1
        return rows[:limit], next_cursor

    def get_events_keyset(self, limit: int = 50, cursor: str | None = None) -> tuple[list[dict], str]:
        self.calls.append(("events_keyset", limit, cursor or ""))
        if self.event_index >= len(self.event_pages):
            return [], ""
        rows, next_cursor = self.event_pages[self.event_index]
        self.event_index += 1
        return rows[:limit], next_cursor


class _BundleCollectingIngestor(PolymarketIngestor):
    def __init__(self, client: _DiscoveryClient, unusable_ids: set[str] | None = None) -> None:
        super().__init__(client=client)  # type: ignore[arg-type]
        self.unusable_ids = unusable_ids or set()
        self.collected_market_ids: list[str] = []

    def collect_market_bundle(self, market: dict) -> dict:
        market_id = str(market["id"])
        self.collected_market_ids.append(market_id)
        if market_id in self.unusable_ids:
            return {"market": market, "token_data": {}}
        token_id = str(market["clob_token_ids"][0])
        return {
            "market": market,
            "token_id": token_id,
            "token_data": {token_id: {"book": {"bids": []}}},
        }


def test_recent_event_markets_are_probed_before_volume_sorted_primary_markets() -> None:
    client = _RecentEventDiscoveryClient(
        markets=[{"id": "old-volume", "clob_token_ids": ["tok-old"], "volume": "999999"}],
        recent_events=[
            {
                "id": "current-crypto-event",
                "markets": [
                    {
                        "id": "current-btc-updown",
                        "question": "Bitcoin Up or Down - May 15, 6:35PM-6:40PM ET",
                        "slug": "btc-updown-5m-1778884500",
                        "clob_token_ids": ["tok-current"],
                        "volume": "1",
                    }
                ],
            }
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["current-btc-updown"]
    assert ingestor.collected_market_ids == ["current-btc-updown"]
    assert client.calls[0] == ("recent_events", 3)
    assert report.source_by_market_id["current-btc-updown"] == "recent_event"



def test_recent_event_source_skips_generic_recent_events_before_primary_markets() -> None:
    client = _RecentEventDiscoveryClient(
        markets=[{"id": "primary-good", "clob_token_ids": ["tok-primary"], "volume": "10"}],
        recent_events=[
            {
                "id": "generic-recent-event",
                "markets": [
                    {
                        "id": "recent-weather",
                        "question": "Will it rain in NYC tomorrow?",
                        "clob_token_ids": ["tok-weather"],
                        "volume": "999999",
                    }
                ],
            }
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["primary-good"]
    assert "recent-weather" not in report.source_by_market_id



def test_discovery_rank_keys_prioritize_current_crypto_updown_before_generic_volume() -> None:
    crypto = {
        "id": "crypto-small",
        "question": "Bitcoin Up or Down - May 15, 6:35PM-6:40PM ET",
        "volume": "1",
    }
    generic = {"id": "generic-large", "question": "Will it rain in NYC?", "volume": "999999"}

    assert _cheap_probe_rank_key(crypto) < _cheap_probe_rank_key(generic)
    assert _batch_quote_rank_key(crypto, {}) < _batch_quote_rank_key(generic, {})



def test_discovery_rank_keys_treat_nonfinite_and_bool_volume_as_untrusted() -> None:
    assert _cheap_probe_rank_key({"id": "good", "volume": "100"}) < _cheap_probe_rank_key(
        {"id": "bad-inf", "volume": "inf"}
    )
    assert _cheap_probe_rank_key({"id": "good", "volume": "100"}) < _cheap_probe_rank_key(
        {"id": "bad-bool", "volume": True}
    )
    assert _batch_quote_rank_key(
        {"id": "good", "volume": "100", "clob_token_ids": ["tok-good"]},
        {"tok-good": {"midpoint": 0.51, "spread": 0.02}},
    ) < _batch_quote_rank_key(
        {"id": "bad-inf", "volume": "inf", "clob_token_ids": ["tok-bad"]},
        {"tok-bad": {"midpoint": 0.51, "spread": 0.02}},
    )


def test_quote_book_timestamp_health_handles_ns_mixed_keys_and_receive_boundary() -> None:
    as_of = dt.datetime(2026, 5, 7, 12, 0, 0, tzinfo=dt.timezone.utc).timestamp()
    ns_timestamp = int((as_of - 10.0) * 1_000_000_000)
    assert _coerce_timestamp_seconds(ns_timestamp) == as_of - 10.0

    issues, age = _assess_quote_book_timestamp_health(
        {
            "bids": [{"timestamp": "not-a-date", "timestamp_ms": int((as_of - 5.0) * 1000), "price": "0.40"}],
            "asks": [{"timestamp": "", "timestamp_ms": int((as_of - 5.0) * 1000), "price": "0.44"}],
        },
        as_of_timestamp=as_of,
    )
    assert issues == {"invalid_quote_book_timestamp", "invalid_level_order_timestamp"}
    assert age == 5.0

    issues, age = _assess_quote_book_timestamp_health(
        {
            "bids": [
                {"price": "0.42", "size": "5", "timestamp_ms": int((as_of - 1.0) * 1000)},
                {"price": "0.40", "size": "5", "timestamp_ms": int((as_of - 3.0) * 1000)},
            ],
            "asks": [
                {"price": "0.44", "size": "5", "timestamp_ms": int((as_of - 1.0) * 1000)},
                {"price": "0.46", "size": "5", "timestamp_ms": int((as_of - 3.0) * 1000)},
            ],
        },
        as_of_timestamp=as_of,
    )
    assert issues == set()
    assert age == 3.0

    issues, age = _assess_quote_book_timestamp_health(
        {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}], "received_at": as_of},
        as_of_timestamp=as_of,
    )
    assert issues == {"missing_executable_quote_timestamp"}
    assert age == 0.0



def test_quote_book_timestamp_health_splits_collector_provider_and_level_semantics() -> None:
    as_of = dt.datetime(2026, 5, 7, 12, 0, 0, tzinfo=dt.timezone.utc).timestamp()
    issues, age = _assess_quote_book_timestamp_health(
        {
            "request_ts": _coerce_timestamp_seconds("2026-05-07T11:59:59Z"),
            "received_at": "2026-05-07T12:00:00Z",
            "timestamp_ms": int((as_of + 30.0) * 1000),
            "bids": [{"price": "0.40", "size": "5", "updated_at": "2026-05-07T11:57:00Z"}],
            "asks": [{"price": "0.44", "size": "5", "updated_at": "2026-05-07T11:59:58Z"}],
        },
        as_of_timestamp=as_of,
    )

    assert "future_provider_book_timestamp" in issues
    assert "stale_level_order_timestamp" in issues
    assert "future_quote_book_timestamp" in issues
    assert "stale_quote_book_timestamp" in issues
    assert "stale_collector_fetch_timestamp" not in issues
    assert age == 180.0


def test_full_ingest_blocks_future_polymarket_book_timestamp_from_executable_bundle() -> None:
    now = dt.datetime.now(tz=dt.timezone.utc)
    future_ts_ms = int((now + dt.timedelta(seconds=30)).timestamp() * 1000)

    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-future-provider",
                    "conditionId": "c-full-future-provider",
                    "clobTokenIds": '["tok-future"]',
                    "volume": "10",
                    "updatedAt": "2026-01-01T00:00:00Z",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-future-provider"):
            return {"condition_id": "c-full-future-provider", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {
                "timestamp_ms": future_ts_ms,
                "bids": [{"price": "0.40", "size": "5"}],
                "asks": [{"price": "0.44", "size": "5"}],
            }
        if url.startswith("https://clob.polymarket.com/midpoint"):
            raise AssertionError("future timestamp must block before midpoint evidence is accepted")
        if url.startswith("https://clob.polymarket.com/price"):
            raise AssertionError("future timestamp must block before price evidence is accepted")
        if url.startswith("https://clob.polymarket.com/spread"):
            raise AssertionError("future timestamp must block before spread evidence is accepted")
        return {}

    report = PolymarketIngestor(client=PolymarketClient(requester=requester)).ingest_with_report(limit=1)

    assert report.bundles == []
    assert report.discovery_drop_reason_counts == {"future_quote_book_timestamp": 1}
    assert report.quote_book_freshness_ready is False
    assert report.quote_book_freshness_row_issue_counts["future_provider_book_timestamp"] == 1
    assert report.quote_book_freshness_row_issue_counts["future_quote_book_timestamp"] == 1


def test_derive_book_prices_fail_closed_for_one_sided_books() -> None:
    assert _derive_book_prices({"bids": [], "asks": [{"price": "0.44", "size": "5"}]}) == (0.0, 0.0, 0.0)
    assert _derive_book_prices({"bids": [{"price": "0.40", "size": "5"}], "asks": []}) == (0.0, 0.0, 0.0)
    midpoint, price, spread = _derive_book_prices(
        {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
    )
    assert round(midpoint, 8) == 0.42
    assert price == 0.44
    assert round(spread, 8) == 0.04


def test_normal_ingest_reports_full_collection_endpoint_counts() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full",
                    "conditionId": "c-full",
                    "clobTokenIds": '["tok-a", "tok-b"]',
                    "volume": "10",
                    "updatedAt": "2026-01-01T00:00:00Z",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full"):
            return {"condition_id": "c-full", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    started_at = dt.datetime.now(tz=dt.timezone.utc)
    report = ingestor.ingest_with_report(limit=1)
    finished_at = dt.datetime.now(tz=dt.timezone.utc)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-full"]
    snapshot_ts = dt.datetime.fromisoformat(report.bundles[0]["snapshot_ts"].replace("Z", "+00:00"))
    assert started_at.replace(microsecond=0) <= snapshot_ts <= finished_at.replace(microsecond=0)
    assert report.bundles[0]["snapshot_ts"] != "2026-01-01T00:00:00Z"
    assert report.collection_mode == "full"
    assert report.endpoint_call_counts == {
        "get_book": 2,
        "get_clob_market_info": 1,
        "get_midpoint": 2,
        "get_price": 2,
        "get_spread": 2,
        "get_trades": 1,
    }
    assert any(url.startswith("https://data-api.polymarket.com/trades") for url in calls)
    assert any(url.startswith("https://clob.polymarket.com/clob-markets/c-full") for url in calls)
    assert any(url.startswith("https://clob.polymarket.com/midpoint") for url in calls)
    assert any(url.startswith("https://clob.polymarket.com/price") for url in calls)
    assert all("side=BUY" in url for url in calls if url.startswith("https://clob.polymarket.com/price"))
    assert any(url.startswith("https://clob.polymarket.com/spread") for url in calls)


def test_ingest_reports_redacted_endpoint_error_samples_with_aggregate_counts() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            raise RuntimeError(
                "HTTP 403 Bearer sk-live-secret api_key=poly-secret token_id=tok-secret https://example.test/path?token=abc"
            )
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        return {}

    report = PolymarketIngestor(client=PolymarketClient(requester=requester)).ingest_with_report(limit=1)

    assert report.endpoint_error_counts == {"gamma_markets": 1}
    assert report.degradation_reasons == ("endpoint_error:gamma_markets",)
    assert set(report.endpoint_error_samples) == {"gamma_markets"}
    samples = report.endpoint_error_samples["gamma_markets"]
    assert len(samples) == 1
    assert samples[0]["endpoint"] == "gamma_markets"
    assert samples[0]["error_type"] == "RuntimeError"
    assert "[REDACTED]" in samples[0]["message"]
    assert "sk-live-secret" not in samples[0]["message"]
    assert "poly-secret" not in samples[0]["message"]
    assert "tok-secret" not in samples[0]["message"]
    assert "json-secret" not in samples[0]["message"]
    assert "pw-secret" not in samples[0]["message"]
    assert "camel-secret" not in samples[0]["message"]
    assert "pass-secret" not in samples[0]["message"]
    assert "repr-secret" not in samples[0]["message"]
    assert "repr-pass" not in samples[0]["message"]
    assert "token=***" not in samples[0]["message"]



def test_full_ingest_reports_quote_book_freshness_as_ready_for_fresh_timestamps() -> None:
    now = dt.datetime.now(tz=dt.timezone.utc)
    fresh_ts_ms = int(now.timestamp() * 1000)

    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-fresh",
                    "conditionId": "c-full-fresh",
                    "clobTokenIds": '["tok-good"]',
                    "volume": "10",
                    "updatedAt": "2026-01-01T00:00:00Z",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-fresh"):
            return {"condition_id": "c-full-fresh", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {
                "bids": [{"price": "0.40", "size": "5", "ts_ms": fresh_ts_ms}],
                "asks": [{"price": "0.44", "size": "5", "ts_ms": fresh_ts_ms}],
            }
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert report.quote_book_freshness_row_count == 1
    assert report.quote_book_freshness_bundle_count == 1
    assert report.quote_book_freshness_row_issue_counts == {}
    assert report.quote_book_freshness_bundle_issue_counts == {}
    assert report.quote_book_freshness_staleness_threshold_seconds == 120.0
    assert report.quote_book_freshness_max_age_seconds >= 0.0
    assert report.quote_book_freshness_max_age_seconds < 5.0
    assert report.quote_book_freshness_ready is True


def test_full_ingest_marks_stale_and_future_quote_book_timestamps_as_not_ready() -> None:
    now = dt.datetime.now(tz=dt.timezone.utc)

    def _requester(url: str, _timeout: float, *, ts_ms: int):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-stale-future",
                    "conditionId": "c-full-stale-future",
                    "clobTokenIds": '["tok-good"]',
                    "volume": "10",
                    "updatedAt": "2026-01-01T00:00:00Z",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-stale-future"):
            return {"condition_id": "c-full-stale-future", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {
                "bids": [{"price": "0.40", "size": "5", "timestamp_ms": ts_ms}],
                "asks": [{"price": "0.44", "size": "5", "timestamp_ms": ts_ms}],
            }
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    stale_report = PolymarketIngestor(
        client=PolymarketClient(
            requester=lambda url, timeout: _requester(url, timeout, ts_ms=int((now - dt.timedelta(seconds=130)).timestamp() * 1000))
        )
    ).ingest_with_report(limit=1)
    future_report = PolymarketIngestor(
        client=PolymarketClient(
            requester=lambda url, timeout: _requester(url, timeout, ts_ms=int((now + dt.timedelta(seconds=120)).timestamp() * 1000))
        )
    ).ingest_with_report(limit=1)

    assert stale_report.quote_book_freshness_row_issue_counts == {"stale_quote_book_timestamp": 1, "stale_level_order_timestamp": 1}
    assert stale_report.quote_book_freshness_bundle_issue_counts == {"stale_quote_book_timestamp": 1, "stale_level_order_timestamp": 1}
    assert stale_report.quote_book_freshness_ready is False
    assert stale_report.quote_book_freshness_max_age_seconds >= 120.0

    assert future_report.quote_book_freshness_row_issue_counts == {"future_quote_book_timestamp": 1, "future_level_order_timestamp": 1}
    assert future_report.quote_book_freshness_bundle_issue_counts == {"future_quote_book_timestamp": 1, "future_level_order_timestamp": 1}
    assert future_report.quote_book_freshness_ready is False
    assert future_report.quote_book_freshness_max_age_seconds >= 0.0


def test_full_ingest_annotates_books_with_collection_timestamps_when_venue_timestamp_missing() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-missing-ts",
                    "conditionId": "c-full-missing-ts",
                    "clobTokenIds": '["tok-good"]',
                    "volume": "10",
                    "updatedAt": "2026-01-01T00:00:00Z",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-missing-ts"):
            return {"condition_id": "c-full-missing-ts", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    report = PolymarketIngestor(client=PolymarketClient(requester=requester)).ingest_with_report(limit=1)

    assert report.quote_book_freshness_row_issue_counts == {"missing_executable_quote_timestamp": 1}
    assert report.quote_book_freshness_bundle_issue_counts == {"missing_executable_quote_timestamp": 1}
    assert report.quote_book_freshness_ready is False
    assert 0.0 <= report.quote_book_freshness_max_age_seconds <= 2.0
    assert report.bundles[0]["book"].get("request_ts")
    assert report.bundles[0]["book"].get("received_at")
    assert report.bundles[0]["book"].get("snapshot_ts")


def test_full_ingest_drops_ambiguous_duplicate_token_mapping_before_clob_quotes() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-duplicate-token",
                    "conditionId": "c-duplicate-token",
                    "outcomes": '["Yes", "No"]',
                    "clobTokenIds": '["tok-dup", "tok-dup"]',
                    "volume": "20",
                },
                {
                    "id": "m-good",
                    "conditionId": "c-good",
                    "outcomes": '["Yes", "No"]',
                    "clobTokenIds": '["tok-yes", "tok-no"]',
                    "volume": "10",
                },
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-good"):
            return {"condition_id": "c-good", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-duplicate-token"):
            raise AssertionError("duplicate token market should not reach CLOB market-info probing")
        if url.startswith("https://clob.polymarket.com/book"):
            if "tok-dup" in url:
                raise AssertionError("duplicate token market should not reach CLOB book probing")
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-good"]
    assert report.discovery_drop_reason_counts == {"duplicate_clob_token_ids": 1}
    assert all("tok-dup" not in url for url in calls)


def test_full_ingest_drops_ambiguous_token_outcome_mismatch_before_clob_quotes() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-token-outcome-mismatch",
                    "conditionId": "c-token-outcome-mismatch",
                    "outcomes": '["Yes", "No"]',
                    "outcomePrices": '["0.60", "0.40"]',
                    "clobTokenIds": '["tok-bad"]',
                    "volume": "20",
                },
                {
                    "id": "m-good",
                    "conditionId": "c-good",
                    "outcomes": '["Yes", "No"]',
                    "outcomePrices": '["0.55", "0.45"]',
                    "clobTokenIds": '["tok-yes", "tok-no"]',
                    "volume": "10",
                },
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-good"):
            return {"condition_id": "c-good", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-token-outcome-mismatch"):
            raise AssertionError("token/outcome mismatch market should not reach CLOB market-info probing")
        if url.startswith("https://clob.polymarket.com/book"):
            if "tok-bad" in url:
                raise AssertionError("token/outcome mismatch market should not reach CLOB book probing")
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    report = PolymarketIngestor(client=PolymarketClient(requester=requester)).ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-good"]
    assert report.discovery_drop_reason_counts == {"token_outcome_count_mismatch": 1}
    assert all("c-token-outcome-mismatch" not in url for url in calls)


def test_discovery_override_ingest_drops_duplicate_token_mapping_before_clob_quotes() -> None:
    class DuplicateDiscoveryIngestor(PolymarketIngestor):
        def discover_markets_with_report(self, limit: int = 50) -> MarketDiscoveryReport:
            return MarketDiscoveryReport(
                markets=[
                    {
                        "id": "m-duplicate-token-override",
                        "condition_id": "c-duplicate-token-override",
                        "outcomes": ["Yes", "No"],
                        "outcome_prices": [0.7, 0.3],
                        "clob_token_ids": ["tok-dup", "tok-dup"],
                    }
                ],
                discovery_markets_primary_count=1,
                discovery_markets_event_count=0,
                discovery_discovered_total=1,
                source_by_market_id={"m-duplicate-token-override": "primary"},
            )

    def requester(url: str, _timeout: float):
        raise AssertionError(f"duplicate token market should not reach CLOB probing: {url}")

    report = DuplicateDiscoveryIngestor(client=PolymarketClient(requester=requester)).ingest_with_report(limit=1)

    assert report.bundles == []
    assert report.discovery_book_probe_attempts == 0
    assert report.discovery_drop_reason_counts == {"duplicate_clob_token_ids": 1}
    assert report.endpoint_call_counts == {}


def test_full_ingest_reports_degraded_quote_failures_without_zero_default_tokens() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-degraded",
                    "conditionId": "c-full-degraded",
                    "clobTokenIds": '["tok-bad-mid", "tok-bad-price", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-degraded"):
            return {"condition_id": "c-full-degraded", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            if "tok-bad-mid" in url:
                return {}
            return {"mid_price": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            if "tok-bad-price" in url:
                raise TimeoutError("price timed out")
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert report.collection_mode == "full"
    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-full-degraded"]
    assert set(report.bundles[0]["token_data"]) == {"tok-good"}
    assert report.endpoint_error_counts == {"get_price": 1}
    assert report.schema_miss_counts == {"get_midpoint": 1}
    assert report.degraded is True
    assert report.degradation_reasons == ("endpoint_error:get_price", "schema_miss:get_midpoint")


def test_full_ingest_blocks_non_finite_and_out_of_range_quote_numbers() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-invalid-quote-numbers",
                    "conditionId": "c-full-invalid-quote-numbers",
                    "clobTokenIds": '["tok-nan-mid", "tok-over-price", "tok-inf-spread", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-invalid-quote-numbers"):
            return {"condition_id": "c-full-invalid-quote-numbers", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            if "tok-nan-mid" in url:
                return {"mid_price": "NaN"}
            return {"mid_price": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            if "tok-over-price" in url:
                return {"price": "1.20"}
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            if "tok-inf-spread" in url:
                return {"spread": "Infinity"}
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-full-invalid-quote-numbers"]
    assert set(report.bundles[0]["token_data"]) == {"tok-good"}
    assert report.bundles[0]["token_quote_block_reason_counts"] == {
        "invalid_quote_number:get_midpoint": 1,
        "invalid_quote_number:get_price": 1,
        "invalid_quote_number:get_spread": 1,
    }
    assert report.endpoint_error_counts == {}
    assert report.schema_miss_counts == {}


def test_full_ingest_blocks_one_sided_and_crossed_books_before_quote_prices() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-invalid-books",
                    "conditionId": "c-full-invalid-books",
                    "clobTokenIds": '["tok-one-sided", "tok-crossed", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-invalid-books"):
            return {"condition_id": "c-full-invalid-books", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            if "tok-one-sided" in url:
                return {"bids": [], "asks": [{"price": "0.44", "size": "5"}]}
            if "tok-crossed" in url:
                return {"bids": [{"price": "0.55", "size": "5"}], "asks": [{"price": "0.50", "size": "5"}]}
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid_price": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-full-invalid-books"]
    assert set(report.bundles[0]["token_data"]) == {"tok-good"}
    assert report.bundles[0]["token_quote_block_reason_counts"] == {
        "crossed_book": 1,
        "one_sided_or_empty_book": 1,
    }
    assert report.endpoint_call_counts == {
        "get_book": 3,
        "get_clob_market_info": 1,
        "get_midpoint": 1,
        "get_price": 1,
        "get_spread": 1,
        "get_trades": 1,
    }
    assert not any("tok-one-sided" in url for url in calls if url.startswith("https://clob.polymarket.com/midpoint"))
    assert not any("tok-crossed" in url for url in calls if url.startswith("https://clob.polymarket.com/midpoint"))


def test_full_ingest_blocks_invalid_book_level_probability_prices_before_quote_prices() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-invalid-book-prices",
                    "conditionId": "c-full-invalid-book-prices",
                    "clobTokenIds": '["tok-over-bid", "tok-inf-ask", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-invalid-book-prices"):
            return {"condition_id": "c-full-invalid-book-prices", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            if "tok-over-bid" in url:
                return {"bids": [{"price": "1.20", "size": "5"}], "asks": [{"price": "1.25", "size": "5"}]}
            if "tok-inf-ask" in url:
                return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "Infinity", "size": "5"}]}
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid_price": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-full-invalid-book-prices"]
    assert set(report.bundles[0]["token_data"]) == {"tok-good"}
    assert report.bundles[0]["token_quote_block_reason_counts"] == {"invalid_book_price": 2}
    assert report.endpoint_call_counts == {
        "get_book": 3,
        "get_clob_market_info": 1,
        "get_midpoint": 1,
        "get_price": 1,
        "get_spread": 1,
        "get_trades": 1,
    }
    assert not any("tok-over-bid" in url for url in calls if url.startswith("https://clob.polymarket.com/midpoint"))
    assert not any("tok-inf-ask" in url for url in calls if url.startswith("https://clob.polymarket.com/midpoint"))


def test_full_ingest_blocks_invalid_book_level_sizes_before_quote_prices() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-invalid-book-sizes",
                    "conditionId": "c-full-invalid-book-sizes",
                    "clobTokenIds": '["tok-zero-bid-size", "tok-missing-ask-size", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-invalid-book-sizes"):
            return {"condition_id": "c-full-invalid-book-sizes", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            if "tok-zero-bid-size" in url:
                return {"bids": [{"price": "0.40", "size": "0"}], "asks": [{"price": "0.44", "size": "5"}]}
            if "tok-missing-ask-size" in url:
                return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44"}]}
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid_price": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.44"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-full-invalid-book-sizes"]
    assert set(report.bundles[0]["token_data"]) == {"tok-good"}
    assert report.bundles[0]["token_quote_block_reason_counts"] == {"invalid_book_size": 2}
    assert report.endpoint_call_counts == {
        "get_book": 3,
        "get_clob_market_info": 1,
        "get_midpoint": 1,
        "get_price": 1,
        "get_spread": 1,
        "get_trades": 1,
    }
    assert not any("tok-zero-bid-size" in url for url in calls if url.startswith("https://clob.polymarket.com/midpoint"))
    assert not any("tok-missing-ask-size" in url for url in calls if url.startswith("https://clob.polymarket.com/midpoint"))


def test_full_ingest_reports_endpoint_error_drop_reason_when_all_quotes_fail() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-full-price-down",
                    "conditionId": "c-full-price-down",
                    "clobTokenIds": '["tok-a", "tok-b"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": []}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-full-price-down"):
            return {"condition_id": "c-full-price-down", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/book"):
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid_price": "0.42"}
        if url.startswith("https://clob.polymarket.com/price"):
            raise TimeoutError("price endpoint down")
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.04"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1)

    assert report.bundles == []
    assert report.collection_mode == "full"
    assert report.endpoint_error_counts == {"get_price": 2}
    assert report.discovery_drop_reason_counts == {"endpoint_error:get_price": 1}
    assert report.degraded is True
    assert report.degradation_reasons == ("endpoint_error:get_price",)


def test_ingest_reports_gamma_discovery_transport_errors_as_degraded_telemetry() -> None:
    class _GammaErrorClient(_DiscoveryClient):
        def get_markets(self, limit: int = 50, offset: int = 0) -> list[dict]:
            raise TimeoutError("gamma markets down")

    report = PolymarketIngestor(client=_GammaErrorClient(markets=[], events=[])).ingest_with_report(limit=1)  # type: ignore[arg-type]

    assert report.bundles == []
    assert report.endpoint_error_counts == {"gamma_markets": 1}
    assert report.degraded is True
    assert report.degradation_reasons == ("endpoint_error:gamma_markets",)


def test_ingest_reports_gamma_discovery_schema_misses_as_degraded_telemetry() -> None:
    class _GammaSchemaClient(_DiscoveryClient):
        def get_markets(self, limit: int = 50, offset: int = 0):
            return {"markets": []}

        def get_events(self, limit: int = 50, offset: int = 0):
            return {"events": []}

    report = PolymarketIngestor(client=_GammaSchemaClient(markets=[], events=[])).ingest_with_report(limit=1)  # type: ignore[arg-type]

    assert report.bundles == []
    assert report.schema_miss_counts == {"gamma_events": 1, "gamma_markets": 1}
    assert report.degraded is True
    assert report.degradation_reasons == ("schema_miss:gamma_events", "schema_miss:gamma_markets")


def test_wide_base_ingest_uses_book_only_collection_and_reports_endpoint_counts() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-wide",
                    "conditionId": "c-wide",
                    "clobTokenIds": '["tok-a", "tok-b"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://clob.polymarket.com/book"):
            if "tok-a" in url:
                return {"bids": [{"price": "0.40", "size": "7"}], "asks": [{"price": "0.44", "size": "3"}]}
            return {"bids": [{"price": "0.60", "size": "5"}], "asks": [{"price": "0.62", "size": "2"}]}
        if url.startswith("https://data-api.polymarket.com/trades"):
            return {"trades": [{"price": "0.41"}]}
        if url.startswith("https://clob.polymarket.com/clob-markets/c-wide"):
            return {"condition_id": "c-wide", "minimum_tick_size": "0.001"}
        if url.startswith("https://clob.polymarket.com/midpoint"):
            return {"mid": "0.50"}
        if url.startswith("https://clob.polymarket.com/price"):
            return {"price": "0.51"}
        if url.startswith("https://clob.polymarket.com/spread"):
            return {"spread": "0.01"}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1, discovery_limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-wide"]
    bundle = report.bundles[0]
    assert bundle["token_id"] == "tok-a"
    assert round(bundle["midpoint"], 8) == 0.42
    assert bundle["price"] == 0.44
    assert round(bundle["spread"], 8) == 0.04
    assert bundle["trades"] == []
    assert round(bundle["token_data"]["tok-b"]["midpoint"], 8) == 0.61
    assert bundle["token_data"]["tok-b"]["price"] == 0.62
    assert round(bundle["token_data"]["tok-b"]["spread"], 8) == 0.02
    assert report.collection_mode == "book_only"
    assert report.endpoint_call_counts == {"get_book": 2}
    assert not any(url.startswith("https://data-api.polymarket.com/trades") for url in calls)
    assert not any(url.startswith("https://clob.polymarket.com/clob-markets/c-wide") for url in calls)
    assert not any(url.startswith("https://clob.polymarket.com/midpoint") for url in calls)
    assert not any(url.startswith("https://clob.polymarket.com/price") for url in calls)
    assert not any(url.startswith("https://clob.polymarket.com/spread") for url in calls)


def test_wide_base_ingest_reports_api_errors_and_schema_misses_as_degraded_telemetry() -> None:
    class _TelemetryClient(_DiscoveryClient):
        def __init__(self) -> None:
            super().__init__(
                markets=[
                    _market("m-timeout", "tok-timeout", volume=30),
                    _market("m-schema", "tok-schema", volume=20),
                    _market("m-good", "tok-good", volume=10),
                ],
                events=[],
            )

        def get_book(self, token_id: str):
            if token_id == "tok-timeout":
                raise TimeoutError("book timed out token_id=tok-timeout api_key=book-secret")
            if token_id == "tok-schema":
                return []
            return {"bids": [{"price": "0.60", "size": "5"}], "asks": [{"price": "0.62", "size": "5"}]}

    ingestor = PolymarketIngestor(client=_TelemetryClient())  # type: ignore[arg-type]

    report = ingestor.ingest_with_report(limit=1, discovery_limit=3, book_probe_limit=3)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-good"]
    assert report.collection_mode == "book_only"
    assert report.endpoint_call_counts == {"get_book": 3}
    assert report.endpoint_error_counts == {"get_book": 1}
    assert report.schema_miss_counts == {"get_book": 1}
    assert report.degraded is True
    assert report.degradation_reasons == ("endpoint_error:get_book", "schema_miss:get_book")
    assert report.endpoint_error_samples["get_book"][0]["endpoint"] == "get_book"
    assert report.endpoint_error_samples["get_book"][0]["error_type"] == "TimeoutError"
    assert "[REDACTED]" in report.endpoint_error_samples["get_book"][0]["message"]
    assert "tok-timeout" not in report.endpoint_error_samples["get_book"][0]["message"]
    assert "book-secret" not in report.endpoint_error_samples["get_book"][0]["message"]
    assert report.discovery_drop_reason_counts == {"no_usable_book": 2}



def test_wide_base_ingest_skips_one_sided_books_instead_of_zero_spread_quotes() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-one-sided",
                    "conditionId": "c-one-sided",
                    "clobTokenIds": '["tok-ask-only", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://clob.polymarket.com/book") and "tok-ask-only" in url:
            return {"bids": [], "asks": [{"price": "0.44", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/book") and "tok-good" in url:
            return {"bids": [{"price": "0.60", "size": "5"}], "asks": [{"price": "0.62", "size": "5"}]}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1, discovery_limit=1)

    assert report.collection_mode == "book_only"
    assert report.endpoint_call_counts == {"get_book": 2}
    bundle = report.bundles[0]
    assert bundle["token_id"] == "tok-good"
    assert set(bundle["token_data"].keys()) == {"tok-good"}
    assert bundle["token_quote_block_reason_counts"] == {"one_sided_or_empty_book": 1}
    assert bundle["midpoint"] == 0.61
    assert bundle["price"] == 0.62
    assert round(bundle["spread"], 8) == 0.02


def test_wide_base_ingest_skips_invalid_book_level_probability_prices() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-invalid-wide-book-prices",
                    "conditionId": "c-invalid-wide-book-prices",
                    "clobTokenIds": '["tok-over-ask", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://clob.polymarket.com/book") and "tok-over-ask" in url:
            return {"bids": [{"price": "0.98", "size": "5"}], "asks": [{"price": "1.20", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/book") and "tok-good" in url:
            return {"bids": [{"price": "0.60", "size": "5"}], "asks": [{"price": "0.62", "size": "5"}]}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1, discovery_limit=1)

    assert report.collection_mode == "book_only"
    assert report.endpoint_call_counts == {"get_book": 2}
    bundle = report.bundles[0]
    assert bundle["token_id"] == "tok-good"
    assert set(bundle["token_data"].keys()) == {"tok-good"}
    assert bundle["token_quote_block_reason_counts"] == {"invalid_book_price": 1}
    assert bundle["midpoint"] == 0.61
    assert bundle["price"] == 0.62
    assert round(bundle["spread"], 8) == 0.02


def test_wide_base_ingest_skips_invalid_book_level_sizes_instead_of_deriving_quotes() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-invalid-wide-book-sizes",
                    "conditionId": "c-invalid-wide-book-sizes",
                    "clobTokenIds": '["tok-bool-size", "tok-good"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://clob.polymarket.com/book") and "tok-bool-size" in url:
            return {"bids": [{"price": "0.60", "size": True}], "asks": [{"price": "0.62", "size": "5"}]}
        if url.startswith("https://clob.polymarket.com/book") and "tok-good" in url:
            return {"bids": [{"price": "0.60", "size": "5"}], "asks": [{"price": "0.62", "size": "5"}]}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1, discovery_limit=1)

    assert report.collection_mode == "book_only"
    assert report.endpoint_call_counts == {"get_book": 2}
    bundle = report.bundles[0]
    assert bundle["token_id"] == "tok-good"
    assert set(bundle["token_data"].keys()) == {"tok-good"}
    assert bundle["token_quote_block_reason_counts"] == {"invalid_book_size": 1}
    assert bundle["midpoint"] == 0.61
    assert bundle["price"] == 0.62
    assert round(bundle["spread"], 8) == 0.02


def test_wide_base_ingest_reports_one_sided_books_as_specific_drop_reason() -> None:
    def requester(url: str, _timeout: float):
        if url.startswith("https://gamma-api.polymarket.com/markets"):
            return [
                {
                    "id": "m-one-sided-only",
                    "conditionId": "c-one-sided-only",
                    "clobTokenIds": '["tok-ask-only"]',
                    "volume": "10",
                }
            ]
        if url.startswith("https://gamma-api.polymarket.com/events"):
            return []
        if url.startswith("https://clob.polymarket.com/book"):
            return {"bids": [], "asks": [{"price": "0.44", "size": "5"}]}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.ingest_with_report(limit=1, discovery_limit=1)

    assert report.bundles == []
    assert report.collection_mode == "book_only"
    assert report.endpoint_call_counts == {"get_book": 1}
    assert report.discovery_drop_reason_counts == {"one_sided_or_empty_book": 1}


def _market(market_id: str, token_id: str | None = None, *, volume: float = 0.0) -> dict:
    return {
        "id": market_id,
        "condition_id": f"condition-{market_id}",
        "clob_token_ids": [] if token_id is None else [token_id],
        "volume": volume,
    }


def test_collect_market_bundle_skips_tokens_with_transport_errors() -> None:
    def requester(url: str, _timeout: float):
        if "/book" in url and "bad-token" in url:
            raise TimeoutError("bad token")
        if "/book" in url:
            return {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}
        if "/midpoint" in url:
            return {"mid": "0.5"}
        if "/price" in url:
            return {"price": "0.5"}
        if "/spread" in url:
            return {"spread": "0.01"}
        if "/trades" in url:
            return {"trades": []}
        return []

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))
    bundle = ingestor.collect_market_bundle(
        {
            "id": "m1",
            "clob_token_ids": ["bad-token", "good-token"],
            "condition_id": "c1",
        }
    )

    assert set(bundle["token_data"].keys()) == {"good-token"}
    assert bundle["midpoint"] == 0.5
    assert bundle["token_id"] == "good-token"


def test_collect_market_bundle_attaches_clob_market_info_once_per_market() -> None:
    calls: list[str] = []

    def requester(url: str, _timeout: float):
        calls.append(url)
        if "/clob-markets/c1" in url:
            return {
                "condition_id": "c1",
                "minimum_tick_size": "0.001",
                "minimum_order_size": "5",
                "seconds_delay": 4,
                "maker_base_fee": 0,
                "taker_base_fee": 300,
                "rewards": {"min_size": "20", "max_spread": "3"},
                "tags": ["finance"],
                "clearBookOnStart": False,
            }
        if "/book" in url:
            return {
                "bids": [{"price": "0.49", "size": "5"}],
                "asks": [{"price": "0.51", "size": "5"}],
                "tick_size": "0.01",
                "min_order_size": "10",
            }
        if "/midpoint" in url:
            return {"mid": "0.5"}
        if "/price" in url:
            return {"price": "0.5"}
        if "/spread" in url:
            return {"spread": "0.01"}
        if "/trades" in url:
            return {"trades": []}
        return []

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))
    bundle = ingestor.collect_market_bundle(
        {
            "id": "m1",
            "clob_token_ids": ["tok-a", "tok-b"],
            "condition_id": "c1",
        }
    )

    assert bundle["market_info"]["minimum_tick_size"] == 0.001
    assert bundle["market_info"]["minimum_order_size"] == 5.0
    assert bundle["market_info"]["seconds_delay"] == 4.0
    assert bundle["market_info"]["taker_base_fee"] == 300.0
    assert bundle["market_info"]["rewards_min_size"] == 20.0
    assert bundle["market_info"]["rewards_max_spread"] == 3.0
    assert bundle["market_info"]["market_tags"] == ("finance",)
    assert bundle["token_data"]["tok-a"]["market_info"] == bundle["market_info"]
    assert len([url for url in calls if "/clob-markets/c1" in url]) == 1


def test_ingest_skips_markets_that_fail_bundle_collection() -> None:
    class _FakeIngestor(PolymarketIngestor):
        def discover_markets(self, limit: int = 50):
            return [
                {"id": "m1", "clob_token_ids": ["bad-token"], "condition_id": "c1"},
                {"id": "m2", "clob_token_ids": ["good-token"], "condition_id": "c2"},
            ]

    def requester(url: str, _timeout: float):
        if "/book" in url and "bad-token" in url:
            raise TimeoutError("bad token")
        if "/book" in url:
            return {"bids": [{"price": "0.49", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]}
        if "/midpoint" in url:
            return {"mid": "0.5"}
        if "/price" in url:
            return {"price": "0.5"}
        if "/spread" in url:
            return {"spread": "0.01"}
        if "/trades" in url:
            return {"trades": []}
        return []

    ingestor = _FakeIngestor(client=PolymarketClient(requester=requester))
    bundles = ingestor.ingest(limit=10)

    assert len(bundles) == 1
    assert bundles[0]["market"]["id"] == "m2"


def test_ingestor_uses_markets_and_events_with_dedup() -> None:
    def requester(url: str, _timeout: float):
        if "/markets" in url:
            return [{"id": "m1", "clobTokenIds": '["t1"]', "conditionId": "c1"}]
        if "/events" in url:
            return [{"markets": [{"id": "m2", "clobTokenIds": '["t2"]', "conditionId": "c2"}, {"id": "m1", "clobTokenIds": '["t1"]', "conditionId": "c1"}]}]
        if "/book" in url:
            return {}
        if "/midpoint" in url:
            return {"mid": "0.5"}
        if "/price" in url:
            return {"price": "0.5"}
        if "/spread" in url:
            return {"spread": "0.01"}
        if "/trades" in url:
            return {"trades": []}
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))
    discovered = ingestor.discover_markets(limit=10)
    ids = {m["id"] for m in discovered}
    assert ids == {"m1", "m2"}


def test_discover_markets_with_report_preserves_sources_without_changing_public_api() -> None:
    def requester(url: str, _timeout: float):
        if "/markets" in url:
            return [{"id": "m-primary", "clobTokenIds": '["tok-primary"]', "conditionId": "c-primary"}]
        if "/events" in url:
            return [
                {
                    "markets": [
                        {"id": "m-event", "clobTokenIds": '["tok-event"]', "conditionId": "c-event"},
                        {"id": "m-primary", "clobTokenIds": '["tok-primary"]', "conditionId": "c-primary"},
                    ]
                }
            ]
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    public_markets = ingestor.discover_markets(limit=10)
    report = ingestor.discover_markets_with_report(limit=10)

    assert [market["id"] for market in public_markets] == ["m-primary", "m-event"]
    assert [market["id"] for market in report.markets] == ["m-primary", "m-event"]
    assert report.discovery_markets_primary_count == 1
    assert report.discovery_markets_event_count == 1
    assert report.discovery_discovered_total == 2
    assert report.discovery_duplicate_market_count == 1
    assert report.source_by_market_id == {"m-primary": "primary", "m-event": "event"}


def test_discover_markets_keeps_legacy_event_expansion_beyond_raw_limit() -> None:
    def requester(url: str, _timeout: float):
        if "/markets" in url:
            return [{"id": "m-primary", "clobTokenIds": '["tok-primary"]', "conditionId": "c-primary"}]
        if "/events" in url:
            return [
                {
                    "markets": [
                        {"id": f"m-event-{index}", "clobTokenIds": f'["tok-event-{index}"]', "conditionId": f"c-event-{index}"}
                        for index in range(5)
                    ]
                }
            ]
        return {}

    ingestor = PolymarketIngestor(client=PolymarketClient(requester=requester))

    report = ingestor.discover_markets_with_report(limit=1)

    assert [market["id"] for market in report.markets] == [
        "m-primary",
        "m-event-0",
        "m-event-1",
        "m-event-2",
        "m-event-3",
        "m-event-4",
    ]
    assert report.discovery_markets_primary_count == 1
    assert report.discovery_markets_event_count == 5
    assert report.discovery_discovered_total == 6
    assert report.discovery_candidate_rows_seen == 6


def test_ingest_with_report_counts_drop_reasons_and_preserves_ingest_api() -> None:
    class _FakeIngestor(PolymarketIngestor):
        def discover_markets_with_report(self, limit: int = 50) -> MarketDiscoveryReport:
            return MarketDiscoveryReport(
                markets=[
                    {"id": "m-no-token", "clob_token_ids": [], "condition_id": "c-no-token"},
                    {"id": "m-no-book", "clob_token_ids": ["tok-empty"], "condition_id": "c-no-book"},
                    {"id": "m-error", "clob_token_ids": ["tok-error"], "condition_id": "c-error"},
                    {"id": "m-good", "clob_token_ids": ["tok-good"], "condition_id": "c-good"},
                ],
                discovery_markets_primary_count=2,
                discovery_markets_event_count=2,
                discovery_discovered_total=4,
                source_by_market_id={
                    "m-no-token": "event",
                    "m-no-book": "event",
                    "m-error": "primary",
                    "m-good": "primary",
                },
            )

        def collect_market_bundle(self, market: dict) -> dict:
            if market["id"] == "m-error":
                raise RuntimeError("collection failed")
            if market["id"] == "m-no-book":
                return {"market": market, "token_data": {}}
            return {"market": market, "token_data": {"tok-good": {"book": {"bids": []}}}}

    ingestor = _FakeIngestor(client=PolymarketClient(requester=lambda _url, _timeout: {}))

    public_bundles = ingestor.ingest(limit=10)
    report = ingestor.ingest_with_report(limit=10)

    assert [bundle["market"]["id"] for bundle in public_bundles] == ["m-good"]
    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-good"]
    assert isinstance(report, IngestReport)
    assert report.discovery_markets_primary_count == 2
    assert report.discovery_markets_event_count == 2
    assert report.discovery_discovered_total == 4
    assert report.discovery_usable_bundle_total == 1
    assert report.discovery_drop_reason_counts == {
        "bundle_collection_error": 1,
        "no_clob_token_ids": 1,
        "no_usable_book": 1,
    }
    assert report.source_by_market_id["m-good"] == "primary"


def test_legacy_discovery_report_total_is_preserved_when_source_map_is_partial() -> None:
    class _PartialSourceReportIngestor(PolymarketIngestor):
        def discover_markets_with_report(self, limit: int = 50) -> MarketDiscoveryReport:
            return MarketDiscoveryReport(
                markets=[{"id": "m-good", "clob_token_ids": ["tok-good"], "condition_id": "c-good"}],
                discovery_markets_primary_count=1,
                discovery_markets_event_count=0,
                discovery_discovered_total=1,
                source_by_market_id={},
            )

        def collect_market_bundle(self, market: dict) -> dict:
            return {"market": market, "token_data": {"tok-good": {"book": {"bids": []}}}}

    ingestor = _PartialSourceReportIngestor(client=PolymarketClient(requester=lambda _url, _timeout: {}))

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-good"]
    assert report.discovery_markets_primary_count == 1
    assert report.discovery_discovered_total == 1
    assert report.discovery_usable_bundle_total == 1
    assert report.source_by_market_id == {}


def test_ingest_targets_usable_primary_bundles_before_events() -> None:
    client = _DiscoveryClient(
        markets=[
            _market("m-primary-1", "tok-primary-1"),
            _market("m-primary-2", "tok-primary-2"),
            _market("m-primary-3", "tok-primary-3"),
        ],
        events=[{"markets": [_market("m-event", "tok-event")]}],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-primary-1", "m-primary-2"]
    assert client.calls == [("markets", 6)]
    assert ingestor.collected_market_ids == ["m-primary-1", "m-primary-2"]
    assert report.discovery_usable_bundle_target == 2
    assert report.discovery_usable_bundle_total == 2
    assert report.discovery_book_probe_attempts == 2
    assert report.discovery_usable_bundle_shortfall == 0
    assert report.discovery_budget_exhausted is False


def test_ingest_uses_keyset_pagination_when_available(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 2, raising=False)
    client = _KeysetDiscoveryClient(
        market_pages=[
            ([_market("m-no-token-1"), _market("m-no-token-2")], "cursor-2"),
            ([_market("m-good", "tok-good")], ""),
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-good"]
    assert client.calls == [("markets_keyset", 2, ""), ("markets_keyset", 1, "cursor-2")]
    assert report.discovery_gamma_pagination_enabled is True
    assert report.discovery_gamma_pagination_mode == "keyset"
    assert report.discovery_gamma_market_offsets == ()
    assert report.discovery_gamma_markets_pages_fetched == 2
    assert report.discovery_gamma_keyset_missing_cursor_count == 0
    assert report.discovery_gamma_keyset_duplicate_cursor_count == 0
    assert report.discovery_universe_complete is True
    assert report.discovery_universe_stop_reason == "target_reached"
    assert report.discovery_universe_blockers == ()


def test_keyset_pagination_reports_missing_cursor_miss_telemetry(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 2, raising=False)
    client = _KeysetDiscoveryClient(
        market_pages=[
            ([_market("m-no-token-1"), _market("m-no-token-2")], ""),
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert report.bundles == []
    assert client.calls == [("markets_keyset", 2, ""), ("events_keyset", 2, "")]
    assert report.discovery_gamma_pagination_mode == "keyset"
    assert report.discovery_gamma_keyset_missing_cursor_count == 1
    assert report.discovery_gamma_keyset_duplicate_cursor_count == 0
    assert report.discovery_usable_bundle_shortfall == 1
    assert report.discovery_universe_complete is False
    assert report.discovery_universe_stop_reason == "missing_keyset_cursor"
    assert report.discovery_universe_blockers == ("missing_keyset_cursor", "event_candidates_exhausted")


def test_keyset_pagination_reports_duplicate_cursor_stops_discovery(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 2, raising=False)
    client = _KeysetDiscoveryClient(
        market_pages=[
            ([_market("m-no-token-1"), _market("m-no-token-2")], "cursor-1"),
            ([], "cursor-1"),
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert report.bundles == []
    assert client.calls == [("markets_keyset", 2, ""), ("markets_keyset", 1, "cursor-1"), ("events_keyset", 2, "")]
    assert report.discovery_gamma_pagination_mode == "keyset"
    assert report.discovery_gamma_keyset_missing_cursor_count == 0
    assert report.discovery_gamma_keyset_duplicate_cursor_count == 1
    assert report.discovery_universe_complete is False
    assert report.discovery_universe_stop_reason == "duplicate_keyset_cursor"
    assert report.discovery_universe_blockers == ("duplicate_keyset_cursor", "event_candidates_exhausted")


def test_ingest_paginates_gamma_primary_rows_before_event_fallback(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 2, raising=False)
    client = _DiscoveryClient(
        markets=[
            _market("m-primary-no-token-1"),
            _market("m-primary-no-token-2"),
            _market("m-primary-good", "tok-primary-good"),
        ],
        events=[{"markets": [_market("m-event-unneeded", "tok-event-unneeded")]}],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-primary-good"]
    assert client.calls == [("markets", 2), ("markets", 1, 2)]
    assert report.discovery_markets_primary_count == 3
    assert report.discovery_markets_event_count == 0
    assert report.discovery_candidate_budget == 6
    assert report.discovery_candidate_rows_seen == 3
    assert report.discovery_drop_reason_counts == {"no_clob_token_ids": 2}
    assert report.discovery_gamma_pagination_enabled is True
    assert report.discovery_gamma_page_size == 2
    assert report.discovery_gamma_markets_pages_fetched == 2
    assert report.discovery_gamma_events_pages_fetched == 0
    assert report.discovery_gamma_market_offsets == (0, 2)
    assert report.discovery_gamma_event_offsets == ()


def test_ingest_supplements_with_events_until_usable_target_when_primary_is_insufficient() -> None:
    client = _DiscoveryClient(
        markets=[_market("m-primary", "tok-primary")],
        events=[
            {
                "markets": [
                    _market("m-event-no-token"),
                    _market("m-event-1", "tok-event-1"),
                    _market("m-event-2", "tok-event-2"),
                    _market("m-event-extra", "tok-event-extra"),
                ]
            }
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=3)

    assert [bundle["market"]["id"] for bundle in report.bundles] == [
        "m-primary",
        "m-event-1",
        "m-event-2",
    ]
    assert client.calls == [("markets", 9), ("events", 9)]
    assert ingestor.collected_market_ids == ["m-primary", "m-event-1", "m-event-2"]
    assert report.discovery_drop_reason_counts == {"no_clob_token_ids": 1}
    assert report.discovery_markets_primary_count == 1
    assert report.discovery_markets_event_count == 3
    assert report.discovery_candidate_rows_seen == 4
    assert report.discovery_usable_bundle_shortfall == 0


def test_event_rows_without_clob_token_ids_do_not_satisfy_target() -> None:
    client = _DiscoveryClient(
        markets=[],
        events=[{"markets": [_market("m-event-no-token")]}],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1)

    assert report.bundles == []
    assert report.discovery_drop_reason_counts == {"no_clob_token_ids": 1}
    assert report.discovery_usable_bundle_total == 0
    assert report.discovery_usable_bundle_shortfall == 1
    assert report.discovery_exhaustion_reason_counts == {"event_candidates_exhausted": 1}


def test_rows_with_unusable_books_do_not_satisfy_target() -> None:
    client = _DiscoveryClient(markets=[_market("m-no-book", "tok-no-book")])
    ingestor = _BundleCollectingIngestor(client=client, unusable_ids={"m-no-book"})

    report = ingestor.ingest_with_report(limit=1)

    assert report.bundles == []
    assert ingestor.collected_market_ids == ["m-no-book"]
    assert report.discovery_drop_reason_counts == {"no_usable_book": 1}
    assert report.discovery_book_probe_attempts == 1
    assert report.discovery_usable_bundle_shortfall == 1


def test_duplicate_markets_from_events_are_probed_once_and_keep_primary_source() -> None:
    client = _DiscoveryClient(
        markets=[_market("m-dup", "tok-primary")],
        events=[{"markets": [_market("m-dup", "tok-event-dup"), _market("m-event", "tok-event")]}],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-dup", "m-event"]
    assert ingestor.collected_market_ids == ["m-dup", "m-event"]
    assert report.discovery_duplicate_market_count == 1
    assert report.source_by_market_id == {"m-dup": "primary", "m-event": "event"}
    assert report.discovery_markets_primary_count == 1
    assert report.discovery_markets_event_count == 1


def test_ingest_stops_fetching_and_probing_when_usable_target_is_reached() -> None:
    client = _DiscoveryClient(
        markets=[_market("m-target", "tok-target"), _market("m-extra", "tok-extra")],
        events=[{"markets": [_market("m-event-extra", "tok-event-extra")]}],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    bundles = ingestor.ingest(limit=1)

    assert [bundle["market"]["id"] for bundle in bundles] == ["m-target"]
    assert client.calls == [("markets", 3)]
    assert ingestor.collected_market_ids == ["m-target"]


def test_target_unmet_emits_shortfall_and_bounded_exhaustion_telemetry() -> None:
    client = _DiscoveryClient(
        markets=[_market(f"m-primary-{index}") for index in range(20)],
        events=[{"markets": [_market(f"m-event-{index}")]} for index in range(20)],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2)

    assert report.bundles == []
    assert client.calls == [("markets", 6), ("events", 6)]
    assert report.discovery_usable_bundle_target == 2
    assert report.discovery_candidate_budget == 12
    assert report.discovery_candidate_rows_seen == 12
    assert report.discovery_drop_reason_counts == {"no_clob_token_ids": 12}
    assert report.discovery_usable_bundle_shortfall == 2
    assert report.discovery_budget_exhausted is True
    assert report.discovery_exhaustion_reason_counts == {"candidate_budget_exhausted": 1}


def test_wide_discovery_prefilters_and_caps_expensive_book_probes(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 2, raising=False)
    client = _DiscoveryClient(
        markets=[
            _market("m-low", "tok-low", volume=1.0),
            _market("m-high", "tok-high", volume=100.0),
            _market("m-no-token", volume=200.0),
            _market("m-mid", "tok-mid", volume=50.0),
            _market("m-extra", "tok-extra", volume=10.0),
        ],
        events=[{"markets": [_market("m-event-unneeded", "tok-event", volume=500.0)]}],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2, discovery_limit=5, book_probe_limit=1)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-high"]
    assert ingestor.collected_market_ids == ["m-high"]
    assert client.calls == [("markets", 2), ("markets", 2, 2), ("markets", 1, 4)]
    assert report.discovery_wide_mode_enabled is True
    assert report.discovery_usable_bundle_target == 2
    assert report.discovery_candidate_budget == 5
    assert report.discovery_candidate_rows_seen == 5
    assert report.discovery_discovered_total == 5
    assert report.discovery_prefilter_passed_count == 4
    assert report.discovery_drop_reason_counts == {"no_clob_token_ids": 1}
    assert report.discovery_book_probe_budget == 1
    assert report.discovery_book_probe_attempts == 1
    assert report.discovery_book_probe_budget_exhausted is True
    assert report.discovery_usable_bundle_shortfall == 1
    assert report.discovery_exhaustion_reason_counts == {"book_probe_budget_exhausted": 1}
    assert report.discovery_gamma_pagination_enabled is True
    assert report.discovery_gamma_market_offsets == (0, 2, 4)
    assert report.discovery_gamma_event_offsets == ()


def test_wide_discovery_reports_coverage_aware_sampling_gaps_when_target_reached(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 10, raising=False)
    client = _DiscoveryClient(
        markets=[
            _market("m-best", "tok-best", volume=100.0),
            _market("m-covered-but-unprobed", "tok-covered-but-unprobed", volume=90.0),
            _market("m-no-token", volume=80.0),
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1, discovery_limit=3, book_probe_limit=3)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-best"]
    assert ingestor.collected_market_ids == ["m-best"]
    assert report.discovery_sampling_mode == "coverage_aware_budgeted"
    assert report.discovery_market_limit_role == "usable_bundle_target_not_universe_cap"
    assert report.discovery_coverage_candidate_budget_exhausted is True
    assert report.discovery_coverage_discovered_ratio == 1.0
    assert report.discovery_coverage_prefilter_ratio == 2 / 3
    assert report.discovery_coverage_book_probe_ratio == 0.5
    assert report.discovery_coverage_unprobed_prefiltered_count == 1
    assert report.discovery_coverage_gap_reason_counts == {
        "candidate_budget_reached": 1,
        "usable_target_reached_before_prefilter_exhausted": 1,
    }
    assert report.discovery_universe_complete is False
    assert report.discovery_universe_stop_reason == "usable_target_reached_before_prefilter_exhausted"
    assert "candidate_budget_reached" in report.discovery_universe_blockers
    assert "usable_target_reached_before_prefilter_exhausted" in report.discovery_universe_blockers
    assert report.discovery_manifest_ready is True
    assert report.probe_manifest_ready is True
    assert [row["market_id"] for row in report.discovery_manifest_rows] == [
        "m-best",
        "m-covered-but-unprobed",
        "m-no-token",
    ]
    assert {row["market_id"]: row["prefilter_status"] for row in report.discovery_manifest_rows} == {
        "m-best": "passed",
        "m-covered-but-unprobed": "passed",
        "m-no-token": "skipped",
    }
    assert {row["market_id"]: row["probe_status"] for row in report.probe_manifest_rows} == {
        "m-best": "usable",
        "m-covered-but-unprobed": "unprobed",
    }


def test_wide_discovery_manifest_surfaces_keyless_candidates(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 10, raising=False)
    client = _DiscoveryClient(
        markets=[
            {"id": "", "slug": "", "condition_id": "condition-keyless", "clob_token_ids": ["tok-keyless"], "volume": 100.0},
            _market("m-good", "tok-good", volume=90.0),
        ],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(limit=1, discovery_limit=2, book_probe_limit=2)

    assert report.discovery_drop_reason_counts["missing_market_identifier"] == 1
    assert report.discovery_manifest_ready is False
    keyless_rows = [row for row in report.discovery_manifest_rows if row["prefilter_block_reason"] == "missing_market_identifier"]
    assert len(keyless_rows) == 1
    assert keyless_rows[0]["prefilter_status"] == "skipped"
    assert keyless_rows[0]["manifest_candidate_key"] == "condition-keyless|tok-keyless"


class _QuoteScreeningClient(_DiscoveryClient):
    def __init__(self, markets: list[dict], *, quotes: dict[str, dict[str, float]], books: dict[str, dict]) -> None:
        super().__init__(markets=markets)
        self.quotes = quotes
        self.books = books
        self.book_calls: list[str] = []

    def get_midpoints(self, token_ids: list[str]) -> dict[str, float]:
        self.calls.append(("midpoints", tuple(token_ids)))
        return {token_id: self.quotes[token_id]["midpoint"] for token_id in token_ids if token_id in self.quotes}

    def get_prices(self, token_ids: list[str], side: str = "BUY") -> dict[str, float]:
        self.calls.append(("prices", side, tuple(token_ids)))
        return {token_id: self.quotes[token_id]["price"] for token_id in token_ids if token_id in self.quotes}

    def get_spreads(self, token_ids: list[str]) -> dict[str, float]:
        self.calls.append(("spreads", tuple(token_ids)))
        return {token_id: self.quotes[token_id]["spread"] for token_id in token_ids if token_id in self.quotes}

    def get_book(self, token_id: str) -> dict:
        self.book_calls.append(token_id)
        return self.books.get(token_id, {})


class _NativeWideIngestor(PolymarketIngestor):
    def __init__(self, client) -> None:
        super().__init__(client=client)  # type: ignore[arg-type]


def test_wide_discovery_paces_book_probes_between_configured_chunks(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 10, raising=False)
    sleep_calls: list[float] = []
    monkeypatch.setattr("src.ingest.polymarket_ingestor._sleep_book_probe_pause", sleep_calls.append, raising=False)
    client = _DiscoveryClient(
        markets=[_market(f"m-{index}", f"tok-{index}", volume=float(100 - index)) for index in range(5)],
    )
    ingestor = _BundleCollectingIngestor(client=client)

    report = ingestor.ingest_with_report(
        limit=5,
        discovery_limit=5,
        book_probe_limit=5,
        book_probe_chunk_size=2,
        book_probe_chunk_sleep_seconds=0.25,
    )

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-0", "m-1", "m-2", "m-3", "m-4"]
    assert report.discovery_book_probe_attempts == 5
    assert report.discovery_book_probe_chunk_size == 2
    assert report.discovery_book_probe_pause_count == 2
    assert sleep_calls == [0.25, 0.25]


def test_wide_discovery_filters_low_quality_batch_quotes_before_book_probes(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 10, raising=False)
    client = _QuoteScreeningClient(
        markets=[
            _market("m-wide", "tok-wide", volume=1000.0),
            _market("m-price-only", "tok-price-only", volume=900.0),
            _market("m-liquid", "tok-liquid", volume=100.0),
            _market("m-ok", "tok-ok", volume=50.0),
        ],
        quotes={
            "tok-wide": {"midpoint": 0.50, "price": 0.70, "spread": 0.40},
            "tok-price-only": {"midpoint": 0.50, "price": 0.51, "spread": 0.0},
            "tok-liquid": {"midpoint": 0.51, "price": 0.52, "spread": 0.02},
            "tok-ok": {"midpoint": 0.49, "price": 0.50, "spread": 0.03},
        },
        books={
            "tok-liquid": {"bids": [{"price": "0.50", "size": "5"}], "asks": [{"price": "0.52", "size": "5"}]},
            "tok-ok": {"bids": [{"price": "0.48", "size": "5"}], "asks": [{"price": "0.51", "size": "5"}]},
            "tok-wide": {"bids": [{"price": "0.30", "size": "5"}], "asks": [{"price": "0.70", "size": "5"}]},
            "tok-price-only": {"bids": [], "asks": [{"price": "0.51", "size": "5"}]},
        },
    )
    ingestor = _NativeWideIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2, discovery_limit=4, book_probe_limit=4)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-liquid", "m-ok"]
    assert client.book_calls == ["tok-liquid", "tok-ok"]
    assert "tok-wide" not in client.book_calls
    assert "tok-price-only" not in client.book_calls
    assert report.discovery_prefilter_passed_count == 2
    assert report.discovery_book_probe_attempts == 2
    assert report.discovery_drop_reason_counts == {"low_quality_batch_quote": 2}
    assert {row["market_id"]: row["probe_status"] for row in report.probe_manifest_rows} == {
        "m-liquid": "usable",
        "m-ok": "usable",
        "m-price-only": "skipped",
        "m-wide": "skipped",
    }
    assert {row["market_id"]: row["probe_block_reason"] for row in report.probe_manifest_rows if row["probe_status"] == "skipped"} == {
        "m-price-only": "low_quality_batch_quote",
        "m-wide": "low_quality_batch_quote",
    }
    assert report.quote_book_freshness_row_count == 2
    assert report.quote_book_freshness_bundle_count == 2
    assert report.quote_book_freshness_row_issue_counts == {"missing_executable_quote_timestamp": 2}
    assert report.quote_book_freshness_ready is False
    assert all(bundle["book"].get("received_at") for bundle in report.bundles)


def test_wide_discovery_freshness_blocks_stale_and_invalid_tuple_books(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 10, raising=False)
    stale_ms = int((dt.datetime.now(tz=dt.timezone.utc) - dt.timedelta(seconds=130)).timestamp() * 1000)
    client = _QuoteScreeningClient(
        markets=[
            _market("m-stale", "tok-stale", volume=100.0),
            _market("m-invalid", "tok-invalid", volume=90.0),
        ],
        quotes={
            "tok-stale": {"midpoint": 0.51, "price": 0.52, "spread": 0.02},
            "tok-invalid": {"midpoint": 0.49, "price": 0.50, "spread": 0.02},
        },
        books={
            "tok-stale": {
                "bids": [["0.50", "5", stale_ms]],
                "asks": [["0.52", "5", stale_ms]],
            },
            "tok-invalid": {
                "bids": [["0.48", "5", "not-a-timestamp"]],
                "asks": [["0.50", "5", "not-a-timestamp"]],
            },
        },
    )
    ingestor = _NativeWideIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2, discovery_limit=2, book_probe_limit=2)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-stale", "m-invalid"]
    assert report.quote_book_freshness_row_count == 2
    assert report.quote_book_freshness_row_issue_counts == {
        "invalid_level_order_timestamp": 1,
        "invalid_quote_book_timestamp": 1,
        "stale_level_order_timestamp": 1,
        "stale_quote_book_timestamp": 1,
    }
    assert report.quote_book_freshness_bundle_issue_counts == {
        "invalid_level_order_timestamp": 1,
        "invalid_quote_book_timestamp": 1,
        "stale_level_order_timestamp": 1,
        "stale_quote_book_timestamp": 1,
    }
    assert report.quote_book_freshness_ready is False


def test_wide_discovery_uses_batch_quotes_to_shortlist_book_probes(monkeypatch) -> None:
    monkeypatch.setattr("src.ingest.polymarket_ingestor._DISCOVERY_PAGE_SIZE", 10, raising=False)
    client = _QuoteScreeningClient(
        markets=[
            _market("m-quiet", "tok-quiet", volume=500.0),
            _market("m-stale", "tok-stale", volume=400.0),
            _market("m-liquid", "tok-liquid", volume=100.0),
        ],
        quotes={
            "tok-liquid": {"midpoint": 0.51, "price": 0.52, "spread": 0.02},
            "tok-stale": {"midpoint": 0.49, "price": 0.50, "spread": 0.03},
        },
        books={
            "tok-liquid": {"bids": [{"price": "0.50", "size": "5"}], "asks": [{"price": "0.52", "size": "5"}]},
            "tok-quiet": {"bids": [{"price": "0.45", "size": "5"}], "asks": [{"price": "0.55", "size": "5"}]},
        },
    )
    ingestor = _NativeWideIngestor(client=client)

    report = ingestor.ingest_with_report(limit=2, discovery_limit=3, book_probe_limit=2)

    assert [bundle["market"]["id"] for bundle in report.bundles] == ["m-liquid"]
    assert client.book_calls == ["tok-liquid", "tok-stale"]
    assert "tok-quiet" not in client.book_calls
    assert report.discovery_prefilter_passed_count == 2
    assert report.discovery_book_probe_attempts == 2
    assert report.discovery_usable_bundle_shortfall == 1
    assert report.discovery_drop_reason_counts == {"no_batch_quote": 1, "one_sided_or_empty_book": 1}
    assert report.endpoint_call_counts == {
        "get_book": 2,
        "get_midpoints": 1,
        "get_prices": 1,
        "get_spreads": 1,
    }
    assert report.endpoint_error_counts == {}
    assert report.schema_miss_counts == {}
    assert all("batch_quote" not in bundle for bundle in report.bundles)
