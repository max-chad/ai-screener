from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

Json = dict[str, Any] | list[Any] | str | int | float | bool | None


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


def _first_text(*values: Any) -> str:
    for value in values:
        text = _clean_text(value)
        if text:
            return text
    return ""


def _to_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off", ""}:
            return False
    return default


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

    def _request_json(self, url: str, timeout_budget: float | None = None) -> Json:
        budget = timeout_budget if timeout_budget is not None else self.timeout_seconds
        last: Exception | None = None
        started = time.monotonic()
        for attempt in range(self.max_attempts):
            elapsed = time.monotonic() - started
            remaining = budget - elapsed
            if remaining <= 0:
                raise TimeoutError("timeout budget exhausted") from last
            try:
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

    def parse_market(self, market: dict[str, Any]) -> dict[str, Any]:
        outcomes = _to_list(market.get("outcomes", market.get("outcome_names", [])))
        outcome_prices = _to_list(market.get("outcomePrices", market.get("outcome_prices", [])))
        clob_token_ids = _to_list(market.get("clobTokenIds", market.get("clob_token_ids", [])))
        events = market.get("events") if isinstance(market.get("events"), list) else []
        primary_event = next((row for row in events if isinstance(row, dict)), {})
        description = _first_text(market.get("description"), market.get("rules"))
        event_description = _first_text(primary_event.get("description"), primary_event.get("rules"))
        return {
            "id": str(market.get("id", market.get("slug", ""))),
            "slug": str(market.get("slug", "")),
            "question": str(market.get("question", "")),
            "condition_id": str(market.get("conditionId", market.get("condition_id", ""))),
            "outcomes": outcomes,
            "outcome_prices": outcome_prices,
            "clob_token_ids": clob_token_ids,
            "volume": float(market.get("volume", 0.0) or 0.0),
            "rules_text": description or event_description,
            "resolution_source": _first_text(
                market.get("resolutionSource"),
                market.get("resolution_source"),
                primary_event.get("resolutionSource"),
                primary_event.get("resolution_source"),
            ),
            "end_date": _first_text(
                market.get("endDate"),
                market.get("end_date"),
                primary_event.get("endDate"),
                primary_event.get("end_date"),
            ),
            "event_id": _clean_text(primary_event.get("id")),
            "event_slug": _clean_text(primary_event.get("slug")),
            "event_title": _clean_text(primary_event.get("title")),
            "neg_risk": _to_bool(market.get("negRisk", primary_event.get("negRisk", False))),
            "neg_risk_augmented": _to_bool(
                market.get("negRiskAugmented", primary_event.get("negRiskAugmented", False))
            ),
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

    def get_markets(self, limit: int = 50) -> list[dict[str, Any]]:
        url = f"{self.gamma_base}/markets?{urlencode({'limit': limit, 'active': 'true', 'closed': 'false'})}"
        raw = self._request_json(url)
        return [self.parse_market(m) for m in self._extract_items(raw, ("markets", "data", "items"))]

    def get_events(self, limit: int = 50) -> list[dict[str, Any]]:
        url = f"{self.gamma_base}/events?{urlencode({'limit': limit, 'active': 'true', 'closed': 'false'})}"
        raw = self._request_json(url)
        return self._extract_items(raw, ("events", "data", "items"))

    def get_book(self, token_id: str) -> dict[str, Any]:
        return dict(self._request_json(f"{self.clob_base}/book?{urlencode({'token_id': token_id})}"))

    def get_midpoint(self, token_id: str) -> float:
        payload = self._request_json(f"{self.clob_base}/midpoint?{urlencode({'token_id': token_id})}")
        return float((payload or {}).get("mid", 0.0))

    def get_price(self, token_id: str, side: str = "buy") -> float:
        payload = self._request_json(f"{self.clob_base}/price?{urlencode({'token_id': token_id, 'side': side})}")
        return float((payload or {}).get("price", 0.0))

    def get_spread(self, token_id: str) -> float:
        payload = self._request_json(f"{self.clob_base}/spread?{urlencode({'token_id': token_id})}")
        return float((payload or {}).get("spread", 0.0))

    def get_trades(self, condition_id: str, limit: int = 50) -> list[dict[str, Any]]:
        url = f"{self.data_base}/trades?{urlencode({'market': condition_id, 'limit': limit})}"
        payload = self._request_json(url)
        return self._extract_items(payload, ("trades", "data", "items"))
