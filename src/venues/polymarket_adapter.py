from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping
from typing import Any

from src.clients.polymarket_constraints import probability_book_payload_block_reason
from src.venues.models import NormalizedOrderBook, NormalizedOutcomeMarket, OutcomeContractKey


def polymarket_bundle_to_outcome_markets(bundle: Mapping[str, Any]) -> list[NormalizedOutcomeMarket]:
    """Normalize a Polymarket ingest bundle into advisory venue outcome rows.

    This adapter is deliberately reporting/observe-only: it preserves Polymarket
    identity, settlement-source text, and executable book evidence but does not
    create trading signals or touch runtime policy.
    """

    market = bundle.get("market")
    token_data = bundle.get("token_data")
    if not isinstance(market, Mapping) or not isinstance(token_data, Mapping):
        return []

    token_ids = _token_ids(market, token_data)
    duplicate_token_blocker = _duplicate_clob_token_ids(market)
    rows: list[NormalizedOutcomeMarket] = []
    for token_id in token_ids:
        data = token_data.get(token_id)
        data_map = data if isinstance(data, Mapping) else {}
        book_payload = data_map.get("book")
        book, quote_block_reason = _book_from_payload(
            book_payload,
            token_id=token_id,
            snapshot_ts_ms=_snapshot_ts_ms(bundle),
        )
        if duplicate_token_blocker is not None:
            book = None
            quote_block_reason = duplicate_token_blocker
        inferred_underlying, inferred_target_price, inferred_contract_class = _contract_terms(market)
        key = OutcomeContractKey(
            venue="polymarket",
            venue_market_id=_market_id(market),
            venue_token_id=token_id,
            normalized_event_id=_normalized_event_id(market),
            side=_side_for_token(market, token_id),
            underlying=_optional_text(market.get("underlying")) or inferred_underlying,
            expiry_ts_utc=_expiry_ts_utc(market),
            target_price=_optional_float(market.get("target_price")) or inferred_target_price,
            settlement_source=_optional_text(market.get("resolution_source")),
            contract_class=_optional_text(market.get("contract_class")) or inferred_contract_class or "binary_outcome",
            asset_id=token_id,
        )
        rows.append(
            NormalizedOutcomeMarket.from_contract_key(
                contract_key=key,
                book=book,
                rules_text=_rules_text(market),
                rules_source=_rules_source(market),
                quote_block_reason=quote_block_reason,
                source_context=_source_context(market),
            )
        )
    return rows


def _token_ids(market: Mapping[str, Any], token_data: Mapping[str, Any]) -> list[str]:
    raw = market.get("clob_token_ids")
    tokens: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            token = str(item or "").strip()
            if token and token in token_data and token not in tokens:
                tokens.append(token)
    for item in token_data:
        token = str(item or "").strip()
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def _duplicate_clob_token_ids(market: Mapping[str, Any]) -> str | None:
    raw = market.get("clob_token_ids")
    if not isinstance(raw, list):
        return None
    seen: set[str] = set()
    for item in raw:
        token = str(item or "").strip()
        if not token:
            continue
        if token in seen:
            return "duplicate_clob_token_ids"
        seen.add(token)
    return None


def _book_from_payload(
    book_payload: Any,
    *,
    token_id: str,
    snapshot_ts_ms: int,
) -> tuple[NormalizedOrderBook | None, str | None]:
    if not isinstance(book_payload, Mapping):
        return None, None
    block_reason = probability_book_payload_block_reason(book_payload)
    if block_reason is not None:
        return None, block_reason
    bids = book_payload.get("bids", [])
    asks = book_payload.get("asks", [])
    if not isinstance(bids, list) or not isinstance(asks, list):
        return None, None
    return (
        NormalizedOrderBook.from_levels(
            venue="polymarket",
            asset_id=token_id,
            bids=bids,
            asks=asks,
            snapshot_ts_ms=snapshot_ts_ms,
        ),
        None,
    )


def _market_id(market: Mapping[str, Any]) -> str:
    return str(market.get("id") or market.get("condition_id") or market.get("slug") or "").strip()


def _normalized_event_id(market: Mapping[str, Any]) -> str:
    normalized_event_id = _optional_text(market.get("normalized_event_id"))
    if normalized_event_id:
        return normalized_event_id
    event_id = _optional_text(market.get("event_id"))
    if event_id:
        return f"polymarket:{event_id}"
    event_slug = _optional_text(market.get("event_slug"))
    if event_slug:
        return f"polymarket:{event_slug}"
    condition_id = _optional_text(market.get("condition_id"))
    if condition_id:
        return f"polymarket:{condition_id}"
    return f"polymarket:{_market_id(market)}"


def _side_for_token(market: Mapping[str, Any], token_id: str) -> str:
    token_map = market.get("token_outcome_map")
    if isinstance(token_map, Mapping):
        entry = token_map.get(token_id)
        if isinstance(entry, Mapping):
            outcome = _normalize_side_text(entry.get("outcome"))
            if outcome:
                return outcome
            raw_index = entry.get("outcome_index")
            index = _non_negative_int(raw_index)
            if index is not None:
                return f"outcome_{index}"
    tokens = market.get("clob_token_ids")
    if isinstance(tokens, list):
        for index, raw in enumerate(tokens):
            if str(raw or "").strip() == token_id:
                return f"outcome_{index}"
    return "unknown"


def _normalize_side_text(raw: Any) -> str:
    value = str(raw or "").strip().lower()
    if value in {"yes", "y"}:
        return "yes"
    if value in {"no", "n"}:
        return "no"
    return value.replace(" ", "_") if value else ""


def _rules_text(market: Mapping[str, Any]) -> str:
    return _optional_text(market.get("rules_text")) or ""


def _rules_source(market: Mapping[str, Any]) -> str:
    explicit_rules_source = _optional_text(market.get("rules_source"))
    if explicit_rules_source:
        return explicit_rules_source
    if _optional_text(market.get("rules_text")):
        return "polymarket.rules_text"
    return ""


def _source_context(market: Mapping[str, Any]) -> dict[str, str]:
    context: dict[str, str] = {}
    for field in ("question", "title", "event_title", "slug", "event_slug"):
        value = _optional_text(market.get(field))
        if value:
            context[field] = value
    return context


def _snapshot_ts_ms(bundle: Mapping[str, Any]) -> int:
    return _iso_to_epoch_ms(bundle.get("snapshot_ts"))


_CRYPTO_ALIASES: tuple[tuple[str, str], ...] = (
    ("BTC", "bitcoin"),
    ("BTC", "btc"),
    ("ETH", "ethereum"),
    ("ETH", "eth"),
    ("SOL", "solana"),
    ("SOL", "sol"),
    ("HYPE", "hype"),
    ("XRP", "xrp"),
    ("DOGE", "dogecoin"),
    ("DOGE", "doge"),
)
_PRICE_BINARY_RE = re.compile(
    r"\b(?:be|is|settle|close|end)\s+(?:above|over|greater than|below|under|less than)\s+\$?([0-9][0-9,]*(?:\.\d+)?)([kKmMbB])?\b"
    r"|\babove\s+or\s+below\s+\$?([0-9][0-9,]*(?:\.\d+)?)([kKmMbB])?\b",
    re.IGNORECASE,
)
_BARRIER_BINARY_RE = re.compile(
    r"\b(?:hit|reach|dip to|drop to|fall to)\s+\$?([0-9][0-9,]*(?:\.\d+)?)([kKmMbB])?\b",
    re.IGNORECASE,
)
_AMBIGUOUS_PRICE_BINARY_TERMS = (
    "all time high",
    "ath",
    "before",
    "range",
    "touch",
    "fees",
    "fee",
    "aum",
    "etf",
    "market cap",
    "volume",
    "revenue",
)
_NON_SPOT_CRYPTO_THRESHOLD_TERMS = (
    "all time high",
    "ath",
    "fees",
    "fee",
    "aum",
    "etf",
    "market cap",
    "volume",
    "revenue",
)


def _contract_terms(market: Mapping[str, Any]) -> tuple[str | None, float | None, str | None]:
    explicit_underlying = _optional_text(market.get("underlying"))
    explicit_target_price = _optional_float(market.get("target_price"))
    explicit_contract_class = _optional_text(market.get("contract_class"))
    if explicit_underlying or explicit_target_price or explicit_contract_class:
        return explicit_underlying, explicit_target_price, explicit_contract_class
    for text in (
        _optional_text(market.get("question")),
        _optional_text(market.get("title")),
        _optional_text(market.get("event_title")),
        _optional_text(market.get("slug")),
        _optional_text(market.get("event_slug")),
    ):
        if not text:
            continue
        terms = _contract_terms_from_text(text)
        if terms != (None, None, None):
            return terms
    return None, None, None


def _contract_terms_from_text(text: str) -> tuple[str | None, float | None, str | None]:
    normalized = text.lower()
    if not normalized:
        return None, None, None
    underlying = _extract_crypto_underlying(normalized)
    if underlying is None:
        return None, None, None
    if any(term in normalized for term in _AMBIGUOUS_PRICE_BINARY_TERMS):
        target_price = _extract_barrier_binary_target(text)
        if target_price is not None and not any(term in normalized for term in _NON_SPOT_CRYPTO_THRESHOLD_TERMS):
            return underlying, target_price, "barrierBinary"
        return None, None, None
    target_price = _extract_price_binary_target(text)
    if target_price is None:
        target_price = _extract_barrier_binary_target(text)
        if target_price is not None:
            return underlying, target_price, "barrierBinary"
    if target_price is None:
        return None, None, None
    return underlying, target_price, "priceBinary"


def _extract_crypto_underlying(normalized_text: str) -> str | None:
    for symbol, alias in _CRYPTO_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", normalized_text):
            return symbol
    return None


def _extract_price_binary_target(text: str) -> float | None:
    match = _PRICE_BINARY_RE.search(text)
    if match is None:
        return None
    raw_value = match.group(1) or match.group(3)
    raw_suffix = match.group(2) or match.group(4)
    return _scaled_price_target(raw_value, raw_suffix)


def _extract_barrier_binary_target(text: str) -> float | None:
    match = _BARRIER_BINARY_RE.search(text)
    if match is None:
        return None
    return _scaled_price_target(match.group(1), match.group(2))


def _scaled_price_target(raw_value: str, raw_suffix: str | None) -> float | None:
    value = _optional_float(raw_value.replace(",", ""))
    if value is None:
        return None
    suffix = str(raw_suffix or "").lower()
    if suffix == "k":
        value *= 1_000.0
    elif suffix == "m":
        value *= 1_000_000.0
    elif suffix == "b":
        value *= 1_000_000_000.0
    return value


def _expiry_ts_utc(market: Mapping[str, Any]) -> int | None:
    value = _iso_to_epoch_seconds(market.get("end_date"))
    return value if value > 0 else None


def _iso_to_epoch_ms(raw: Any) -> int:
    seconds = _iso_to_epoch_seconds(raw)
    return seconds * 1000 if seconds > 0 else 0


def _iso_to_epoch_seconds(raw: Any) -> int:
    text = str(raw or "").strip()
    if not text:
        return 0
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return max(0, int(parsed.timestamp()))


def _optional_text(raw: Any) -> str | None:
    text = str(raw or "").strip()
    return text or None


def _optional_float(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _non_negative_int(raw: Any) -> int | None:
    if isinstance(raw, bool):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None
