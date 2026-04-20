from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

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


class ClobClientLike(Protocol):
    def get_midpoint(self, token_id: str) -> Any: ...

    def create_order(self, order_args: Any, options: Any = None) -> Any: ...

    def post_order(self, order: Any, orderType: Any = None, post_only: bool = False) -> Any: ...

    def get_order(self, order_id: str) -> Any: ...


ClientFactory = Callable[["PolymarketSubmitterConfig"], ClobClientLike]


@dataclass(slots=True, frozen=True)
class PolymarketSubmitterConfig:
    clob_base: str = "https://clob.polymarket.com"
    timeout_seconds: float = 5.0
    api_key: str = ""
    private_key: str = ""
    passphrase: str = ""
    address: str = ""
    funder_address: str = ""
    l1_private_key: str = ""
    chain_id: int = 137
    signature_type: int = 0
    requester: HttpRequester | None = None
    client_factory: ClientFactory | None = None
    submit_max_attempts: int = 3
    reconcile_max_attempts: int = 3
    submit_backoff_seconds: float = 0.1
    reconcile_backoff_seconds: float = 0.1
    timestamp_provider: TimestampProvider | None = None


Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]


def _normalize_address(raw: Any) -> str:
    value = str(raw or "").strip().lower()
    if not value or value in {"none", "null", "nan"}:
        return ""
    return value


def _normalize_l1_private_key(raw: Any) -> str:
    key = str(raw or "").strip()
    if not key:
        return ""
    if not key.startswith("0x"):
        key = f"0x{key}"
    return key


def _normalize_side(raw: Any) -> str:
    side = str(raw or "").strip().lower()
    if side not in {"buy", "sell"}:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return side


def _normalize_token_id(raw: Any) -> str:
    token_id = str(raw or "").strip()
    if not token_id or token_id.lower() in {"none", "null", "nan"}:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return token_id


def _normalize_notional(raw: Any) -> float:
    try:
        notional = float(raw)
    except (TypeError, ValueError) as exc:
        raise SubmitterRequestError("payload_invalid", retriable=False) from exc
    if not math.isfinite(notional) or notional <= 0.0:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return notional


def _extract_price(raw: Any) -> float:
    candidates: list[Any] = []
    if isinstance(raw, dict):
        candidates.extend([raw.get("mid"), raw.get("midpoint"), raw.get("price")])
    else:
        candidates.append(raw)

    for candidate in candidates:
        try:
            value = float(candidate)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and 0.0 < value < 1.0:
            return value

    raise SubmitterRequestError("price_unavailable", retriable=False)


def _derive_nonce(client_order_id: str) -> int:
    digest = hashlib.sha256(client_order_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & 0x7FFFFFFF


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


def _side_to_clob(side: str) -> str:
    return "BUY" if side == "buy" else "SELL"


def _normalize_submit_payload(payload: dict[str, Any]) -> tuple[str, str, float, str]:
    token_id = _normalize_token_id(payload.get("token_id"))
    side = _normalize_side(payload.get("side"))
    notional = _normalize_notional(payload.get("notional", 0.0))
    client_order_id = str(payload.get("client_order_id", "")).strip()
    if not client_order_id:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return token_id, side, notional, client_order_id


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


def _request_with_retry(call: Callable[[], Any], policy: RetryPolicy) -> Any:
    attempts = max(1, int(policy.max_attempts))
    backoff = max(0.0, float(policy.backoff_seconds))
    last_error: SubmitterRequestError | None = None

    for attempt in range(attempts):
        try:
            return call()
        except Exception as exc:  # pragma: no cover - covered via classification tests.
            classified = _classify_error(exc)
            last_error = classified
            if attempt >= attempts - 1 or not classified.retriable:
                raise classified
            if backoff > 0:
                time.sleep(backoff * (2**attempt))

    if last_error is not None:
        raise last_error
    raise SubmitterRequestError("unknown", retriable=False)


def _classify_error(exc: Exception) -> SubmitterRequestError:
    if isinstance(exc, SubmitterRequestError):
        return exc

    try:
        from py_clob_client.exceptions import PolyApiException  # type: ignore
    except Exception:  # pragma: no cover - defensive import fallback.
        PolyApiException = None  # type: ignore

    if PolyApiException is not None and isinstance(exc, PolyApiException):
        status = int(getattr(exc, "status_code", 0) or 0)
        if status == 429:
            return SubmitterRequestError("rate_limited", retriable=True)
        if status >= 500:
            return SubmitterRequestError("upstream_5xx", retriable=True)
        if status in {401, 403}:
            return SubmitterRequestError("auth_rejected", retriable=False)
        if status >= 400:
            return SubmitterRequestError("upstream_4xx", retriable=False)
        return SubmitterRequestError("invalid_response", retriable=False)

    if isinstance(exc, TimeoutError):
        return SubmitterRequestError("network_timeout", retriable=True)
    if isinstance(exc, ValueError):
        return SubmitterRequestError("payload_invalid", retriable=False)
    return SubmitterRequestError("unknown", retriable=True)


def _build_clob_client(config: PolymarketSubmitterConfig) -> ClobClientLike:
    if config.client_factory is not None:
        return config.client_factory(config)

    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import ApiCreds
        from py_clob_client.signer import Signer
    except Exception as exc:  # pragma: no cover - runtime dependency guard.
        raise SubmitterRequestError("client_dependency_missing", retriable=False) from exc

    if not config.api_key or not config.private_key or not config.passphrase:
        raise SubmitterRequestError("credentials_missing", retriable=False)

    l1_private_key = _normalize_l1_private_key(config.l1_private_key)
    if not l1_private_key:
        raise SubmitterRequestError("l1_private_key_missing", retriable=False)

    signer = Signer(l1_private_key, int(config.chain_id))
    derived_signer = _normalize_address(signer.address())
    configured_signer = _normalize_address(config.address)
    if configured_signer and configured_signer != derived_signer:
        raise SubmitterRequestError("signer_address_mismatch", retriable=False)

    funder = _normalize_address(config.funder_address) or configured_signer or derived_signer

    creds = ApiCreds(
        api_key=config.api_key,
        api_secret=config.private_key,
        api_passphrase=config.passphrase,
    )
    return ClobClient(
        host=config.clob_base,
        chain_id=int(config.chain_id),
        key=l1_private_key,
        creds=creds,
        signature_type=int(config.signature_type),
        funder=funder,
    )


def _build_order_args_factory(config: PolymarketSubmitterConfig) -> tuple[Callable[..., Any], Any]:
    if config.client_factory is not None:
        return (lambda **kwargs: kwargs), "GTC"

    try:
        from py_clob_client.clob_types import OrderArgs, OrderType
    except Exception as exc:  # pragma: no cover - runtime dependency guard.
        raise SubmitterRequestError("client_dependency_missing", retriable=False) from exc
    return OrderArgs, OrderType.GTC


def build_polymarket_submitter(config: PolymarketSubmitterConfig) -> Submitter:
    submit_policy = RetryPolicy(
        max_attempts=config.submit_max_attempts,
        backoff_seconds=config.submit_backoff_seconds,
    )

    if config.requester is not None:
        requester = config.requester

        def _submit_via_requester(payload: dict[str, Any]) -> dict[str, Any]:
            token_id, side, notional, client_order_id = _normalize_submit_payload(payload)
            normalized_payload = dict(payload)
            normalized_payload["token_id"] = token_id
            normalized_payload["side"] = side
            normalized_payload["notional"] = notional
            normalized_payload["client_order_id"] = client_order_id
            body = json.dumps(normalized_payload, ensure_ascii=False).encode("utf-8")
            path = "/orders"
            headers = _auth_headers(
                config,
                method="POST",
                path=path,
                body=body,
                idempotency_key=client_order_id,
            )
            return _request_with_retry(
                lambda: requester(
                    "POST",
                    f"{config.clob_base}{path}",
                    headers,
                    body,
                    config.timeout_seconds,
                ),
                submit_policy,
            )

        return _submit_via_requester

    client = _build_clob_client(config)
    order_args_factory, order_type = _build_order_args_factory(config)

    def _submit(payload: dict[str, Any]) -> dict[str, Any]:
        token_id, side, notional, client_order_id = _normalize_submit_payload(payload)

        midpoint = _request_with_retry(lambda: client.get_midpoint(token_id), submit_policy)
        price = _extract_price(midpoint)
        size = notional / price
        if not math.isfinite(size) or size <= 0.0:
            raise SubmitterRequestError("payload_invalid", retriable=False)

        order_args = order_args_factory(
            token_id=token_id,
            price=price,
            size=size,
            side=_side_to_clob(side),
            nonce=_derive_nonce(client_order_id),
        )
        order = _request_with_retry(lambda: client.create_order(order_args), submit_policy)
        response = _request_with_retry(lambda: client.post_order(order, orderType=order_type), submit_policy)

        if isinstance(response, dict):
            normalized = dict(response)
        else:
            normalized = {"raw": response}
        normalized.setdefault("order_id", _extract_order_id(normalized))
        return normalized

    return _submit


def build_polymarket_reconciler(config: PolymarketSubmitterConfig) -> Reconciler:
    reconcile_policy = RetryPolicy(
        max_attempts=config.reconcile_max_attempts,
        backoff_seconds=config.reconcile_backoff_seconds,
    )

    if config.requester is not None:
        requester = config.requester

        def _reconcile_via_requester(order_id: str) -> dict[str, Any]:
            normalized_order_id = str(order_id or "").strip()
            if not normalized_order_id:
                raise SubmitterRequestError("payload_invalid", retriable=False)
            path = f"/orders/{normalized_order_id}"
            headers = _auth_headers(
                config,
                method="GET",
                path=path,
                body=None,
                idempotency_key=None,
            )
            return _request_with_retry(
                lambda: requester(
                    "GET",
                    f"{config.clob_base}{path}",
                    headers,
                    None,
                    config.timeout_seconds,
                ),
                reconcile_policy,
            )

        return _reconcile_via_requester

    client = _build_clob_client(config)

    def _reconcile(order_id: str) -> dict[str, Any]:
        normalized_order_id = str(order_id or "").strip()
        if not normalized_order_id:
            raise SubmitterRequestError("payload_invalid", retriable=False)
        response = _request_with_retry(lambda: client.get_order(normalized_order_id), reconcile_policy)
        if isinstance(response, dict):
            return response
        return {"raw": response}

    return _reconcile
