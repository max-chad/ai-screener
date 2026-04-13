from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.clients.polymarket_client import PolymarketClient


@dataclass(slots=True)
class PolymarketIngestor:
    client: PolymarketClient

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
        tokens = market.get("clob_token_ids", [])
        condition_id = str(market.get("condition_id", ""))
        token_data: dict[str, dict[str, Any]] = {}
        for token_id in tokens:
            token_data[str(token_id)] = {
                "book": self.client.get_book(str(token_id)),
                "midpoint": self.client.get_midpoint(str(token_id)),
                "price": self.client.get_price(str(token_id), side="buy"),
                "spread": self.client.get_spread(str(token_id)),
                "trades": self.client.get_trades(condition_id, limit=50),
            }
        first = token_data.get(str(tokens[0])) if tokens else None
        return {
            "market": market,
            "token_data": token_data,
            "book": first["book"] if first else {},
            "midpoint": first["midpoint"] if first else 0.0,
            "price": first["price"] if first else 0.0,
            "spread": first["spread"] if first else 0.0,
            "trades": first["trades"] if first else [],
        }

    def ingest(self, limit: int = 50) -> list[dict[str, Any]]:
        return [self.collect_market_bundle(m) for m in self.discover_markets(limit=limit)]
