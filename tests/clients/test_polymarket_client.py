from urllib.parse import parse_qs, urlparse

import pytest

from src.clients.polymarket_client import PolymarketClient


def test_http_get_sets_user_agent_header(monkeypatch) -> None:
    captured = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return b"{}"

    def _fake_urlopen(req, timeout=0):
        captured["user_agent"] = req.headers.get("User-agent")
        captured["accept"] = req.headers.get("Accept")
        captured["timeout"] = timeout
        return _Resp()

    monkeypatch.setattr("src.clients.polymarket_client.urlopen", _fake_urlopen)

    client = PolymarketClient()
    payload = client._http_get("https://example.com", timeout=3.0)

    assert payload == {}
    assert captured["user_agent"]
    assert "hermes-ai-screener" in captured["user_agent"].lower()
    assert captured["accept"] == "application/json"


def test_parse_market_handles_double_encoded_fields() -> None:
    client = PolymarketClient(requester=lambda *_: {})
    parsed = client.parse_market(
        {
            "id": "m1",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.52", "0.48"]',
            "clobTokenIds": '["t_yes", "t_no"]',
        }
    )
    assert parsed["outcomes"] == ["Yes", "No"]
    assert parsed["outcome_prices"] == ["0.52", "0.48"]
    assert parsed["clob_token_ids"] == ["t_yes", "t_no"]


def test_parse_market_preserves_semantic_fields_for_point_in_time_snapshots() -> None:
    client = PolymarketClient(requester=lambda *_: {})
    parsed = client.parse_market(
        {
            "id": "m-sem",
            "slug": "cpi-apr-2026",
            "question": "Will CPI exceed 3% in April 2026?",
            "description": "Resolves according to the official BLS CPI release.",
            "resolutionSource": "Official BLS CPI release",
            "endDate": "2026-05-13T12:30:00Z",
            "eventId": "evt-cpi",
            "eventSlug": "us-cpi",
            "eventTitle": "US CPI",
            "updatedAt": "2026-04-22T08:11:00Z",
            "negRisk": True,
            "negRiskAugmented": False,
        }
    )

    assert parsed["rules_text"] == "Resolves according to the official BLS CPI release."
    assert parsed["resolution_source"] == "Official BLS CPI release"
    assert parsed["end_date"] == "2026-05-13T12:30:00Z"
    assert parsed["event_id"] == "evt-cpi"
    assert parsed["event_slug"] == "us-cpi"
    assert parsed["event_title"] == "US CPI"
    assert parsed["updated_at"] == "2026-04-22T08:11:00Z"
    assert parsed["neg_risk"] is True
    assert parsed["neg_risk_augmented"] is False


def test_parse_market_extracts_semantic_metadata_and_event_fallbacks() -> None:
    client = PolymarketClient(requester=lambda *_: {})
    parsed = client.parse_market(
        {
            "id": "m-sem",
            "slug": "market-sem",
            "question": "Will X happen?",
            "description": "Official market rules text",
            "resolutionSource": "",
            "endDate": "2026-05-01T00:00:00Z",
            "negRisk": True,
            "negRiskAugmented": False,
            "events": [
                {
                    "id": "e1",
                    "slug": "event-sem",
                    "title": "Event title",
                    "description": "Fallback event description",
                    "resolutionSource": "Official source feed",
                    "endDate": "2026-05-02T00:00:00Z",
                    "negRisk": True,
                    "negRiskAugmented": True,
                }
            ],
        }
    )

    assert parsed["slug"] == "market-sem"
    assert parsed["title"] == "Event title"
    assert parsed["question"] == "Will X happen?"
    assert parsed["rules_text"] == "Official market rules text"
    assert parsed["resolution_source"] == "Official source feed"
    assert parsed["end_date"] == "2026-05-01T00:00:00Z"
    assert parsed["event_id"] == "e1"
    assert parsed["event_slug"] == "event-sem"
    assert parsed["event_title"] == "Event title"
    assert parsed["neg_risk"] is True
    assert parsed["neg_risk_augmented"] is False


def test_parse_market_preserves_market_title_before_event_title_fallback() -> None:
    client = PolymarketClient(requester=lambda *_: {})
    parsed = client.parse_market(
        {
            "id": "m-title",
            "title": "Bitcoin above or below $80,000 on May 15?",
            "question": "Will this market resolve Yes?",
            "events": [{"title": "Crypto intraday markets"}],
        }
    )

    assert parsed["title"] == "Bitcoin above or below $80,000 on May 15?"
    assert parsed["event_title"] == "Crypto intraday markets"


def test_parse_market_preserves_market_boolean_metadata_over_event_fallbacks() -> None:
    client = PolymarketClient(requester=lambda *_: {})
    parsed = client.parse_market(
        {
            "id": "m-bool",
            "negRisk": False,
            "neg_risk_augmented": "false",
            "events": [{"negRisk": True, "negRiskAugmented": True}],
        }
    )

    assert parsed["neg_risk"] is False
    assert parsed["neg_risk_augmented"] is False


def test_parse_market_preserves_tradability_metadata_and_raw_token_mapping() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "m-trade",
            "active": "true",
            "closed": False,
            "archived": "false",
            "enableOrderBook": "true",
            "acceptingOrders": "false",
            "feesEnabled": "true",
            "liquidity": "123.45",
            "volume24hr": "67.89",
            "openInterest": "42",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.55", "0.45"]',
            "clobTokenIds": '["tok-yes", "tok-no"]',
        }
    )

    assert parsed["active"] is True
    assert parsed["closed"] is False
    assert parsed["archived"] is False
    assert parsed["enable_order_book"] is True
    assert parsed["accepting_orders"] is False
    assert parsed["fees_enabled"] is True
    assert parsed["liquidity"] == pytest.approx(123.45)
    assert parsed["volume_24hr"] == pytest.approx(67.89)
    assert parsed["open_interest"] == pytest.approx(42.0)
    assert parsed["token_outcome_map"] == {
        "tok-yes": {"outcome": "Yes", "outcome_index": 0, "outcome_price": 0.55},
        "tok-no": {"outcome": "No", "outcome_index": 1, "outcome_price": 0.45},
    }



def test_parse_market_reports_schema_miss_counts_for_critical_defaulted_fields() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "schema-miss",
            "outcomes": '["Yes"]',
            "outcomePrices": '["not-a-price"]',
            "clobTokenIds": "[]",
            "acceptingOrders": "definitely",
            "liquidity": "not-liquid",
            "volume": "NaN",
            "volume24hr": True,
            "updatedAt": "",
        }
    )

    assert parsed["clob_token_ids"] == []
    assert parsed["token_outcome_map"] == {}
    assert parsed["accepting_orders"] is True
    assert parsed["liquidity"] == 0.0
    assert parsed["volume"] == 0.0
    assert parsed["schema_miss_counts"] == {
        "accepting_orders": 1,
        "clob_token_ids": 1,
        "liquidity": 1,
        "outcome_prices": 1,
        "updated_at": 1,
        "volume": 1,
        "volume_24hr": 1,
    }


def test_parse_market_reports_schema_miss_counts_for_mismatched_outcome_names() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "outcome-mismatch",
            "outcomes": '["Yes"]',
            "outcomePrices": '["0.55", "0.45"]',
            "clobTokenIds": '["tok-yes", "tok-no"]',
            "acceptingOrders": True,
            "liquidity": "1",
            "volume": "10",
            "volume24hr": "2",
            "updatedAt": "2026-05-14T00:00:00Z",
        }
    )

    assert parsed["schema_miss_counts"] == {"outcomes": 1}


def test_parse_market_reports_schema_miss_counts_for_missing_numeric_fields() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "missing-numerics",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.55", "0.45"]',
            "clobTokenIds": '["tok-yes", "tok-no"]',
            "acceptingOrders": True,
            "updatedAt": "2026-05-14T00:00:00Z",
        }
    )

    assert parsed["schema_miss_counts"] == {"liquidity": 1, "volume": 1, "volume_24hr": 1}





def test_parse_market_reports_schema_miss_counts_for_duplicate_clob_token_ids() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "duplicate-token",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.55", "0.45"]',
            "clobTokenIds": '["tok-dup", "tok-dup"]',
            "acceptingOrders": True,
            "liquidity": "1",
            "volume": "10",
            "volume24hr": "2",
            "updatedAt": "2026-05-14T00:00:00Z",
        }
    )

    assert parsed["schema_miss_counts"] == {"duplicate_clob_token_ids": 1}


def test_parse_market_keeps_schema_miss_counts_empty_for_complete_critical_fields() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "complete",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.55", "0.45"]',
            "clobTokenIds": '["tok-yes", "tok-no"]',
            "acceptingOrders": False,
            "liquidity": "10.5",
            "volume": "100",
            "volume24hr": "11",
            "updatedAt": "2026-05-14T00:00:00Z",
        }
    )

    assert parsed["schema_miss_counts"] == {}


def test_client_rejects_bool_quote_payloads_without_promoting_them_to_one_zero() -> None:
    responses = {
        "midpoint": {"mid_price": True},
        "price": {"price": False},
        "spread": {"spread": True},
    }

    def requester(url: str, _timeout: float):
        for key, payload in responses.items():
            if key in url:
                return payload
        return {}

    client = PolymarketClient(requester=requester)

    assert client.get_midpoint("tok-mid") == 0.0
    assert client.get_price("tok-price") == 0.0
    assert client.get_spread("tok-spread") == 0.0


def test_batch_quote_maps_drop_bool_and_nonfinite_values(monkeypatch) -> None:
    client = PolymarketClient(requester=lambda *_: {})

    def fake_http_post_json(self, *_args, **_kwargs):
        return {
            "tok-good": {"mid_price": "0.52"},
            "tok-bool": {"mid_price": True},
            "tok-inf": {"mid_price": "inf"},
            "tok-nan": {"mid_price": "nan"},
        }

    monkeypatch.setattr("src.clients.polymarket_client.PolymarketClient._http_post_json", fake_http_post_json)

    assert client.get_midpoints(["tok-good", "tok-bool", "tok-inf", "tok-nan"]) == {"tok-good": 0.52}


def test_parse_market_numeric_metadata_fails_closed_on_invalid_bool_and_nonfinite_values() -> None:
    client = PolymarketClient(requester=lambda *_: {})

    parsed = client.parse_market(
        {
            "id": "bad-numerics",
            "liquidity": "inf",
            "volume24hr": True,
            "openInterest": "nan",
            "volume": "not-a-number",
            "outcomes": '["Yes", "No"]',
            "outcomePrices": '["0.55", "inf"]',
            "clobTokenIds": '["tok-yes", "tok-no"]',
        }
    )

    assert parsed["liquidity"] == 0.0
    assert parsed["volume_24hr"] == 0.0
    assert parsed["open_interest"] == 0.0
    assert parsed["volume"] == 0.0
    assert parsed["token_outcome_map"] == {
        "tok-yes": {"outcome": "Yes", "outcome_index": 0, "outcome_price": 0.55},
        "tok-no": {"outcome": "No", "outcome_index": 1, "outcome_price": None},
    }


def test_client_endpoints_and_retry() -> None:
    calls = {"n": 0}

    def requester(url: str, _timeout: float):
        calls["n"] += 1
        if "midpoint" in url and calls["n"] < 2:
            raise TimeoutError("temp")
        if "/clob-markets/c1" in url:
            return {
                "condition_id": "c1",
                "minimum_tick_size": "0.001",
                "minimum_order_size": "5",
                "seconds_delay": 2,
                "maker_base_fee": 0,
                "taker_base_fee": 300,
                "rewards": {"min_size": "15", "max_spread": "2.5"},
                "tags": ["crypto"],
                "clearBookOnStart": True,
            }
        if "/markets/c1" in url:
            return {
                "condition_id": "c1",
                "minimum_tick_size": "0.001",
                "minimum_order_size": "5",
                "seconds_delay": 2,
                "maker_base_fee": 0,
                "taker_base_fee": 300,
                "rewards": {"min_size": "15", "max_spread": "2.5"},
                "tags": ["crypto"],
                "clearBookOnStart": True,
            }
        if "/markets" in url:
            return [{"id": "m1"}]
        if "/events" in url:
            return [{"markets": [{"id": "m2"}]}]
        if "/book" in url:
            return {"bids": []}
        if "/midpoint" in url:
            return {"mid": "0.5"}
        if "/price" in url:
            return {"price": "0.6"}
        if "/spread" in url:
            return {"spread": "0.02"}
        if "/trades" in url:
            return {"trades": []}
        return {}

    client = PolymarketClient(requester=requester, max_attempts=2)
    assert client.get_markets()
    assert client.get_events()
    assert client.get_book("t") == {"bids": []}
    market_info = client.get_clob_market_info("c1")
    assert market_info["minimum_tick_size"] == pytest.approx(0.001)
    assert market_info["minimum_order_size"] == pytest.approx(5.0)
    assert market_info["seconds_delay"] == pytest.approx(2.0)
    assert market_info["taker_base_fee"] == pytest.approx(300.0)
    assert market_info["rewards_min_size"] == pytest.approx(15.0)
    assert market_info["rewards_max_spread"] == pytest.approx(2.5)
    assert market_info["clear_book_on_start"] is True
    assert market_info["market_tags"] == ("crypto",)
    assert client.get_midpoint("t") == 0.5
    assert client.get_price("t") == 0.6
    assert client.get_spread("t") == 0.02
    assert client.get_trades("c1") == []


def test_get_clob_market_info_prefers_documented_clob_markets_endpoint_and_v2_fields() -> None:
    requested_urls: list[str] = []

    def requester(url: str, _timeout: float):
        requested_urls.append(url)
        return {
            "condition_id": "cond-docs",
            "minimum_tick_size": "0.01",
            "minimum_order_size": "5",
            "maker_base_fee": "0",
            "taker_base_fee": "0.02",
        }

    client = PolymarketClient(requester=requester)

    info = client.get_clob_market_info("cond-docs")

    assert info["minimum_tick_size"] == pytest.approx(0.01)
    assert info["minimum_order_size"] == pytest.approx(5.0)
    assert info["taker_base_fee"] == pytest.approx(0.02)
    assert requested_urls == ["https://clob.polymarket.com/clob-markets/cond-docs"]


def test_get_midpoint_prefers_documented_mid_price_and_keeps_legacy_mid_fallback() -> None:
    requested_urls: list[str] = []

    def requester(url: str, _timeout: float):
        requested_urls.append(url)
        if "legacy-token" in url:
            return {"mid": "0.43"}
        return {"mid_price": "0.57", "mid": "0.11"}

    client = PolymarketClient(requester=requester)

    assert client.get_midpoint("docs-token") == pytest.approx(0.57)
    assert client.get_midpoint("legacy-token") == pytest.approx(0.43)
    assert all("/midpoint" in url for url in requested_urls)


def test_get_price_normalizes_side_to_documented_clob_enum_and_rejects_unknown_side() -> None:
    from urllib.parse import parse_qs, urlparse

    requested_sides: list[str] = []

    def requester(url: str, _timeout: float):
        requested_sides.append(parse_qs(urlparse(url).query)["side"][0])
        return {"price": "0.62"}

    client = PolymarketClient(requester=requester)

    assert client.get_price("tok-yes", side="buy") == pytest.approx(0.62)
    assert client.get_price("tok-yes", side="SELL") == pytest.approx(0.62)
    with pytest.raises(ValueError, match="Invalid CLOB side"):
        client.get_price("tok-yes", side="hold")

    assert requested_sides == ["BUY", "SELL"]


def test_get_price_history_uses_token_asset_id_as_market_query_parameter() -> None:
    requested_urls: list[str] = []

    def requester(url: str, _timeout: float):
        requested_urls.append(url)
        return {"history": [{"t": 1, "p": 0.42}]}

    client = PolymarketClient(requester=requester)

    assert client.get_price_history("tok-yes", interval="max", fidelity=60) == [
        {"t": 1, "p": 0.42}
    ]

    assert "/prices-history" in requested_urls[0]
    assert "market=tok-yes" in requested_urls[0]
    assert "interval=max" in requested_urls[0]
    assert "fidelity=60" in requested_urls[0]


def test_get_markets_and_events_include_optional_offset() -> None:
    requested_urls: list[str] = []

    def requester(url: str, _timeout: float):
        requested_urls.append(url)
        if "/markets" in url:
            return [{"id": "m-offset"}]
        if "/events" in url:
            return [{"id": "e-offset", "markets": []}]
        return {}

    client = PolymarketClient(requester=requester)

    assert client.get_markets(limit=25, offset=50)[0]["id"] == "m-offset"
    assert client.get_events(limit=30, offset=60)[0]["id"] == "e-offset"

    assert "limit=25" in requested_urls[0]
    assert "offset=50" in requested_urls[0]
    assert "limit=30" in requested_urls[1]
    assert "offset=60" in requested_urls[1]


def test_get_markets_and_events_keyset_use_cursor_endpoints() -> None:
    requested_urls: list[str] = []

    def requester(url: str, _timeout: float):
        requested_urls.append(url)
        if "/markets/keyset" in url:
            return {"markets": [{"id": "m-keyset", "clobTokenIds": '["tok-yes", "tok-no"]'}], "next_cursor": "next-m"}
        if "/events/keyset" in url:
            return {"events": [{"id": "e-keyset", "markets": []}], "next_cursor": "next-e"}
        return {}

    client = PolymarketClient(requester=requester)

    markets, market_cursor = client.get_markets_keyset(limit=25, cursor="cursor-m")
    events, event_cursor = client.get_events_keyset(limit=30, cursor="cursor-e")

    assert [market["id"] for market in markets] == ["m-keyset"]
    assert markets[0]["clob_token_ids"] == ["tok-yes", "tok-no"]
    assert market_cursor == "next-m"
    assert [event["id"] for event in events] == ["e-keyset"]
    assert event_cursor == "next-e"
    market_params = parse_qs(urlparse(requested_urls[0]).query)
    event_params = parse_qs(urlparse(requested_urls[1]).query)
    assert "/markets/keyset" in requested_urls[0]
    assert market_params["limit"] == ["25"]
    assert market_params["after_cursor"] == ["cursor-m"]
    assert market_params["order"] == ["updatedAt"]
    assert market_params["ascending"] == ["false"]
    assert "cursor" not in market_params
    assert "offset" not in market_params
    assert "/events/keyset" in requested_urls[1]
    assert event_params["limit"] == ["30"]
    assert event_params["after_cursor"] == ["cursor-e"]
    assert event_params["order"] == ["updatedAt"]
    assert event_params["ascending"] == ["false"]
    assert "cursor" not in event_params
    assert "offset" not in event_params


def test_gamma_pagination_fetches_bounded_offsets_and_stops_on_short_page() -> None:
    market_offsets: list[tuple[int, int]] = []
    event_offsets: list[tuple[int, int]] = []

    def requester(url: str, _timeout: float):
        from urllib.parse import parse_qs, urlparse

        query = parse_qs(urlparse(url).query)
        limit = int(query["limit"][0])
        offset = int(query.get("offset", [0])[0])
        if "/markets" in url:
            market_offsets.append((limit, offset))
            if offset == 0:
                return [{"id": "m0"}, {"id": "m1"}]
            if offset == 2:
                return [{"id": "m2"}, {"id": "m3"}]
            return [{"id": "m4"}]
        if "/events" in url:
            event_offsets.append((limit, offset))
            if offset == 0:
                return [{"id": "e0", "markets": []}, {"id": "e1", "markets": []}]
            return []
        return {}

    client = PolymarketClient(requester=requester)

    markets = client.get_markets_paginated(limit=5, page_size=2)
    events = client.get_events_paginated(limit=5, page_size=2)

    assert [market["id"] for market in markets] == ["m0", "m1", "m2", "m3", "m4"]
    assert [event["id"] for event in events] == ["e0", "e1"]
    assert market_offsets == [(2, 0), (2, 2), (1, 4)]
    assert event_offsets == [(2, 0), (2, 2)]


def test_non_transient_http_error_no_retry() -> None:
    class E(Exception):
        pass

    n = {"n": 0}

    def requester(_u, _t):
        n["n"] += 1
        raise ValueError("bad")

    client = PolymarketClient(requester=requester, max_attempts=3)
    with pytest.raises(ValueError):
        client.get_markets()
    assert n["n"] == 1
