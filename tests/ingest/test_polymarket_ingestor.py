from src.clients.polymarket_client import PolymarketClient
from src.ingest.polymarket_ingestor import PolymarketIngestor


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
