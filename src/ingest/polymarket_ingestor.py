from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from src.clients.polymarket_client import PolymarketClient

_DISCOVERY_SOURCE_BUDGET_MULTIPLIER = 3


@dataclass(slots=True, frozen=True)
class MarketDiscoveryReport:
    markets: list[dict[str, Any]]
    discovery_markets_primary_count: int
    discovery_markets_event_count: int
    discovery_discovered_total: int
    source_by_market_id: dict[str, str]
    discovery_usable_bundle_target: int = 0
    discovery_candidate_budget: int = 0
    discovery_candidate_rows_seen: int = 0
    discovery_duplicate_market_count: int = 0
    discovery_book_probe_attempts: int = 0
    discovery_usable_bundle_shortfall: int = 0
    discovery_budget_exhausted: bool = False
    discovery_exhaustion_reason_counts: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class IngestReport:
    bundles: list[dict[str, Any]]
    discovery_markets_primary_count: int
    discovery_markets_event_count: int
    discovery_discovered_total: int
    discovery_usable_bundle_total: int
    discovery_drop_reason_counts: dict[str, int]
    source_by_market_id: dict[str, str]
    discovery_usable_bundle_target: int = 0
    discovery_candidate_budget: int = 0
    discovery_candidate_rows_seen: int = 0
    discovery_duplicate_market_count: int = 0
    discovery_book_probe_attempts: int = 0
    discovery_usable_bundle_shortfall: int = 0
    discovery_budget_exhausted: bool = False
    discovery_exhaustion_reason_counts: dict[str, int] = field(default_factory=dict)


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


def _usable_target(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return 0
    return max(0, value)


def _source_candidate_budget(target: int) -> int:
    if target <= 0:
        return 0
    return target * _DISCOVERY_SOURCE_BUDGET_MULTIPLIER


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
        source_limit = _usable_target(limit)
        discovered: dict[str, dict[str, Any]] = {}
        source_by_market_id: dict[str, str] = {}
        primary_count = 0
        event_count = 0
        duplicate_count = 0
        candidate_rows_seen = 0

        for market in self.client.get_markets(limit=source_limit):
            candidate_rows_seen += 1
            key = _market_key(market)
            if not key:
                continue
            if key not in discovered:
                primary_count += 1
                discovered[key] = market
                source_by_market_id[key] = "primary"
            else:
                duplicate_count += 1

        for event in self.client.get_events(limit=source_limit):
            for raw in event.get("markets", []) if isinstance(event.get("markets"), list) else []:
                if not isinstance(raw, dict):
                    continue
                candidate_rows_seen += 1
                market = self.client.parse_market(raw)
                key = _market_key(market)
                if key and key not in discovered:
                    discovered[key] = market
                    source_by_market_id[key] = "event"
                    event_count += 1
                elif key:
                    duplicate_count += 1

        markets = list(discovered.values())
        return MarketDiscoveryReport(
            markets=markets,
            discovery_markets_primary_count=primary_count,
            discovery_markets_event_count=event_count,
            discovery_discovered_total=len(markets),
            source_by_market_id=source_by_market_id,
            discovery_candidate_rows_seen=candidate_rows_seen,
            discovery_duplicate_market_count=duplicate_count,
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
        if self._should_use_legacy_discovery_for_ingest():
            discovery = self._discovery_report_for_ingest(limit=limit)
            return self._collect_ingest_report_from_discovery(discovery=discovery, limit=limit)
        return self._ingest_usable_target(limit=limit)

    def _ingest_usable_target(self, limit: int) -> IngestReport:
        target = _usable_target(limit)
        source_budget = _source_candidate_budget(target)
        candidate_budget = source_budget * 2
        if target <= 0:
            return IngestReport(
                bundles=[],
                discovery_markets_primary_count=0,
                discovery_markets_event_count=0,
                discovery_discovered_total=0,
                discovery_usable_bundle_total=0,
                discovery_drop_reason_counts={},
                source_by_market_id={},
                discovery_usable_bundle_target=target,
                discovery_candidate_budget=0,
            )

        discovered: dict[str, dict[str, Any]] = {}
        source_by_market_id: dict[str, str] = {}
        bundles: list[dict[str, Any]] = []
        drop_reason_counts: Counter[str] = Counter()
        primary_count = 0
        event_count = 0
        duplicate_count = 0
        candidate_rows_seen = 0
        book_probe_attempts = 0

        def consider_market(market: dict[str, Any], source: str) -> bool:
            nonlocal primary_count
            nonlocal event_count
            nonlocal duplicate_count
            nonlocal candidate_rows_seen
            nonlocal book_probe_attempts

            if len(bundles) >= target or candidate_rows_seen >= candidate_budget:
                return False
            candidate_rows_seen += 1
            key = _market_key(market)
            if not key:
                return True
            if key in discovered:
                duplicate_count += 1
                return True

            discovered[key] = market
            source_by_market_id[key] = source
            if source == "primary":
                primary_count += 1
            else:
                event_count += 1

            if not _usable_token_ids(market):
                drop_reason_counts["no_clob_token_ids"] += 1
                return True

            book_probe_attempts += 1
            try:
                bundle = self.collect_market_bundle(market)
            except Exception:
                drop_reason_counts["bundle_collection_error"] += 1
                return True
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                drop_reason_counts["no_usable_book"] += 1
                return True
            bundles.append(bundle)
            return len(bundles) < target

        for market in self._safe_call(lambda: self.client.get_markets(limit=source_budget), []):
            if not consider_market(market, "primary"):
                break

        events_called = False
        if len(bundles) < target and candidate_rows_seen < candidate_budget:
            events_called = True
            stop_events = False
            for event in self._safe_call(lambda: self.client.get_events(limit=source_budget), []):
                event_markets = event.get("markets", []) if isinstance(event.get("markets"), list) else []
                for raw in event_markets:
                    if not isinstance(raw, dict):
                        continue
                    market = self.client.parse_market(raw)
                    if not consider_market(market, "event"):
                        stop_events = True
                        break
                if stop_events or len(bundles) >= target or candidate_rows_seen >= candidate_budget:
                    break

        return self._finalize_ingest_report(
            bundles=bundles,
            target=target,
            candidate_budget=candidate_budget,
            candidate_rows_seen=candidate_rows_seen,
            primary_count=primary_count,
            event_count=event_count,
            discovered_total=len(source_by_market_id),
            duplicate_count=duplicate_count,
            book_probe_attempts=book_probe_attempts,
            drop_reason_counts=drop_reason_counts,
            source_by_market_id=source_by_market_id,
            events_called=events_called,
        )

    def _collect_ingest_report_from_discovery(
        self,
        *,
        discovery: MarketDiscoveryReport,
        limit: int,
    ) -> IngestReport:
        target = _usable_target(limit)
        bundles: list[dict[str, Any]] = []
        drop_reason_counts: Counter[str] = Counter()
        book_probe_attempts = 0
        candidate_rows_seen = 0
        for market in discovery.markets:
            if len(bundles) >= target:
                break
            candidate_rows_seen += 1
            if not _usable_token_ids(market):
                drop_reason_counts["no_clob_token_ids"] += 1
                continue
            book_probe_attempts += 1
            try:
                bundle = self.collect_market_bundle(market)
            except Exception:
                drop_reason_counts["bundle_collection_error"] += 1
                continue
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                drop_reason_counts["no_usable_book"] += 1
                continue
            bundles.append(bundle)
        return self._finalize_ingest_report(
            bundles=bundles,
            target=target,
            candidate_budget=getattr(discovery, "discovery_candidate_budget", len(discovery.markets)),
            candidate_rows_seen=candidate_rows_seen,
            primary_count=discovery.discovery_markets_primary_count,
            event_count=discovery.discovery_markets_event_count,
            discovered_total=discovery.discovery_discovered_total,
            duplicate_count=getattr(discovery, "discovery_duplicate_market_count", 0),
            book_probe_attempts=book_probe_attempts,
            drop_reason_counts=drop_reason_counts,
            source_by_market_id=dict(discovery.source_by_market_id),
            events_called=discovery.discovery_markets_event_count > 0,
        )

    def _finalize_ingest_report(
        self,
        *,
        bundles: list[dict[str, Any]],
        target: int,
        candidate_budget: int,
        candidate_rows_seen: int,
        primary_count: int,
        event_count: int,
        discovered_total: int,
        duplicate_count: int,
        book_probe_attempts: int,
        drop_reason_counts: Counter[str],
        source_by_market_id: dict[str, str],
        events_called: bool,
    ) -> IngestReport:
        shortfall = max(0, target - len(bundles))
        budget_exhausted = bool(shortfall and candidate_budget > 0 and candidate_rows_seen >= candidate_budget)
        exhaustion_reason_counts: Counter[str] = Counter()
        if shortfall:
            if budget_exhausted:
                exhaustion_reason_counts["candidate_budget_exhausted"] += 1
            elif events_called:
                exhaustion_reason_counts["event_candidates_exhausted"] += 1
            else:
                exhaustion_reason_counts["primary_candidates_exhausted"] += 1
        return IngestReport(
            bundles=bundles,
            discovery_markets_primary_count=primary_count,
            discovery_markets_event_count=event_count,
            discovery_discovered_total=discovered_total,
            discovery_usable_bundle_total=len(bundles),
            discovery_drop_reason_counts={
                reason: drop_reason_counts[reason] for reason in sorted(drop_reason_counts)
            },
            source_by_market_id=dict(source_by_market_id),
            discovery_usable_bundle_target=target,
            discovery_candidate_budget=candidate_budget,
            discovery_candidate_rows_seen=candidate_rows_seen,
            discovery_duplicate_market_count=duplicate_count,
            discovery_book_probe_attempts=book_probe_attempts,
            discovery_usable_bundle_shortfall=shortfall,
            discovery_budget_exhausted=budget_exhausted,
            discovery_exhaustion_reason_counts={
                reason: exhaustion_reason_counts[reason] for reason in sorted(exhaustion_reason_counts)
            },
        )

    def _should_use_legacy_discovery_for_ingest(self) -> bool:
        return type(self).discover_markets_with_report is not PolymarketIngestor.discover_markets_with_report or (
            type(self).discover_markets is not PolymarketIngestor.discover_markets
        )

    def _discovery_report_for_ingest(self, limit: int) -> MarketDiscoveryReport:
        if type(self).discover_markets_with_report is not PolymarketIngestor.discover_markets_with_report:
            return self.discover_markets_with_report(limit=limit)
        if type(self).discover_markets is not PolymarketIngestor.discover_markets:
            markets = self.discover_markets(limit=limit)
            source_by_market_id = {_market_key(market): "unknown" for market in markets if _market_key(market)}
            return MarketDiscoveryReport(
                markets=markets,
                discovery_markets_primary_count=0,
                discovery_markets_event_count=0,
                discovery_discovered_total=len(markets),
                source_by_market_id=source_by_market_id,
                discovery_usable_bundle_target=_usable_target(limit),
                discovery_candidate_budget=len(markets),
                discovery_candidate_rows_seen=len(markets),
            )
        return self.discover_markets_with_report(limit=limit)
