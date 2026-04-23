from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from src.clients.polymarket_client import PolymarketClient


@dataclass(slots=True)
class PolymarketIngestor:
    client: PolymarketClient

    def _safe_call(self, fn, default):
        try:
            return fn()
        except Exception:
            return default

    def discover_markets(self, limit: int = 50) -> list[dict[str, Any]]:
        discovered: dict[str, dict[str, Any]] = {}
        for market in self.client.get_markets(limit=limit):
            key = str(market.get("id") or market.get("slug") or "")
            if key:
                discovered[key] = market
        for event in self.client.get_events(limit=limit):
            for raw in event.get("markets", []) if isinstance(event.get("markets"), list) else []:
                if not isinstance(raw, dict):
                    continue
                market = self.client.parse_market(raw)
                key = str(market.get("id") or market.get("slug") or "")
                if key and key not in discovered:
                    discovered[key] = market
        return list(discovered.values())

    def collect_market_bundle(self, market: dict[str, Any]) -> dict[str, Any]:
        raw_tokens = market.get("clob_token_ids", [])
        tokens: list[str] = []
        for raw in raw_tokens if isinstance(raw_tokens, list) else []:
            token_id = str(raw).strip()
            if token_id and token_id not in tokens:
                tokens.append(token_id)

        condition_id = str(market.get("condition_id", ""))
        trades = self._safe_call(lambda: self.client.get_trades(condition_id, limit=50), []) if condition_id else []
        market_info = (
            self._safe_call(lambda: self.client.get_clob_market_info(condition_id), {})
            if condition_id
            else {}
        )
        if not isinstance(market_info, dict):
            market_info = {}

        token_data: dict[str, dict[str, Any]] = {}
        for token_id in tokens:
            book = self._safe_call(lambda: self.client.get_book(token_id), None)
            if not isinstance(book, dict):
                continue

            midpoint = self._safe_call(lambda: self.client.get_midpoint(token_id), 0.0)
            price = self._safe_call(lambda: self.client.get_price(token_id, side="buy"), 0.0)
            spread = self._safe_call(lambda: self.client.get_spread(token_id), 0.0)

            token_data[token_id] = {
                "book": book,
                "market_info": market_info,
                "midpoint": float(midpoint),
                "price": float(price),
                "spread": float(spread),
                "trades": trades if isinstance(trades, list) else [],
            }

        primary_token_id = ""
        first = None
        if tokens:
            for token_id in tokens:
                if token_id in token_data:
                    primary_token_id = token_id
                    first = token_data[token_id]
                    break
        if first is None and token_data:
            primary_token_id, first = next(iter(token_data.items()))

        snapshot_ts = str(market.get("updated_at", "") or "").strip()
        if not snapshot_ts:
            snapshot_ts = dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

        return {
            "market": market,
            "market_info": market_info,
            "snapshot_ts": snapshot_ts,
            "token_id": primary_token_id,
            "token_data": token_data,
            "book": first["book"] if first else {},
            "midpoint": first["midpoint"] if first else 0.0,
            "price": first["price"] if first else 0.0,
            "spread": first["spread"] if first else 0.0,
            "trades": first["trades"] if first else [],
        }

    def ingest(self, limit: int = 50) -> list[dict[str, Any]]:
        bundles: list[dict[str, Any]] = []
        for market in self.discover_markets(limit=limit):
            try:
                bundle = self.collect_market_bundle(market)
            except Exception:
                continue
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                continue
            bundles.append(bundle)
        return bundles
