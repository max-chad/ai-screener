from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from typing import Any

from src.clients.polymarket_client import PolymarketClient


@dataclass(slots=True, frozen=True)
class MarketDiscoveryReport:
    markets: list[dict[str, Any]]
    discovery_markets_primary_count: int
    discovery_markets_event_count: int
    discovery_discovered_total: int
    source_by_market_id: dict[str, str]


@dataclass(slots=True, frozen=True)
class IngestReport:
    bundles: list[dict[str, Any]]
    discovery_markets_primary_count: int
    discovery_markets_event_count: int
    discovery_discovered_total: int
    discovery_usable_bundle_total: int
    discovery_drop_reason_counts: dict[str, int]
    source_by_market_id: dict[str, str]


def _market_key(market: dict[str, Any]) -> str:
    return str(market.get("id") or market.get("slug") or "").strip()


def _usable_token_ids(market: dict[str, Any]) -> list[str]:
    raw_tokens = market.get("clob_token_ids", [])
    tokens: list[str] = []
    for raw in raw_tokens if isinstance(raw_tokens, list) else []:
        token_id = str(raw).strip()
        if token_id and token_id not in tokens:
            tokens.append(token_id)
    return tokens


@dataclass(slots=True)
class PolymarketIngestor:
    client: PolymarketClient

    def _safe_call(self, fn, default):
        try:
            return fn()
        except Exception:
            return default

    def discover_markets(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.discover_markets_with_report(limit=limit).markets

    def discover_markets_with_report(self, limit: int = 50) -> MarketDiscoveryReport:
        discovered: dict[str, dict[str, Any]] = {}
        source_by_market_id: dict[str, str] = {}
        primary_count = 0
        event_count = 0
        for market in self.client.get_markets(limit=limit):
            key = _market_key(market)
            if key:
                if key not in discovered:
                    primary_count += 1
                discovered[key] = market
                source_by_market_id[key] = "primary"
        for event in self.client.get_events(limit=limit):
            for raw in event.get("markets", []) if isinstance(event.get("markets"), list) else []:
                if not isinstance(raw, dict):
                    continue
                market = self.client.parse_market(raw)
                key = _market_key(market)
                if key and key not in discovered:
                    discovered[key] = market
                    source_by_market_id[key] = "event"
                    event_count += 1
        markets = list(discovered.values())
        return MarketDiscoveryReport(
            markets=markets,
            discovery_markets_primary_count=primary_count,
            discovery_markets_event_count=event_count,
            discovery_discovered_total=len(markets),
            source_by_market_id=source_by_market_id,
        )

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
        return self.ingest_with_report(limit=limit).bundles

    def ingest_with_report(self, limit: int = 50) -> IngestReport:
        discovery = self._discovery_report_for_ingest(limit=limit)
        bundles: list[dict[str, Any]] = []
        drop_reason_counts: Counter[str] = Counter()
        for market in discovery.markets:
            if not _usable_token_ids(market):
                drop_reason_counts["no_clob_token_ids"] += 1
                continue
            try:
                bundle = self.collect_market_bundle(market)
            except Exception:
                drop_reason_counts["bundle_collection_error"] += 1
                continue
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                drop_reason_counts["no_usable_book"] += 1
                continue
            bundles.append(bundle)
        return IngestReport(
            bundles=bundles,
            discovery_markets_primary_count=discovery.discovery_markets_primary_count,
            discovery_markets_event_count=discovery.discovery_markets_event_count,
            discovery_discovered_total=discovery.discovery_discovered_total,
            discovery_usable_bundle_total=len(bundles),
            discovery_drop_reason_counts={
                reason: drop_reason_counts[reason] for reason in sorted(drop_reason_counts)
            },
            source_by_market_id=dict(discovery.source_by_market_id),
        )

    def _discovery_report_for_ingest(self, limit: int) -> MarketDiscoveryReport:
        if (
            type(self).discover_markets_with_report is PolymarketIngestor.discover_markets_with_report
            and type(self).discover_markets is not PolymarketIngestor.discover_markets
        ):
            markets = self.discover_markets(limit=limit)
            source_by_market_id = {_market_key(market): "unknown" for market in markets if _market_key(market)}
            return MarketDiscoveryReport(
                markets=markets,
                discovery_markets_primary_count=0,
                discovery_markets_event_count=0,
                discovery_discovered_total=len(markets),
                source_by_market_id=source_by_market_id,
            )
        return self.discover_markets_with_report(limit=limit)
