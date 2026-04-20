from __future__ import annotations

import base64
import hashlib
import hmac
import json
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

HttpRequester = Callable[[str, str, dict[str, str], bytes | None, float], dict[str, Any]]
TimestampProvider = Callable[[], int]


class SubmitterRequestError(Exception):
    def __init__(self, kind: str, *, retriable: bool = False):
        super().__init__(kind)
        self.kind = kind
        self.retriable = retriable


@dataclass(slots=True, frozen=True)
class RetryPolicy:
    max_attempts: int
    backoff_seconds: float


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
    passphrase: str = ""
    address: str = ""
    requester: HttpRequester | None = None
    submit_max_attempts: int = 3
    reconcile_max_attempts: int = 3
    submit_backoff_seconds: float = 0.1
    reconcile_backoff_seconds: float = 0.1
    timestamp_provider: TimestampProvider | None = None


Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]


def _build_l2_signature(secret: str, *, timestamp: int, method: str, path: str, body: bytes | None) -> str:
    decoded_secret: bytes
    try:
        decoded_secret = base64.urlsafe_b64decode(secret)
        if not decoded_secret:
            decoded_secret = secret.encode("utf-8")
    except Exception:
        # Backward-compatible fallback for legacy plain-text test fixtures.
        decoded_secret = secret.encode("utf-8")

    payload = f"{timestamp}{method.upper()}{path}"
    if body:
        payload += body.decode("utf-8")

    digest = hmac.new(decoded_secret, payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("utf-8")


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


def _classify_error(exc: Exception) -> SubmitterRequestError:
    if isinstance(exc, SubmitterRequestError):
        return exc
    if isinstance(exc, HTTPError):
        if exc.code == 429:
            return SubmitterRequestError("rate_limited", retriable=True)
        if exc.code >= 500:
            return SubmitterRequestError("upstream_5xx", retriable=True)
        if exc.code in {401, 403}:
            return SubmitterRequestError("auth_rejected", retriable=False)
        return SubmitterRequestError("upstream_4xx", retriable=False)
    if isinstance(exc, (TimeoutError, socket.timeout, URLError)):
        return SubmitterRequestError("network_timeout", retriable=True)
    if isinstance(exc, json.JSONDecodeError):
        return SubmitterRequestError("invalid_response", retriable=False)
    return SubmitterRequestError("unknown", retriable=True)


def _request_with_retry(
    requester: HttpRequester,
    *,
    config: PolymarketSubmitterConfig,
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    policy: RetryPolicy,
) -> dict[str, Any]:
    attempts = max(1, int(policy.max_attempts))
    backoff = max(0.0, float(policy.backoff_seconds))
    last_error: SubmitterRequestError | None = None

    for attempt in range(attempts):
        try:
            return requester(method, url, headers, body, config.timeout_seconds)
        except Exception as exc:
            classified = _classify_error(exc)
            last_error = classified
            if attempt >= attempts - 1 or not classified.retriable:
                raise classified
            if backoff > 0:
                time.sleep(backoff * (2**attempt))

    if last_error is not None:
        raise last_error
    raise SubmitterRequestError("unknown", retriable=False)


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
            policy=RetryPolicy(
                max_attempts=config.submit_max_attempts,
                backoff_seconds=config.submit_backoff_seconds,
            ),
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
            policy=RetryPolicy(
                max_attempts=config.reconcile_max_attempts,
                backoff_seconds=config.reconcile_backoff_seconds,
            ),
        )

    return _reconcile
