from __future__ import annotations

from urllib.error import URLError

from src.clients.hyperliquid_client import HyperliquidClient


def test_outcome_meta_posts_info_request_and_preserves_payload() -> None:
    calls: list[tuple[str, dict[str, object], float]] = []

    def requester(url: str, payload: dict[str, object], timeout: float) -> object:
        calls.append((url, payload, timeout))
        return {"outcomes": [{"outcome": 123, "name": "Recurring"}]}

    client = HyperliquidClient(base_url="https://example.test", requester=requester, timeout_seconds=2.5)

    result = client.outcome_meta()

    assert calls == [("https://example.test/info", {"type": "outcomeMeta"}, 2.5)]
    assert result.payload == {"outcomes": [{"outcome": 123, "name": "Recurring"}]}
    assert result.degraded is False
    assert result.endpoint_error_counts == {}
    assert result.schema_miss_counts == {}
    assert result.degradation_reasons == ()


def test_l2_book_posts_coin_request() -> None:
    calls: list[tuple[str, dict[str, object], float]] = []

    def requester(url: str, payload: dict[str, object], timeout: float) -> object:
        calls.append((url, payload, timeout))
        return {"coin": "+1230", "levels": [[{"px": "0.49", "sz": "10"}], [{"px": "0.51", "sz": "11"}]]}

    client = HyperliquidClient(base_url="https://example.test/", requester=requester)

    result = client.l2_book("+1230")

    assert calls == [("https://example.test/info", {"type": "l2Book", "coin": "+1230"}, 5.0)]
    assert result.payload["coin"] == "+1230"
    assert result.degraded is False


def test_endpoint_failure_returns_typed_degradation_without_payload_fabrication() -> None:
    def requester(url: str, payload: dict[str, object], timeout: float) -> object:
        raise URLError("temporary unavailable")

    client = HyperliquidClient(base_url="https://example.test", requester=requester, max_attempts=1)

    result = client.outcome_meta()

    assert result.payload is None
    assert result.degraded is True
    assert result.endpoint_error_counts == {"outcomeMeta": 1}
    assert result.schema_miss_counts == {}
    assert result.degradation_reasons == ("endpoint_error:outcomeMeta",)


def test_schema_miss_returns_typed_degradation_without_empty_normalization() -> None:
    def requester(url: str, payload: dict[str, object], timeout: float) -> object:
        return {"unexpected": []}

    client = HyperliquidClient(base_url="https://example.test", requester=requester)

    result = client.outcome_meta()

    assert result.payload is None
    assert result.degraded is True
    assert result.endpoint_error_counts == {}
    assert result.schema_miss_counts == {"outcomeMeta.outcomes": 1}
    assert result.degradation_reasons == ("schema_miss:outcomeMeta.outcomes",)


def test_all_mids_is_reference_only_not_executable_evidence() -> None:
    def requester(url: str, payload: dict[str, object], timeout: float) -> object:
        return {"+1230": "0.50"}

    client = HyperliquidClient(base_url="https://example.test", requester=requester)

    result = client.all_mids()

    assert result.payload == {"+1230": "0.50"}
    assert result.degraded is False
    assert result.executable_evidence is False
    assert result.reference_only_reason == "allMids_may_fallback_to_last_trade"


def test_invalid_l2_book_schema_reports_levels_schema_miss() -> None:
    def requester(url: str, payload: dict[str, object], timeout: float) -> object:
        return {"coin": "+1230", "levels": []}

    client = HyperliquidClient(base_url="https://example.test", requester=requester)

    result = client.l2_book("+1230")

    assert result.payload is None
    assert result.degraded is True
    assert result.schema_miss_counts == {"l2Book.levels": 1}
    assert result.degradation_reasons == ("schema_miss:l2Book.levels",)
