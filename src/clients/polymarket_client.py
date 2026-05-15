from __future__ import annotations

import json
import math
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.clients.polymarket_constraints import normalize_market_constraints

Json = dict[str, Any] | list[Any] | str | int | float | bool | None

_DEFAULT_GAMMA_PAGE_SIZE = 500


def _to_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(x) for x in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except json.JSONDecodeError:
            return []
    return []


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _first_non_empty(*values: Any) -> str:
    for value in values:
        normalized = _clean_text(value)
        if normalized:
            return normalized
    return ""


def _to_bool(value: Any, default: bool = False) -> bool:
    parsed, valid = _bool_with_validity(value, default=default)
    return parsed if valid else default


def _bool_with_validity(value: Any, default: bool = False) -> tuple[bool, bool]:
    if isinstance(value, bool):
        return value, True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return bool(value), True
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True, True
        if normalized in {"false", "0", "no", "n", "off"}:
            return False, True
        if normalized == "":
            return default, False
    if value is None:
        return default, False
    return default, False


def _non_negative_int(value: Any, default: int = 0) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, parsed)


def _clean_cursor(value: Any) -> str:
    return str(value or "").strip()


def _clob_price_side(side: str) -> str:
    normalized = str(side or "").strip().upper()
    if normalized not in {"BUY", "SELL"}:
        raise ValueError(f"Invalid CLOB side: {side!r}; expected BUY or SELL")
    return normalized


def _finite_float_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _first_numeric(payload: Any, *keys: str) -> float:
    if not isinstance(payload, dict):
        return 0.0
    for key in keys:
        value = payload.get(key)
        if isinstance(value, bool) or value is None or value == "":
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return 0.0


def _quote_batch_payload_to_map(payload: Any) -> dict[str, float]:
    rows: list[tuple[str, Any]] = []
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            payload = data
        else:
            for token_id, raw in payload.items():
                if isinstance(raw, dict):
                    rows.append((str(token_id), raw.get("price", raw.get("mid", raw.get("mid_price", raw.get("spread"))))))
                else:
                    rows.append((str(token_id), raw))
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, dict):
                continue
            token_id = _first_non_empty(
                item.get("token_id"),
                item.get("asset_id"),
                item.get("market"),
                item.get("tokenId"),
                item.get("assetId"),
            )
            if not token_id:
                continue
            rows.append((token_id, item.get("price", item.get("mid", item.get("mid_price", item.get("spread"))))))
    quotes: dict[str, float] = {}
    for token_id, raw in rows:
        value = _finite_float_or_none(raw)
        if value is not None:
            quotes[token_id] = value
    return quotes


def _first_numeric_field(payload: dict[str, Any], *keys: str) -> float:
    value, _valid = _first_numeric_field_with_validity(payload, *keys)
    return value


def _first_numeric_field_with_validity(payload: dict[str, Any], *keys: str) -> tuple[float, bool]:
    for key in keys:
        if key not in payload:
            continue
        parsed = _finite_float_or_none(payload.get(key))
        if parsed is not None:
            return parsed, True
    return 0.0, False


def _token_outcome_map(outcomes: list[str], outcome_prices: list[str], clob_token_ids: list[str]) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for idx, token_id in enumerate(clob_token_ids):
        token = _clean_text(token_id)
        if not token:
            continue
        price = None
        if idx < len(outcome_prices):
            price = _finite_float_or_none(outcome_prices[idx])
        mapping[token] = {
            "outcome": outcomes[idx] if idx < len(outcomes) else "",
            "outcome_index": idx,
            "outcome_price": price,
        }
    return mapping


def _positive_counts(counts: dict[str, int]) -> dict[str, int]:
    return {key: value for key, value in sorted(counts.items()) if value > 0}


def _has_duplicates(values: list[str]) -> bool:
    seen: set[str] = set()
    for value in values:
        token = _clean_text(value)
        if not token:
            continue
        if token in seen:
            return True
        seen.add(token)
    return False


def _critical_market_schema_misses(
    market: dict[str, Any],
    *,
    outcomes: list[str],
    outcome_prices: list[str],
    clob_token_ids: list[str],
    accepting_orders_valid: bool,
    liquidity_valid: bool,
    volume_24hr_valid: bool,
    volume_valid: bool,
    updated_at: str,
) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not clob_token_ids:
        counts["clob_token_ids"] = 1
    elif _has_duplicates(clob_token_ids):
        counts["duplicate_clob_token_ids"] = 1
    if not outcomes or (clob_token_ids and len(outcomes) != len(clob_token_ids)) or any(not _clean_text(value) for value in outcomes):
        counts["outcomes"] = 1
    if not outcome_prices or len(outcome_prices) != len(clob_token_ids) or any(
        _finite_float_or_none(value) is None for value in outcome_prices
    ):
        counts["outcome_prices"] = 1
    if not accepting_orders_valid:
        counts["accepting_orders"] = 1
    if not liquidity_valid:
        counts["liquidity"] = 1
    if not volume_24hr_valid:
        counts["volume_24hr"] = 1
    if not volume_valid:
        counts["volume"] = 1
    if not updated_at:
        counts["updated_at"] = 1
    return _positive_counts(counts)


def _extract_next_cursor(payload: Json) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("next_cursor", "nextCursor", "cursor"):
        cursor = _clean_cursor(payload.get(key))
        if cursor:
            return cursor
    pagination = payload.get("pagination")
    if isinstance(pagination, dict):
        for key in ("next_cursor", "nextCursor", "cursor"):
            cursor = _clean_cursor(pagination.get(key))
            if cursor:
                return cursor
    return ""


def _positive_int(value: Any, default: int) -> int:
    parsed = _non_negative_int(value, default=default)
    return parsed if parsed > 0 else default


@dataclass(slots=True)
class PolymarketClient:
    gamma_base: str = "https://gamma-api.polymarket.com"
    clob_base: str = "https://clob.polymarket.com"
    data_base: str = "https://data-api.polymarket.com"
    timeout_seconds: float = 5.0
    max_attempts: int = 3
    backoff_seconds: float = 0.05
    user_agent: str = "hermes-ai-screener/1.0"
    requester: Callable[[str, float], Json] | None = None

    def _http_get(self, url: str, timeout: float) -> Json:
        req = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": self.user_agent,
            },
            method="GET",
        )
        with urlopen(req, timeout=timeout) as resp:  # nosec - public GET API only
            return json.loads(resp.read().decode("utf-8"))

    def _http_post_json(self, url: str, payload: Any, timeout: float) -> Json:
        req = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": self.user_agent,
            },
            method="POST",
        )
        with urlopen(req, timeout=timeout) as resp:  # nosec - public POST API only
            return json.loads(resp.read().decode("utf-8"))

    def _request_json_with_method(self, url: str, *, method: str = "GET", payload: Any = None, timeout_budget: float | None = None) -> Json:
        budget = timeout_budget if timeout_budget is not None else self.timeout_seconds
        last: Exception | None = None
        started = time.monotonic()
        for attempt in range(self.max_attempts):
            elapsed = time.monotonic() - started
            remaining = budget - elapsed
            if remaining <= 0:
                raise TimeoutError("timeout budget exhausted") from last
            try:
                if method == "POST":
                    return self._http_post_json(url, payload, min(self.timeout_seconds, remaining))
                fn = self.requester or self._http_get
                return fn(url, min(self.timeout_seconds, remaining))
            except HTTPError as exc:
                last = exc
                if not (exc.code in {408, 429} or exc.code >= 500):
                    raise
            except (TimeoutError, socket.timeout, URLError) as exc:
                last = exc
            if attempt < self.max_attempts - 1:
                time.sleep(self.backoff_seconds * (2**attempt))
        if isinstance(last, Exception):
            raise last
        raise RuntimeError("request failed")

    def _request_json(self, url: str, timeout_budget: float | None = None) -> Json:
        return self._request_json_with_method(url, timeout_budget=timeout_budget)

    def parse_market(self, market: dict[str, Any]) -> dict[str, Any]:
        outcomes = _to_list(market.get("outcomes", market.get("outcome_names", [])))
        outcome_prices = _to_list(market.get("outcomePrices", market.get("outcome_prices", [])))
        clob_token_ids = _to_list(market.get("clobTokenIds", market.get("clob_token_ids", [])))
        events = market.get("events") if isinstance(market.get("events"), list) else []
        primary_event = next((row for row in events if isinstance(row, dict)), {})

        neg_risk_value = market.get("negRisk")
        if neg_risk_value is None:
            neg_risk_value = market.get("neg_risk")
        if neg_risk_value is None:
            neg_risk_value = primary_event.get("negRisk", primary_event.get("neg_risk"))

        neg_risk_augmented_value = market.get("negRiskAugmented")
        if neg_risk_augmented_value is None:
            neg_risk_augmented_value = market.get("neg_risk_augmented")
        if neg_risk_augmented_value is None:
            neg_risk_augmented_value = primary_event.get(
                "negRiskAugmented", primary_event.get("neg_risk_augmented")
            )

        updated_at = _first_non_empty(
            market.get("updatedAt"),
            market.get("updated_at"),
            primary_event.get("updatedAt"),
            primary_event.get("updated_at"),
        )
        accepting_orders, accepting_orders_valid = _bool_with_validity(
            market.get("acceptingOrders", market.get("accepting_orders")),
            default=True,
        )
        liquidity, liquidity_valid = _first_numeric_field_with_validity(
            market, "liquidity", "liquidity_num", "liquidityNum"
        )
        volume_24hr, volume_24hr_valid = _first_numeric_field_with_validity(
            market, "volume24hr", "volume_24hr", "volume24h", "volume_24h"
        )
        volume_raw = market.get("volume")
        volume = _finite_float_or_none(volume_raw) or 0.0
        volume_valid = "volume" in market and _finite_float_or_none(volume_raw) is not None
        schema_miss_counts = _critical_market_schema_misses(
            market,
            outcomes=outcomes,
            outcome_prices=outcome_prices,
            clob_token_ids=clob_token_ids,
            accepting_orders_valid=accepting_orders_valid,
            liquidity_valid=liquidity_valid,
            volume_24hr_valid=volume_24hr_valid,
            volume_valid=volume_valid,
            updated_at=updated_at,
        )

        return {
            "id": str(market.get("id", market.get("slug", ""))),
            "slug": str(market.get("slug", "")),
            "title": _first_non_empty(
                market.get("title"),
                market.get("name"),
                market.get("marketTitle"),
                market.get("market_title"),
                primary_event.get("title"),
                primary_event.get("name"),
            ),
            "question": str(market.get("question", "")),
            "rules_text": _first_non_empty(
                market.get("rules_text"),
                market.get("rules"),
                market.get("description"),
                market.get("descriptionMarkdown"),
                market.get("resolutionCriteria"),
                market.get("resolution_criteria"),
                primary_event.get("description"),
                primary_event.get("rules"),
                primary_event.get("descriptionMarkdown"),
                primary_event.get("resolutionCriteria"),
                primary_event.get("resolution_criteria"),
            ),
            "resolution_source": _first_non_empty(
                market.get("resolutionSource"),
                market.get("resolution_source"),
                market.get("resolutionSourceName"),
                primary_event.get("resolutionSource"),
                primary_event.get("resolution_source"),
                primary_event.get("resolutionSourceName"),
            ),
            "end_date": _first_non_empty(
                market.get("endDate"),
                market.get("end_date"),
                primary_event.get("endDate"),
                primary_event.get("end_date"),
            ),
            "event_id": _first_non_empty(
                market.get("eventId"),
                market.get("event_id"),
                primary_event.get("id"),
                primary_event.get("eventId"),
                primary_event.get("event_id"),
            ),
            "event_slug": _first_non_empty(
                market.get("eventSlug"),
                market.get("event_slug"),
                primary_event.get("slug"),
                primary_event.get("eventSlug"),
                primary_event.get("event_slug"),
            ),
            "event_title": _first_non_empty(
                market.get("eventTitle"),
                market.get("event_title"),
                primary_event.get("title"),
                primary_event.get("name"),
            ),
            "updated_at": updated_at,
            "neg_risk": _to_bool(neg_risk_value, default=False),
            "neg_risk_augmented": _to_bool(neg_risk_augmented_value, default=False),
            "active": _to_bool(market.get("active"), default=True),
            "closed": _to_bool(market.get("closed"), default=False),
            "archived": _to_bool(market.get("archived"), default=False),
            "enable_order_book": _to_bool(
                market.get("enableOrderBook", market.get("enable_order_book")),
                default=True,
            ),
            "accepting_orders": accepting_orders,
            "fees_enabled": _to_bool(
                market.get("feesEnabled", market.get("fees_enabled")),
                default=False,
            ),
            "liquidity": liquidity,
            "volume_24hr": volume_24hr,
            "open_interest": _first_numeric_field(market, "openInterest", "open_interest"),
            "condition_id": str(market.get("conditionId", market.get("condition_id", ""))),
            "outcomes": outcomes,
            "outcome_prices": outcome_prices,
            "clob_token_ids": clob_token_ids,
            "token_outcome_map": _token_outcome_map(outcomes, outcome_prices, clob_token_ids),
            "volume": volume,
            "schema_miss_counts": schema_miss_counts,
        }

    def _extract_items(self, payload: Json, preferred_keys: tuple[str, ...]) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        if isinstance(payload, dict):
            for key in preferred_keys:
                val = payload.get(key)
                if isinstance(val, list):
                    return [x for x in val if isinstance(x, dict)]
                if isinstance(val, dict):
                    nested = self._extract_items(val, preferred_keys)
                    if nested:
                        return nested
            for val in payload.values():
                if isinstance(val, dict):
                    nested = self._extract_items(val, preferred_keys)
                    if nested:
                        return nested
                elif isinstance(val, list):
                    only_dicts = [x for x in val if isinstance(x, dict)]
                    if only_dicts:
                        return only_dicts
        return []

    def get_markets(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit, "active": "true", "closed": "false"}
        normalized_offset = _non_negative_int(offset)
        if normalized_offset > 0:
            params["offset"] = normalized_offset
        url = f"{self.gamma_base}/markets?{urlencode(params)}"
        raw = self._request_json(url)
        return [self.parse_market(m) for m in self._extract_items(raw, ("markets", "data", "items"))]

    def get_events(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit, "active": "true", "closed": "false"}
        normalized_offset = _non_negative_int(offset)
        if normalized_offset > 0:
            params["offset"] = normalized_offset
        url = f"{self.gamma_base}/events?{urlencode(params)}"
        raw = self._request_json(url)
        return self._extract_items(raw, ("events", "data", "items"))

    def get_recent_events(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "limit": limit,
            "active": "true",
            "closed": "false",
            "order": "startDate",
            "ascending": "false",
        }
        normalized_offset = _non_negative_int(offset)
        if normalized_offset > 0:
            params["offset"] = normalized_offset
        url = f"{self.gamma_base}/events?{urlencode(params)}"
        raw = self._request_json(url)
        return self._extract_items(raw, ("events", "data", "items"))

    def get_markets_keyset(self, limit: int = 50, cursor: str | None = None) -> tuple[list[dict[str, Any]], str]:
        params: dict[str, Any] = {
            "limit": limit,
            "active": "true",
            "closed": "false",
            "order": "updatedAt",
            "ascending": "false",
        }
        normalized_cursor = _clean_cursor(cursor)
        if normalized_cursor:
            params["after_cursor"] = normalized_cursor
        payload = self._request_json(f"{self.gamma_base}/markets/keyset?{urlencode(params)}")
        return (
            [self.parse_market(m) for m in self._extract_items(payload, ("markets", "data", "items"))],
            _extract_next_cursor(payload),
        )

    def get_events_keyset(self, limit: int = 50, cursor: str | None = None) -> tuple[list[dict[str, Any]], str]:
        params: dict[str, Any] = {
            "limit": limit,
            "active": "true",
            "closed": "false",
            "order": "updatedAt",
            "ascending": "false",
        }
        normalized_cursor = _clean_cursor(cursor)
        if normalized_cursor:
            params["after_cursor"] = normalized_cursor
        payload = self._request_json(f"{self.gamma_base}/events/keyset?{urlencode(params)}")
        return self._extract_items(payload, ("events", "data", "items")), _extract_next_cursor(payload)

    def _get_gamma_paginated(
        self,
        *,
        limit: int,
        page_size: int,
        max_pages: int | None,
        fetch_page: Callable[[int, int], list[dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        target = _non_negative_int(limit)
        if target <= 0:
            return []

        size = _positive_int(page_size, _DEFAULT_GAMMA_PAGE_SIZE)
        page_cap: int | None = None
        if max_pages is not None:
            page_cap = _non_negative_int(max_pages)
            if page_cap <= 0:
                return []

        rows: list[dict[str, Any]] = []
        pages_fetched = 0
        while len(rows) < target:
            if page_cap is not None and pages_fetched >= page_cap:
                break
            offset = pages_fetched * size
            page_limit = min(size, target - len(rows))
            page = fetch_page(page_limit, offset)
            if not page:
                break
            rows.extend(page[:page_limit])
            pages_fetched += 1
            if len(page) < page_limit:
                break
        return rows[:target]

    def get_markets_paginated(
        self,
        limit: int,
        page_size: int = _DEFAULT_GAMMA_PAGE_SIZE,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        return self._get_gamma_paginated(
            limit=limit,
            page_size=page_size,
            max_pages=max_pages,
            fetch_page=lambda page_limit, offset: self.get_markets(limit=page_limit, offset=offset),
        )

    def get_events_paginated(
        self,
        limit: int,
        page_size: int = _DEFAULT_GAMMA_PAGE_SIZE,
        max_pages: int | None = None,
    ) -> list[dict[str, Any]]:
        return self._get_gamma_paginated(
            limit=limit,
            page_size=page_size,
            max_pages=max_pages,
            fetch_page=lambda page_limit, offset: self.get_events(limit=page_limit, offset=offset),
        )

    def _batch_quote_map(self, endpoint: str, token_ids: list[str], *, side: str | None = None) -> dict[str, float]:
        tokens = [str(token_id).strip() for token_id in token_ids if str(token_id).strip()]
        if not tokens:
            return {}
        payload_rows = [{"token_id": token_id} for token_id in tokens]
        if side is not None:
            clob_side = _clob_price_side(side)
            payload_rows = [{"token_id": token_id, "side": clob_side} for token_id in tokens]
        payload = self._request_json_with_method(f"{self.clob_base}/{endpoint}", method="POST", payload=payload_rows)
        return _quote_batch_payload_to_map(payload)

    def get_midpoints(self, token_ids: list[str]) -> dict[str, float]:
        return self._batch_quote_map("midpoints", token_ids)

    def get_prices(self, token_ids: list[str], side: str = "BUY") -> dict[str, float]:
        return self._batch_quote_map("prices", token_ids, side=side)

    def get_spreads(self, token_ids: list[str]) -> dict[str, float]:
        return self._batch_quote_map("spreads", token_ids)

    def get_book(self, token_id: str) -> dict[str, Any]:
        return dict(self._request_json(f"{self.clob_base}/book?{urlencode({'token_id': token_id})}"))

    def get_price_history(
        self,
        token_id: str,
        *,
        interval: str | None = None,
        fidelity: int | None = None,
        start_ts: int | None = None,
        end_ts: int | None = None,
    ) -> list[dict[str, Any]]:
        token = _clean_text(token_id)
        if not token:
            return []
        params: dict[str, Any] = {"market": token}
        if interval:
            params["interval"] = interval
        if fidelity is not None:
            params["fidelity"] = fidelity
        if start_ts is not None:
            params["startTs"] = start_ts
        if end_ts is not None:
            params["endTs"] = end_ts
        payload = self._request_json(f"{self.clob_base}/prices-history?{urlencode(params)}")
        return self._extract_items(payload, ("history", "prices", "data", "items"))

    def get_clob_market_info(self, condition_id: str) -> dict[str, Any]:
        condition = str(condition_id or "").strip()
        if not condition:
            return {}
        try:
            payload = self._request_json(f"{self.clob_base}/clob-markets/{condition}")
        except HTTPError as exc:
            if exc.code not in {404, 410}:
                raise
            payload = self._request_json(f"{self.clob_base}/markets/{condition}")
        if isinstance(payload, dict):
            market_info = dict(payload)
        elif isinstance(payload, list):
            market_info = next((dict(row) for row in payload if isinstance(row, dict)), {})
        else:
            market_info = {}
        market_info.update(normalize_market_constraints(market_info))
        return market_info

    def get_midpoint(self, token_id: str) -> float:
        payload = self._request_json(f"{self.clob_base}/midpoint?{urlencode({'token_id': token_id})}")
        return _first_numeric(payload, "mid_price", "mid")

    def get_price(self, token_id: str, side: str = "BUY") -> float:
        clob_side = _clob_price_side(side)
        payload = self._request_json(f"{self.clob_base}/price?{urlencode({'token_id': token_id, 'side': clob_side})}")
        return _first_numeric(payload, "price")

    def get_spread(self, token_id: str) -> float:
        payload = self._request_json(f"{self.clob_base}/spread?{urlencode({'token_id': token_id})}")
        return _first_numeric(payload, "spread")

    def get_trades(self, condition_id: str, limit: int = 50) -> list[dict[str, Any]]:
        url = f"{self.data_base}/trades?{urlencode({'market': condition_id, 'limit': limit})}"
        payload = self._request_json(url)
        return self._extract_items(payload, ("trades", "data", "items"))
