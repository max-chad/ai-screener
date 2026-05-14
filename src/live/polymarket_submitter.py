from __future__ import annotations

import hashlib
import json
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from src.clients.polymarket_constraints import (
    coerce_price_to_tick,
    estimate_taker_fee_quote,
    extract_minimum_order_size,
    extract_minimum_tick_size,
    is_marketable_limit_order,
)
from src.system.file_lock import FileLockUnavailable, advisory_file_lock
from src.live.polymarket_legacy_transport import (
    LegacyPolymarketTransportConfig,
    LegacyPolymarketTransportError,
    reconcile_order_via_legacy_rest,
    submit_order_via_legacy_rest,
)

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


@dataclass(slots=True, frozen=True)
class _BalanceAllowanceParamsFallback:
    asset_type: str
    token_id: str | None = None
    signature_type: int = -1


class ClobClientLike(Protocol):
    def get_midpoint(self, token_id: str) -> Any: ...

    def get_balance_allowance(self, params: Any = None) -> Any: ...

    def get_order_book(self, token_id: str) -> Any: ...

    def create_order(self, order_args: Any, options: Any = None) -> Any: ...

    def post_order(self, order: Any, orderType: Any = None, post_only: bool = False) -> Any: ...

    def get_order(self, order_id: str) -> Any: ...

    def cancel(self, order_id: str) -> Any: ...

    def cancel_all(self) -> Any: ...

    def post_heartbeat(self, heartbeat_id: str | None) -> Any: ...


ClientFactory = Callable[["PolymarketSubmitterConfig"], ClobClientLike]


@dataclass(slots=True, frozen=True)
class PolymarketSubmitterConfig:
    gamma_base: str = "https://gamma-api.polymarket.com"
    clob_base: str = "https://clob.polymarket.com"
    timeout_seconds: float = 5.0
    require_resting_order_lifecycle_readiness: bool = False
    resting_order_lifecycle_ready: bool = False
    api_key: str = ""
    private_key: str = ""
    passphrase: str = ""
    address: str = ""
    funder_address: str = ""
    l1_private_key: str = ""
    chain_id: int = 137
    signature_type: int = 0
    requester: HttpRequester | None = None
    transport_requester: HttpRequester | None = None
    client_factory: ClientFactory | None = None
    enable_target_adapter_runtime: bool = False
    require_pre_submit_intent_store: bool = False
    pre_submit_intent_path: str = ""
    submit_max_attempts: int = 3
    reconcile_max_attempts: int = 3
    submit_backoff_seconds: float = 0.1
    reconcile_backoff_seconds: float = 0.1
    timestamp_provider: TimestampProvider | None = None
    fallback_taker_fee_bps: float = 4.0


Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]
Canceler = Callable[[str], dict[str, Any]]
CancelAller = Callable[[], dict[str, Any]]
HeartbeatSender = Callable[[], dict[str, Any]]


def _build_legacy_transport_config(config: "PolymarketSubmitterConfig") -> LegacyPolymarketTransportConfig:
    return LegacyPolymarketTransportConfig(
        clob_base=config.clob_base,
        timeout_seconds=config.timeout_seconds,
        api_key=config.api_key,
        private_key=config.private_key,
        passphrase=config.passphrase,
        address=config.address,
        timestamp_provider=config.timestamp_provider,
    )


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


def _normalize_market_id(raw: Any) -> str:
    market_id = str(raw or "").strip()
    if not market_id or market_id.lower() in {"none", "null", "nan"}:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return market_id


def _normalize_order_id(raw: Any) -> str:
    order_id = str(raw or "").strip()
    if not order_id or order_id.lower() in {"none", "null", "nan"}:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return order_id


def _normalize_client_response(response: Any) -> dict[str, Any]:
    if isinstance(response, dict):
        return response
    return {"raw": response}


def _assert_resting_order_lifecycle_ready(config: PolymarketSubmitterConfig) -> None:
    if config.require_resting_order_lifecycle_readiness and not config.resting_order_lifecycle_ready:
        raise SubmitterRequestError("resting_order_mode_unsupported", retriable=False)


def _assert_target_adapter_runtime_ready(config: PolymarketSubmitterConfig) -> None:
    if not config.enable_target_adapter_runtime:
        raise SubmitterRequestError("target_adapter_runtime_not_ready", retriable=False)


def _default_http_requester(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> dict[str, Any]:
    req = Request(url, data=body, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as resp:  # nosec - controlled outbound API calls only
        raw = resp.read().decode("utf-8")
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        return {"data": parsed}
    return {"raw": parsed}


def _extract_market_token_ids(payload: Any) -> tuple[str, ...]:
    if isinstance(payload, list):
        market = next((row for row in payload if isinstance(row, dict)), {})
    elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
        market = next((row for row in payload.get("data", []) if isinstance(row, dict)), {})
    elif isinstance(payload, dict):
        market = payload
    else:
        market = {}

    raw_tokens = market.get("clobTokenIds", market.get("clob_token_ids", []))
    if isinstance(raw_tokens, str):
        try:
            loaded = json.loads(raw_tokens)
            raw_tokens = loaded if isinstance(loaded, list) else []
        except json.JSONDecodeError:
            raw_tokens = []
    if not isinstance(raw_tokens, list):
        raw_tokens = []
    tokens = [str(token).strip() for token in raw_tokens if str(token).strip()]
    return tuple(dict.fromkeys(tokens))


def _validate_market_token_membership(
    config: PolymarketSubmitterConfig,
    requester: HttpRequester,
    *,
    market_id: str,
    token_id: str,
) -> None:
    response = requester(
        "GET",
        f"{config.gamma_base}/markets/{quote(market_id)}",
        {
            "Accept": "application/json",
            "User-Agent": "hermes-ai-screener/1.0",
        },
        None,
        config.timeout_seconds,
    )
    allowed_tokens = _extract_market_token_ids(response)
    if not allowed_tokens:
        raise SubmitterRequestError("market_token_unverified", retriable=False)
    if token_id not in allowed_tokens:
        raise SubmitterRequestError("token_market_mismatch", retriable=False)


def _derive_nonce(client_order_id: str) -> int:
    digest = hashlib.sha256(client_order_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & 0x7FFFFFFF


def _resolve_order_nonce(signature_type: int, client_order_id: str) -> int:
    normalized_signature_type = max(0, int(signature_type))
    if normalized_signature_type in {1, 2}:
        return 0
    return _derive_nonce(client_order_id)


def _intent_fingerprint(record: dict[str, Any]) -> str:
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _persist_pre_submit_intent(
    config: PolymarketSubmitterConfig,
    *,
    adapter_kind: str,
    market_id: str,
    token_id: str,
    side: str,
    notional: float,
    limit_price: float | None,
    size: float | None,
    client_order_id: str,
) -> None:
    if not config.require_pre_submit_intent_store:
        return

    raw_path = str(config.pre_submit_intent_path or "").strip()
    if not raw_path:
        raise SubmitterRequestError("pre_submit_intent_store_missing", retriable=False)

    intent = {
        "adapter_kind": str(adapter_kind),
        "client_order_id": client_order_id,
        "limit_price": limit_price,
        "market_id": market_id,
        "notional": notional,
        "side": side,
        "size": size,
        "token_id": token_id,
    }
    fingerprint = _intent_fingerprint(intent)
    record = {
        "type": "pre_submit_intent",
        "version": 1,
        "status": "pending",
        "fingerprint": fingerprint,
        "intent": intent,
    }

    _append_pre_submit_intent_record(
        config,
        record,
        client_order_id=client_order_id,
        fingerprint=fingerprint,
        enforce_unique_intent=True,
    )


def _append_pre_submit_intent_status(
    config: PolymarketSubmitterConfig,
    *,
    client_order_id: str,
    status: str,
    order_id: str | None = None,
    reconciliation_status: str | None = None,
    terminal: bool = False,
    reason: str | None = None,
) -> None:
    if not config.require_pre_submit_intent_store:
        return

    normalized_client_order_id = str(client_order_id or "").strip()
    if not normalized_client_order_id:
        raise SubmitterRequestError("pre_submit_intent_status_invalid", retriable=False)
    record: dict[str, Any] = {
        "type": "pre_submit_intent_status",
        "version": 1,
        "client_order_id": normalized_client_order_id,
        "status": str(status),
        "terminal": bool(terminal),
    }
    if order_id:
        record["order_id"] = str(order_id)
    if reconciliation_status:
        record["reconciliation_status"] = str(reconciliation_status)
    if reason:
        record["reason"] = str(reason)

    _append_pre_submit_intent_record(
        config,
        record,
        client_order_id=normalized_client_order_id,
        fingerprint=None,
        enforce_unique_intent=False,
    )


def _append_pre_submit_intent_record(
    config: PolymarketSubmitterConfig,
    record: dict[str, Any],
    *,
    client_order_id: str,
    fingerprint: str | None,
    enforce_unique_intent: bool,
) -> None:
    raw_path = str(config.pre_submit_intent_path or "").strip()
    if not raw_path:
        raise SubmitterRequestError("pre_submit_intent_store_missing", retriable=False)

    path = Path(raw_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+", encoding="utf-8") as handle:
            with advisory_file_lock(handle, "exclusive"):
                handle.seek(0)
                for line in handle:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        existing = json.loads(stripped)
                    except json.JSONDecodeError as exc:
                        raise SubmitterRequestError("pre_submit_intent_store_corrupt", retriable=False) from exc
                    if not enforce_unique_intent:
                        continue
                    if not isinstance(existing, dict) or existing.get("type") != "pre_submit_intent":
                        continue
                    existing_intent = existing.get("intent")
                    if not isinstance(existing_intent, dict):
                        continue
                    if str(existing_intent.get("client_order_id", "")).strip() != client_order_id:
                        continue
                    if existing.get("fingerprint") == fingerprint:
                        raise SubmitterRequestError("submit_acceptance_uncertain", retriable=False)
                    raise SubmitterRequestError("pre_submit_intent_conflict", retriable=False)

                if record.get("type") == "pre_submit_intent_status":
                    record["status_sequence"] = _next_pre_submit_status_sequence(
                        handle, client_order_id=client_order_id
                    )
                handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        try:
            directory_fd = os.open(str(path.parent), os.O_RDONLY)
        except OSError:
            directory_fd = None
        if directory_fd is not None:
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    except SubmitterRequestError:
        raise
    except (OSError, FileLockUnavailable) as exc:
        raise SubmitterRequestError("pre_submit_intent_store_unavailable", retriable=False) from exc


def _next_pre_submit_status_sequence(handle: Any, *, client_order_id: str) -> int:
    current_position = handle.tell()
    try:
        handle.seek(0)
        max_sequence = 0
        fallback_count = 0
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise SubmitterRequestError("pre_submit_intent_store_corrupt", retriable=False) from exc
            if not isinstance(row, dict) or row.get("type") != "pre_submit_intent_status":
                continue
            if str(row.get("client_order_id", "")).strip() != client_order_id:
                continue
            fallback_count += 1
            raw_sequence = row.get("status_sequence")
            if isinstance(raw_sequence, bool):
                continue
            try:
                sequence = int(raw_sequence)
            except (TypeError, ValueError):
                continue
            if sequence > max_sequence:
                max_sequence = sequence
        return max(max_sequence, fallback_count) + 1
    finally:
        handle.seek(current_position)


def _side_to_clob(side: str) -> str:
    return "BUY" if side == "buy" else "SELL"


def _normalize_limit_price(raw_price: Any) -> float:
    if raw_price is None:
        raise SubmitterRequestError("limit_price_required", retriable=False)
    try:
        price = float(raw_price)
    except (TypeError, ValueError):
        raise SubmitterRequestError("payload_invalid", retriable=False)
    if not math.isfinite(price) or not (0.0 < price < 1.0):
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return price


def _normalize_submit_payload(payload: dict[str, Any]) -> tuple[str, str, float, str, float]:
    token_id = _normalize_token_id(payload.get("token_id"))
    side = _normalize_side(payload.get("side"))
    notional = _normalize_notional(payload.get("notional", 0.0))
    client_order_id = str(payload.get("client_order_id", "")).strip()
    limit_price = _normalize_limit_price(payload.get("limit_price"))
    if not client_order_id:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    return token_id, side, notional, client_order_id, limit_price


_BALANCE_UNIT_SCALE = 1_000_000
_BALANCE_ASSET_COLLATERAL = "COLLATERAL"
_BALANCE_ASSET_CONDITIONAL = "CONDITIONAL"


def _scaled_units(value: float) -> int:
    if not math.isfinite(value) or value <= 0.0:
        return 0
    return max(0, math.ceil(value * _BALANCE_UNIT_SCALE - 1e-12))


def _extract_balance_units(payload: Any) -> int:
    if not isinstance(payload, dict):
        raise SubmitterRequestError("balance_unavailable", retriable=False)
    raw_balance = str(payload.get("balance", "")).strip()
    if not raw_balance:
        raise SubmitterRequestError("balance_unavailable", retriable=False)
    try:
        balance_units = int(raw_balance)
    except (TypeError, ValueError) as exc:
        raise SubmitterRequestError("balance_unavailable", retriable=False) from exc
    return max(0, balance_units)


def _build_balance_allowance_params(
    config: PolymarketSubmitterConfig,
    *,
    asset_type: str,
    token_id: str | None = None,
) -> Any:
    signature_type = int(config.signature_type)
    if config.client_factory is not None:
        return _BalanceAllowanceParamsFallback(
            asset_type=asset_type,
            token_id=token_id,
            signature_type=signature_type,
        )

    try:
        from py_clob_client.clob_types import AssetType, BalanceAllowanceParams  # type: ignore
    except Exception as exc:  # pragma: no cover - runtime dependency guard.
        raise SubmitterRequestError("client_dependency_missing", retriable=False) from exc

    resolved_asset_type = (
        AssetType.COLLATERAL if asset_type == _BALANCE_ASSET_COLLATERAL else AssetType.CONDITIONAL
    )
    return BalanceAllowanceParams(
        asset_type=resolved_asset_type,
        token_id=token_id,
        signature_type=signature_type,
    )


def _assert_balance_available(
    client: ClobClientLike,
    config: PolymarketSubmitterConfig,
    *,
    token_id: str,
    side: str,
    notional: float,
    price: float,
    book: Any,
    submit_payload: dict[str, Any],
    policy: RetryPolicy,
) -> None:
    def _get_balance(asset_type: str, token: str | None = None) -> int:
        params = _build_balance_allowance_params(
            config,
            asset_type=asset_type,
            token_id=token,
        )
        payload = _request_with_retry(lambda: client.get_balance_allowance(params), policy)
        return _extract_balance_units(payload)

    if side == "buy":
        available_collateral = _get_balance(_BALANCE_ASSET_COLLATERAL)
        required_notional = notional
        if is_marketable_limit_order(price, side, book):
            fee_quote = estimate_taker_fee_quote(
                submit_payload,
                price=price,
                notional=notional,
                fallback_fee_bps=max(0.0, float(config.fallback_taker_fee_bps)),
            )
            required_notional += fee_quote.fee_notional
        required_collateral = _scaled_units(required_notional)
        if available_collateral < required_collateral:
            raise SubmitterRequestError("collateral_balance_insufficient", retriable=False)
        return

    required_position = _scaled_units(notional / price)
    available_position = _get_balance(_BALANCE_ASSET_CONDITIONAL, token_id)
    if available_position < required_position:
        raise SubmitterRequestError("conditional_token_balance_insufficient", retriable=False)


def _extract_min_order_size(payload: Any) -> float:
    min_order_size = extract_minimum_order_size(payload)
    if min_order_size is None:
        raise SubmitterRequestError("book_unavailable", retriable=False)
    return min_order_size


def _extract_tick_size(payload: Any) -> float:
    tick_size = extract_minimum_tick_size(payload)
    if tick_size is None:
        raise SubmitterRequestError("book_unavailable", retriable=False)
    return tick_size


def _coerce_price_to_tick(price: float, tick_size: float, side: str, *, strict_bound: bool = False) -> float:
    try:
        return coerce_price_to_tick(price, tick_size, side, strict_bound=strict_bound)
    except ValueError as exc:
        if not math.isfinite(tick_size) or tick_size <= 0.0 or tick_size >= 1.0:
            raise SubmitterRequestError("book_unavailable", retriable=False) from exc
        raise SubmitterRequestError("payload_invalid", retriable=False) from exc


def _assert_order_size_meets_minimum(book: Any, *, size: float) -> None:
    min_order_size = _extract_min_order_size(book)
    if size < min_order_size:
        raise SubmitterRequestError("order_size_below_minimum", retriable=False)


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

    if isinstance(exc, HTTPError):
        if exc.code == 429:
            return SubmitterRequestError("rate_limited", retriable=True)
        if exc.code >= 500:
            return SubmitterRequestError("upstream_5xx", retriable=True)
        if exc.code in {401, 403}:
            return SubmitterRequestError("auth_rejected", retriable=False)
        return SubmitterRequestError("upstream_4xx", retriable=False)
    if isinstance(exc, URLError):
        return SubmitterRequestError("network_timeout", retriable=True)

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

    normalized_signature_type = max(0, int(config.signature_type))
    normalized_funder = _normalize_address(config.funder_address)
    if normalized_signature_type in {1, 2}:
        if not normalized_funder:
            raise SubmitterRequestError("funder_address_missing", retriable=False)
        if normalized_funder in {configured_signer, derived_signer}:
            raise SubmitterRequestError("funder_matches_signer", retriable=False)
        funder = normalized_funder
    else:
        funder = normalized_funder or configured_signer or derived_signer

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


def _build_submit_policy(config: PolymarketSubmitterConfig) -> RetryPolicy:
    return RetryPolicy(
        max_attempts=config.submit_max_attempts,
        backoff_seconds=config.submit_backoff_seconds,
    )


def _build_reconcile_policy(config: PolymarketSubmitterConfig) -> RetryPolicy:
    return RetryPolicy(
        max_attempts=config.reconcile_max_attempts,
        backoff_seconds=config.reconcile_backoff_seconds,
    )


def _build_order_submission(
    payload: dict[str, Any],
    *,
    config: PolymarketSubmitterConfig,
    client: ClobClientLike,
    order_args_factory: Callable[..., Any],
    order_type: Any,
    submit_policy: RetryPolicy,
    transport_requester: HttpRequester,
    adapter_kind: str,
) -> tuple[Any, Any, str]:
    market_id = _normalize_market_id(payload.get("market_id"))
    token_id, side, notional, client_order_id, limit_price = _normalize_submit_payload(payload)
    _request_with_retry(
        lambda: _validate_market_token_membership(
            config,
            transport_requester,
            market_id=market_id,
            token_id=token_id,
        ),
        submit_policy,
    )

    book = _request_with_retry(lambda: client.get_order_book(token_id), submit_policy)
    tick_size = _extract_tick_size(book)
    price = _coerce_price_to_tick(limit_price, tick_size, side, strict_bound=True)
    size = notional / price
    if not math.isfinite(size) or size <= 0.0:
        raise SubmitterRequestError("payload_invalid", retriable=False)
    _assert_balance_available(
        client,
        config,
        token_id=token_id,
        side=side,
        notional=notional,
        price=price,
        book=book,
        submit_payload=payload,
        policy=submit_policy,
    )
    _assert_order_size_meets_minimum(book, size=size)
    _persist_pre_submit_intent(
        config,
        adapter_kind=adapter_kind,
        market_id=market_id,
        token_id=token_id,
        side=side,
        notional=notional,
        limit_price=price,
        size=size,
        client_order_id=client_order_id,
    )

    order_args = order_args_factory(
        token_id=token_id,
        price=price,
        size=size,
        side=_side_to_clob(side),
        nonce=_resolve_order_nonce(config.signature_type, client_order_id),
    )
    order = _request_with_retry(lambda: client.create_order(order_args), submit_policy)
    return order, order_type, client_order_id


def build_polymarket_submitter(config: PolymarketSubmitterConfig) -> Submitter:
    _assert_resting_order_lifecycle_ready(config)
    submit_policy = _build_submit_policy(config)

    client = _build_clob_client(config)
    order_args_factory, order_type = _build_order_args_factory(config)
    transport_requester = config.transport_requester or config.requester or _default_http_requester
    legacy_transport_config = _build_legacy_transport_config(config)

    def _submit(payload: dict[str, Any]) -> dict[str, Any]:
        order, resolved_order_type, client_order_id = _build_order_submission(
            payload,
            config=config,
            client=client,
            order_args_factory=order_args_factory,
            order_type=order_type,
            submit_policy=submit_policy,
            transport_requester=transport_requester,
            adapter_kind="legacy",
        )
        try:
            return submit_order_via_legacy_rest(
                legacy_transport_config,
                transport_requester,
                retry=lambda call: _request_with_retry(call, submit_policy),
                order=order,
                order_type=resolved_order_type,
                client_order_id=client_order_id,
                post_only=False,
            )
        except LegacyPolymarketTransportError as exc:
            raise SubmitterRequestError(exc.kind, retriable=False) from exc

    return _submit


def build_target_polymarket_submitter(config: PolymarketSubmitterConfig) -> Submitter:
    _assert_resting_order_lifecycle_ready(config)
    _assert_target_adapter_runtime_ready(config)
    submit_policy = _build_submit_policy(config)
    client = _build_clob_client(config)
    order_args_factory, order_type = _build_order_args_factory(config)
    transport_requester = config.transport_requester or config.requester or _default_http_requester

    def _submit(payload: dict[str, Any]) -> dict[str, Any]:
        order, resolved_order_type, _client_order_id = _build_order_submission(
            payload,
            config=config,
            client=client,
            order_args_factory=order_args_factory,
            order_type=order_type,
            submit_policy=submit_policy,
            transport_requester=transport_requester,
            adapter_kind="target",
        )
        response = _request_with_retry(
            lambda: client.post_order(order, orderType=resolved_order_type, post_only=False),
            submit_policy,
        )
        return _normalize_client_response(response)

    return _submit


def build_polymarket_reconciler(config: PolymarketSubmitterConfig) -> Reconciler:
    reconcile_policy = _build_reconcile_policy(config)
    legacy_transport_config = _build_legacy_transport_config(config)

    if config.requester is not None:
        requester = config.requester

        def _reconcile_via_requester(order_id: str) -> dict[str, Any]:
            try:
                return reconcile_order_via_legacy_rest(
                    legacy_transport_config,
                    requester,
                    retry=lambda call: _request_with_retry(call, reconcile_policy),
                    order_id=order_id,
                )
            except LegacyPolymarketTransportError as exc:
                raise SubmitterRequestError(exc.kind, retriable=False) from exc

        return _reconcile_via_requester

    client = _build_clob_client(config)

    def _reconcile(order_id: str) -> dict[str, Any]:
        normalized_order_id = _normalize_order_id(order_id)
        response = _request_with_retry(lambda: client.get_order(normalized_order_id), reconcile_policy)
        return _normalize_client_response(response)

    return _reconcile


def build_target_polymarket_reconciler(config: PolymarketSubmitterConfig) -> Reconciler:
    _assert_target_adapter_runtime_ready(config)
    reconcile_policy = _build_reconcile_policy(config)
    client = _build_clob_client(config)

    def _reconcile(order_id: str) -> dict[str, Any]:
        normalized_order_id = _normalize_order_id(order_id)
        response = _request_with_retry(lambda: client.get_order(normalized_order_id), reconcile_policy)
        return _normalize_client_response(response)

    return _reconcile


def build_target_polymarket_canceler(config: PolymarketSubmitterConfig) -> Canceler:
    _assert_target_adapter_runtime_ready(config)
    control_policy = _build_reconcile_policy(config)
    client = _build_clob_client(config)

    def _cancel(order_id: str) -> dict[str, Any]:
        normalized_order_id = _normalize_order_id(order_id)
        response = _request_with_retry(lambda: client.cancel(normalized_order_id), control_policy)
        return _normalize_client_response(response)

    return _cancel


def build_target_polymarket_cancel_all(config: PolymarketSubmitterConfig) -> CancelAller:
    _assert_target_adapter_runtime_ready(config)
    control_policy = _build_reconcile_policy(config)
    client = _build_clob_client(config)

    def _cancel_all() -> dict[str, Any]:
        response = _request_with_retry(client.cancel_all, control_policy)
        return _normalize_client_response(response)

    return _cancel_all


def build_target_polymarket_heartbeat(config: PolymarketSubmitterConfig) -> HeartbeatSender:
    _assert_target_adapter_runtime_ready(config)
    control_policy = _build_reconcile_policy(config)
    client = _build_clob_client(config)

    def _heartbeat() -> dict[str, Any]:
        response = _request_with_retry(lambda: client.post_heartbeat(None), control_policy)
        return _normalize_client_response(response)

    return _heartbeat


__all__ = [
    "CancelAller",
    "Canceler",
    "ClobClientLike",
    "ClientFactory",
    "HeartbeatSender",
    "PolymarketSubmitterConfig",
    "Reconciler",
    "RetryPolicy",
    "Submitter",
    "SubmitterRequestError",
    "build_polymarket_reconciler",
    "build_polymarket_submitter",
    "build_target_polymarket_cancel_all",
    "build_target_polymarket_canceler",
    "build_target_polymarket_heartbeat",
    "build_target_polymarket_reconciler",
    "build_target_polymarket_submitter",
]
