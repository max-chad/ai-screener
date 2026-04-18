from src.clients.polymarket_client import PolymarketClient
from src.ingest.polymarket_ingestor import PolymarketIngestor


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
