from __future__ import annotations

import json
import socket
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

Json = dict[str, Any] | list[Any] | str | int | float | bool | None
HyperliquidRequester = Callable[[str, dict[str, object], float], Json]


@dataclass(slots=True, frozen=True)
class HyperliquidInfoResult:
    payload: Json
    degraded: bool = False
    endpoint_error_counts: dict[str, int] | None = None
    schema_miss_counts: dict[str, int] | None = None
    degradation_reasons: tuple[str, ...] = ()
    executable_evidence: bool = True
    reference_only_reason: str | None = None

    def __post_init__(self) -> None:
        if self.endpoint_error_counts is None:
            object.__setattr__(self, "endpoint_error_counts", {})
        if self.schema_miss_counts is None:
            object.__setattr__(self, "schema_miss_counts", {})


@dataclass(slots=True)
class HyperliquidClient:
    base_url: str = "https://api.hyperliquid.xyz"
    timeout_seconds: float = 5.0
    max_attempts: int = 3
    backoff_seconds: float = 0.05
    user_agent: str = "hermes-ai-screener/1.0"
    requester: HyperliquidRequester | None = None

    def outcome_meta(self) -> HyperliquidInfoResult:
        return self._info_request(
            endpoint_name="outcomeMeta",
            payload={"type": "outcomeMeta"},
            schema_validator=_valid_outcome_meta,
            schema_key="outcomeMeta.outcomes",
        )

    def all_mids(self) -> HyperliquidInfoResult:
        result = self._info_request(
            endpoint_name="allMids",
            payload={"type": "allMids"},
            schema_validator=lambda payload: isinstance(payload, Mapping),
            schema_key="allMids",
        )
        if result.degraded:
            return HyperliquidInfoResult(
                payload=result.payload,
                degraded=True,
                endpoint_error_counts=dict(result.endpoint_error_counts or {}),
                schema_miss_counts=dict(result.schema_miss_counts or {}),
                degradation_reasons=result.degradation_reasons,
                executable_evidence=False,
                reference_only_reason="allMids_may_fallback_to_last_trade",
            )
        return HyperliquidInfoResult(
            payload=result.payload,
            degraded=False,
            executable_evidence=False,
            reference_only_reason="allMids_may_fallback_to_last_trade",
        )

    def l2_book(self, coin: str) -> HyperliquidInfoResult:
        normalized_coin = str(coin or "").strip()
        if not normalized_coin:
            return _schema_miss("l2Book.coin")
        return self._info_request(
            endpoint_name="l2Book",
            payload={"type": "l2Book", "coin": normalized_coin},
            schema_validator=_valid_l2_book,
            schema_key="l2Book.levels",
        )

    def spot_meta_and_asset_ctxs(self) -> HyperliquidInfoResult:
        return self._info_request(
            endpoint_name="spotMetaAndAssetCtxs",
            payload={"type": "spotMetaAndAssetCtxs"},
            schema_validator=lambda payload: isinstance(payload, list) and len(payload) >= 2,
            schema_key="spotMetaAndAssetCtxs",
        )

    def _info_request(
        self,
        *,
        endpoint_name: str,
        payload: dict[str, object],
        schema_validator: Callable[[Json], bool],
        schema_key: str,
    ) -> HyperliquidInfoResult:
        try:
            response = self._request_json(payload)
        except (HTTPError, TimeoutError, socket.timeout, URLError, OSError, json.JSONDecodeError):
            return HyperliquidInfoResult(
                payload=None,
                degraded=True,
                endpoint_error_counts={endpoint_name: 1},
                degradation_reasons=(f"endpoint_error:{endpoint_name}",),
            )
        if not schema_validator(response):
            return _schema_miss(schema_key)
        return HyperliquidInfoResult(payload=response)

    def _request_json(self, payload: dict[str, object]) -> Json:
        last: Exception | None = None
        for attempt in range(self.max_attempts):
            try:
                fn = self.requester or self._http_post
                return fn(self._info_url(), payload, self.timeout_seconds)
            except HTTPError as exc:
                last = exc
                if not (exc.code in {408, 429} or exc.code >= 500):
                    raise
            except (TimeoutError, socket.timeout, URLError, OSError, json.JSONDecodeError) as exc:
                last = exc
            if attempt < self.max_attempts - 1:
                time.sleep(self.backoff_seconds * (2**attempt))
        if last is not None:
            raise last
        raise RuntimeError("Hyperliquid request failed")

    def _http_post(self, url: str, payload: dict[str, object], timeout: float) -> Json:
        body = json.dumps(payload).encode("utf-8")
        req = Request(
            url,
            data=body,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": self.user_agent,
            },
            method="POST",
        )
        with urlopen(req, timeout=timeout) as resp:  # nosec - public observe-only API
            return json.loads(resp.read().decode("utf-8"))

    def _info_url(self) -> str:
        return f"{self.base_url.rstrip('/')}/info"


def _valid_outcome_meta(payload: Json) -> bool:
    return isinstance(payload, Mapping) and isinstance(payload.get("outcomes"), list)


def _valid_l2_book(payload: Json) -> bool:
    if not isinstance(payload, Mapping):
        return False
    levels = payload.get("levels")
    return isinstance(levels, list) and len(levels) >= 2 and all(isinstance(side, list) for side in levels[:2])


def _schema_miss(schema_key: str) -> HyperliquidInfoResult:
    return HyperliquidInfoResult(
        payload=None,
        degraded=True,
        schema_miss_counts={schema_key: 1},
        degradation_reasons=(f"schema_miss:{schema_key}",),
    )
