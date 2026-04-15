from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.request import Request, urlopen

HttpRequester = Callable[[str, str, dict[str, str], bytes | None, float], dict[str, Any]]
TimestampProvider = Callable[[], int]


def _default_requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> dict[str, Any]:
    req = Request(url, data=body, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as response:  # nosec - external endpoint is explicit Polymarket CLOB API.
        payload = response.read().decode("utf-8")
    if not payload.strip():
        return {}
    parsed = json.loads(payload)
    if isinstance(parsed, dict):
        return parsed
    return {"raw": parsed}


@dataclass(slots=True, frozen=True)
class PolymarketSubmitterConfig:
    clob_base: str = "https://clob.polymarket.com"
    timeout_seconds: float = 5.0
    api_key: str = ""
    private_key: str = ""
    requester: HttpRequester | None = None
    max_attempts: int = 3
    backoff_seconds: float = 0.1
    timestamp_provider: TimestampProvider | None = None


Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]


def _signature_payload(timestamp: int, method: str, path: str, body: bytes | None) -> bytes:
    body_text = (body or b"").decode("utf-8")
    return f"{timestamp}:{method}:{path}:{body_text}".encode("utf-8")


def _auth_headers(
    config: PolymarketSubmitterConfig,
    *,
    method: str,
    path: str,
    body: bytes | None,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    timestamp_fn = config.timestamp_provider or (lambda: int(time.time()))
    timestamp = int(timestamp_fn())
    signature = hmac.new(
        config.private_key.encode("utf-8"),
        _signature_payload(timestamp, method, path, body),
        hashlib.sha256,
    ).hexdigest()

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "POLYMARKET-API-KEY": config.api_key,
        "POLYMARKET-TIMESTAMP": str(timestamp),
        "POLYMARKET-SIGNATURE": signature,
    }
    if idempotency_key:
        headers["X-Idempotency-Key"] = idempotency_key
    return headers


def _request_with_retry(
    requester: HttpRequester,
    *,
    config: PolymarketSubmitterConfig,
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
) -> dict[str, Any]:
    attempts = max(1, int(config.max_attempts))
    backoff = max(0.0, float(config.backoff_seconds))
    last_error: Exception | None = None

    for attempt in range(attempts):
        try:
            return requester(method, url, headers, body, config.timeout_seconds)
        except Exception as exc:
            last_error = exc
            if attempt >= attempts - 1:
                raise
            if backoff > 0:
                time.sleep(backoff * (2**attempt))

    if last_error is not None:
        raise last_error
    raise RuntimeError("request failed without exception")


def build_polymarket_submitter(config: PolymarketSubmitterConfig) -> Submitter:
    requester = config.requester or _default_requester

    def _submit(payload: dict[str, Any]) -> dict[str, Any]:
        client_order_id = str(payload.get("client_order_id", "")).strip()
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        path = "/orders"
        headers = _auth_headers(
            config,
            method="POST",
            path=path,
            body=body,
            idempotency_key=client_order_id,
        )
        return _request_with_retry(
            requester,
            config=config,
            method="POST",
            url=f"{config.clob_base}{path}",
            headers=headers,
            body=body,
        )

    return _submit


def build_polymarket_reconciler(config: PolymarketSubmitterConfig) -> Reconciler:
    requester = config.requester or _default_requester

    def _reconcile(order_id: str) -> dict[str, Any]:
        path = f"/orders/{order_id}"
        headers = _auth_headers(
            config,
            method="GET",
            path=path,
            body=None,
            idempotency_key=None,
        )
        return _request_with_retry(
            requester,
            config=config,
            method="GET",
            url=f"{config.clob_base}{path}",
            headers=headers,
            body=None,
        )

    return _reconcile
