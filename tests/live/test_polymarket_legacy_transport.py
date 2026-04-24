from __future__ import annotations

from src.live.polymarket_legacy_transport import (
    LegacyPolymarketTransportConfig,
    LegacyPolymarketTransportError,
    reconcile_order_via_legacy_rest,
    submit_order_via_legacy_rest,
)


SIGNER_ADDRESS = "0x1111111111111111111111111111111111111111"


def _config(**overrides: object) -> LegacyPolymarketTransportConfig:
    params = {
        "api_key": "api-k",
        "private_key": "api-secret",
        "passphrase": "pass-k",
        "address": SIGNER_ADDRESS,
    }
    params.update(overrides)
    return LegacyPolymarketTransportConfig(**params)


def _retry(call):
    return call()


def test_submit_order_via_legacy_rest_posts_signed_order_and_idempotency_header() -> None:
    calls: list[tuple[str, str, dict[str, str], str | None]] = []

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        payload = body.decode("utf-8") if body else None
        calls.append((method, url, headers, payload))
        return {"order_id": "ord-transport"}

    response = submit_order_via_legacy_rest(
        _config(),
        _requester,
        retry=_retry,
        order={"price": 0.5, "size": 4.0},
        order_type="GTC",
        client_order_id="cid-1",
    )

    assert response["order_id"] == "ord-transport"
    assert calls == [
        (
            "POST",
            "https://clob.polymarket.com/order",
            calls[0][2],
            calls[0][3],
        )
    ]
    headers = calls[0][2]
    assert headers["POLY_API_KEY"] == "api-k"
    assert headers["POLY_PASSPHRASE"] == "pass-k"
    assert headers["POLY_SIGNATURE"]
    assert headers["X-Idempotency-Key"] == "cid-1"
    assert '"order"' in str(calls[0][3])
    assert '"owner":"api-k"' in str(calls[0][3])


def test_reconcile_order_via_legacy_rest_gets_signed_order_status() -> None:
    calls: list[tuple[str, str, dict[str, str], bytes | None]] = []

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url, headers, body))
        return {"status": "open"}

    response = reconcile_order_via_legacy_rest(
        _config(),
        _requester,
        retry=_retry,
        order_id="ord-123",
    )

    assert response == {"status": "open"}
    assert calls == [
        (
            "GET",
            "https://clob.polymarket.com/orders/ord-123",
            calls[0][2],
            None,
        )
    ]
    headers = calls[0][2]
    assert headers["POLY_API_KEY"] == "api-k"
    assert headers["POLY_PASSPHRASE"] == "pass-k"
    assert headers["POLY_SIGNATURE"]
    assert "X-Idempotency-Key" not in headers


def test_reconcile_order_via_legacy_rest_rejects_blank_order_id() -> None:
    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        raise AssertionError("requester should not be called")

    try:
        reconcile_order_via_legacy_rest(
            _config(),
            _requester,
            retry=_retry,
            order_id=" ",
        )
    except LegacyPolymarketTransportError as exc:
        assert exc.kind == "payload_invalid"
    else:
        raise AssertionError("expected LegacyPolymarketTransportError")
