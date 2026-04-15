from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable
from urllib.request import Request, urlopen

HttpRequester = Callable[[str, str, dict[str, str], bytes | None, float], dict[str, Any]]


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


Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]


def _auth_headers(config: PolymarketSubmitterConfig) -> dict[str, str]:
    return {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "POLYMARKET-API-KEY": config.api_key,
        "POLYMARKET-PRIVATE-KEY": config.private_key,
    }


def build_polymarket_submitter(config: PolymarketSubmitterConfig) -> Submitter:
    requester = config.requester or _default_requester

    def _submit(payload: dict[str, Any]) -> dict[str, Any]:
        client_order_id = str(payload.get("client_order_id", "")).strip()
        headers = _auth_headers(config)
        headers["X-Idempotency-Key"] = client_order_id
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return requester("POST", f"{config.clob_base}/orders", headers, body, config.timeout_seconds)

    return _submit


def build_polymarket_reconciler(config: PolymarketSubmitterConfig) -> Reconciler:
    requester = config.requester or _default_requester

    def _reconcile(order_id: str) -> dict[str, Any]:
        headers = _auth_headers(config)
        return requester("GET", f"{config.clob_base}/orders/{order_id}", headers, None, config.timeout_seconds)

    return _reconcile
