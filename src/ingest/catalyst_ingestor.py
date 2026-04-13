from __future__ import annotations

import datetime as dt
import email.utils
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

from src.clients.news_client import NewsClient
from src.connectors.base import CatalystConnector, CatalystEvent


def _normalize_timestamp_utc(raw: str) -> str | None:
    if not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        try:
            parsed = email.utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc).isoformat()


@dataclass(slots=True)
class RSSConnector:
    source: str
    url: str
    client: NewsClient

    def fetch(self) -> list[CatalystEvent]:
        text, latency_ms = self.client.get_text(self.url)
        root = ET.fromstring(text)
        events: list[CatalystEvent] = []
        for item in root.findall(".//item"):
            try:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                ts = _normalize_timestamp_utc((item.findtext("pubDate") or "").strip())
                if title and ts:
                    events.append(CatalystEvent(self.source, title, link, ts, latency_ms))
            except Exception:
                continue
        return events


@dataclass(slots=True)
class HttpEndpointConnector:
    source: str
    url: str
    client: NewsClient
    items_field: str = "items"
    title_field: str = "title"
    url_field: str = "url"
    timestamp_field: str = "timestamp"

    def fetch(self) -> list[CatalystEvent]:
        payload, latency_ms = self.client.get_json(self.url)
        items = payload.get(self.items_field, []) if isinstance(payload, dict) else payload
        events: list[CatalystEvent] = []
        if not isinstance(items, list):
            return events
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                title = str(item.get(self.title_field, "")).strip()
                link = str(item.get(self.url_field, "")).strip()
                ts = _normalize_timestamp_utc(str(item.get(self.timestamp_field, "")).strip())
                if title and ts:
                    events.append(CatalystEvent(self.source, title, link, ts, latency_ms))
            except Exception:
                continue
        return events


@dataclass(slots=True)
class CatalystIngestor:
    connectors: list[CatalystConnector]

    def ingest(self) -> list[CatalystEvent]:
        out: list[CatalystEvent] = []
        for connector in self.connectors:
            try:
                out.extend(connector.fetch())
            except Exception:
                continue
        return out
