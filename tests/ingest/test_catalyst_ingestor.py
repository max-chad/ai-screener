from src.clients.news_client import NewsClient
from src.ingest.catalyst_ingestor import CatalystIngestor, HttpEndpointConnector, RSSConnector


def test_rss_connector_parses_and_normalizes() -> None:
    xml = """<rss><channel><item><title>A</title><link>https://x</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item></channel></rss>"""
    client = NewsClient(requester=lambda *_: xml)
    events = RSSConnector(source="rss", url="u", client=client).fetch()
    assert len(events) == 1
    assert events[0].timestamp_utc.endswith("+00:00")


def test_http_connector_parses_json_items() -> None:
    payload = '{"items":[{"title":"N","url":"https://x","timestamp":"2024-01-01T00:00:00Z"}]}'
    client = NewsClient(requester=lambda *_: payload)
    events = HttpEndpointConnector(source="api", url="u", client=client).fetch()
    assert len(events) == 1
    assert events[0].source == "api"


def test_ingestor_connector_isolation() -> None:
    class Bad:
        def fetch(self):
            raise RuntimeError("boom")
    class Good:
        def fetch(self):
            return []
    out = CatalystIngestor(connectors=[Bad(), Good()]).ingest()
    assert out == []
