from src.clients.polymarket_client import PolymarketClient
from src.ingest.polymarket_ingestor import IngestReport, MarketDiscoveryReport, PolymarketIngestor


def test_collect_market_bundle_skips_tokens_with_transport_errors() -> None:
    def requester(url: str, _timeout: float):
        if "/book" in url and "bad-token" in url:
            raise TimeoutError("bad token")
        if "/book" in url:
            return {"bids": []}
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
        if "/markets/c1" in url:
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
            return {"bids": [], "tick_size": "0.01", "min_order_size": "10"}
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
    assert len([url for url in calls if "/markets/c1" in url]) == 1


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
            return {"bids": []}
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
    assert report.source_by_market_id == {"m-primary": "primary", "m-event": "event"}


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
