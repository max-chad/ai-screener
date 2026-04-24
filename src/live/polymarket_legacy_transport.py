from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Callable

LegacyTransportRequester = Callable[[str, str, dict[str, str], bytes | None, float], dict[str, Any]]
TimestampProvider = Callable[[], int]
RetryInvoker = Callable[[Callable[[], Any]], Any]


class LegacyPolymarketTransportError(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


@dataclass(slots=True, frozen=True)
class LegacyPolymarketTransportConfig:
    clob_base: str = "https://clob.polymarket.com"
    timeout_seconds: float = 5.0
    api_key: str = ""
    private_key: str = ""
    passphrase: str = ""
    address: str = ""
    timestamp_provider: TimestampProvider | None = None


def submit_order_via_legacy_rest(
    config: LegacyPolymarketTransportConfig,
    requester: LegacyTransportRequester,
    *,
    retry: RetryInvoker,
    order: Any,
    order_type: Any,
    client_order_id: str,
    post_only: bool = False,
) -> dict[str, Any]:
    body = serialize_signed_order(order, owner=config.api_key, order_type=order_type, post_only=post_only)
    order_path = "/order"
    headers = _auth_headers(
        config,
        method="POST",
        path=order_path,
        body=body,
        idempotency_key=client_order_id,
    )
    response = retry(
        lambda: requester(
            "POST",
            f"{config.clob_base}{order_path}",
            headers,
            body,
            config.timeout_seconds,
        )
    )
    if isinstance(response, dict):
        normalized = dict(response)
    else:
        normalized = {"raw": response}
    normalized.setdefault("order_id", _extract_order_id(normalized))
    return normalized


def reconcile_order_via_legacy_rest(
    config: LegacyPolymarketTransportConfig,
    requester: LegacyTransportRequester,
    *,
    retry: RetryInvoker,
    order_id: str,
) -> dict[str, Any]:
    normalized_order_id = str(order_id or "").strip()
    if not normalized_order_id:
        raise LegacyPolymarketTransportError("payload_invalid")
    path = f"/orders/{normalized_order_id}"
    headers = _auth_headers(
        config,
        method="GET",
        path=path,
        body=None,
        idempotency_key=None,
    )
    response = retry(
        lambda: requester(
            "GET",
            f"{config.clob_base}{path}",
            headers,
            None,
            config.timeout_seconds,
        )
    )
    if isinstance(response, dict):
        return response
    return {"raw": response}


def serialize_signed_order(order: Any, *, owner: str, order_type: Any, post_only: bool = False) -> bytes:
    if hasattr(order, "dict") and callable(order.dict):
        order_payload = order.dict()
    elif isinstance(order, dict):
        order_payload = order
    else:
        raise LegacyPolymarketTransportError("invalid_response")
    body = {
        "order": order_payload,
        "owner": owner,
        "orderType": order_type,
        "postOnly": post_only,
    }
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _extract_order_id(raw: Any) -> str:
    if not isinstance(raw, dict):
        return ""
    for key in ("orderID", "order_id", "orderId", "id"):
        value = str(raw.get(key, "")).strip()
        if value:
            return value
    data = raw.get("data")
    if isinstance(data, dict):
        return _extract_order_id(data)
    return ""


def _auth_headers(
    config: LegacyPolymarketTransportConfig,
    *,
    method: str,
    path: str,
    body: bytes | None,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    timestamp_fn = config.timestamp_provider or (lambda: int(time.time()))
    timestamp = int(timestamp_fn())
    signature = _build_l2_signature(
        config.private_key,
        timestamp=timestamp,
        method=method,
        path=path,
        body=body,
    )

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "hermes-ai-screener/1.0",
        "POLY_ADDRESS": config.address,
        "POLY_SIGNATURE": signature,
        "POLY_TIMESTAMP": str(timestamp),
        "POLY_API_KEY": config.api_key,
        "POLY_PASSPHRASE": config.passphrase,
    }
    if idempotency_key:
        headers["X-Idempotency-Key"] = idempotency_key
    return headers


def _build_l2_signature(secret: str, *, timestamp: int, method: str, path: str, body: bytes | None) -> str:
    decoded_secret: bytes
    try:
        decoded_secret = base64.urlsafe_b64decode(secret)
        if not decoded_secret:
            decoded_secret = secret.encode("utf-8")
    except Exception:
        decoded_secret = secret.encode("utf-8")

    payload = f"{timestamp}{method.upper()}{path}"
    if body:
        payload += body.decode("utf-8")

    digest = hmac.new(decoded_secret, payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("utf-8")


__all__ = [
    "LegacyPolymarketTransportConfig",
    "LegacyPolymarketTransportError",
    "reconcile_order_via_legacy_rest",
    "serialize_signed_order",
    "submit_order_via_legacy_rest",
]
