from __future__ import annotations

import datetime as dt
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from src.clients.polymarket_client import PolymarketClient
from src.clients.polymarket_constraints import (
    summarize_probability_book_quote,
)

_DISCOVERY_SOURCE_BUDGET_MULTIPLIER = 3
_DISCOVERY_PAGE_SIZE = 500
_QUOTE_BOOK_FRESHNESS_STALE_SECONDS = 120.0
_QUOTE_BOOK_PROVIDER_TIMESTAMP_KEYS = (
    "ts",
    "ts_ms",
    "timestamp",
    "timestamp_ms",
    "updatedAt",
    "updated_at",
    "createdAt",
    "created_at",
    "book_ts",
    "book_ts_ms",
    "last_updated",
    "lastUpdated",
    "serverTime",
    "server_time",
)
_QUOTE_BOOK_COLLECTOR_TIMESTAMP_KEYS = (
    "request_ts",
    "received_at",
    "collected_at",
    "snapshot_ts",
)
_QUOTE_BOOK_TIMESTAMP_KEYS = _QUOTE_BOOK_PROVIDER_TIMESTAMP_KEYS + _QUOTE_BOOK_COLLECTOR_TIMESTAMP_KEYS
_QUOTE_BOOK_FRESHNESS_ISSUE_MISSING = "missing_quote_book_timestamp"
_QUOTE_BOOK_FRESHNESS_ISSUE_FUTURE = "future_quote_book_timestamp"
_QUOTE_BOOK_FRESHNESS_ISSUE_STALE = "stale_quote_book_timestamp"
_QUOTE_BOOK_FRESHNESS_ISSUE_INVALID = "invalid_quote_book_timestamp"
_QUOTE_BOOK_FRESHNESS_ISSUE_MISSING_EXECUTABLE = "missing_executable_quote_timestamp"
_QUOTE_BOOK_BLOCKING_GENERIC_ISSUES = {
    _QUOTE_BOOK_FRESHNESS_ISSUE_FUTURE,
}
_ENDPOINT_ERROR_SAMPLE_LIMIT_PER_ENDPOINT = 3
_ENDPOINT_ERROR_MESSAGE_MAX_CHARS = 240
_SECRET_VALUE_RE = re.compile(
    r"(?i)(bearer\s+)[^\s,;]+|"
    r"((?:api[_-]?key|api[_-]?passphrase|passphrase|secret|token|token[_-]?id|tokenId|signature|private[_-]?key|password)\s*[=:]\s*)[^\s,;&]+|"
    r"((?:api[_-]?key|api[_-]?passphrase|passphrase|secret|token|token[_-]?id|tokenId|signature|private[_-]?key|password)=)[^\s,;&]+"
)
_SECRET_QUOTED_VALUE_RE = re.compile(
    r"(?i)([\"\']?(?:api[_-]?key|api[_-]?passphrase|passphrase|secret|token|token[_-]?id|tokenId|signature|private[_-]?key|password)[\"\']?\s*:\s*[\"\'])"
    r"[^\"\']*"
    r"([\"\'])"
)


def _redact_endpoint_error_message(message: object) -> str:
    text = str(message or "").replace("\n", " ").replace("\r", " ").strip()
    if not text:
        return ""

    def _replacement(match: re.Match[str]) -> str:
        return next((group for group in match.groups() if group), "") + "[REDACTED]"

    redacted = _SECRET_QUOTED_VALUE_RE.sub(lambda match: match.group(1) + "[REDACTED]" + match.group(2), text)
    redacted = _SECRET_VALUE_RE.sub(_replacement, redacted)
    if len(redacted) > _ENDPOINT_ERROR_MESSAGE_MAX_CHARS:
        return redacted[: _ENDPOINT_ERROR_MESSAGE_MAX_CHARS - 3].rstrip() + "..."
    return redacted


def _record_endpoint_error_sample(
    endpoint_error_samples: dict[str, list[dict[str, str]]] | None,
    endpoint: str,
    exc: BaseException,
) -> None:
    if endpoint_error_samples is None or not endpoint:
        return
    samples = endpoint_error_samples.setdefault(endpoint, [])
    if len(samples) >= _ENDPOINT_ERROR_SAMPLE_LIMIT_PER_ENDPOINT:
        return
    samples.append(
        {
            "endpoint": endpoint,
            "error_type": type(exc).__name__,
            "message": _redact_endpoint_error_message(exc),
        }
    )


def _freeze_endpoint_error_samples(
    endpoint_error_samples: dict[str, list[dict[str, str]]] | None,
) -> dict[str, tuple[dict[str, str], ...]]:
    if not endpoint_error_samples:
        return {}
    return {
        endpoint: tuple(dict(sample) for sample in samples[:_ENDPOINT_ERROR_SAMPLE_LIMIT_PER_ENDPOINT])
        for endpoint, samples in sorted(endpoint_error_samples.items())
        if samples
    }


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
    discovery_wide_mode_enabled: bool = False
    discovery_prefilter_passed_count: int = 0
    discovery_book_probe_budget: int = 0
    discovery_book_probe_budget_exhausted: bool = False
    discovery_book_probe_chunk_size: int = 0
    discovery_book_probe_pause_count: int = 0
    discovery_usable_bundle_shortfall: int = 0
    discovery_budget_exhausted: bool = False
    discovery_exhaustion_reason_counts: dict[str, int] = field(default_factory=dict)
    discovery_gamma_pagination_enabled: bool = False
    discovery_gamma_page_size: int = 0
    discovery_gamma_markets_pages_fetched: int = 0
    discovery_gamma_events_pages_fetched: int = 0
    discovery_gamma_market_offsets: tuple[int, ...] = field(default_factory=tuple)
    discovery_gamma_event_offsets: tuple[int, ...] = field(default_factory=tuple)
    discovery_gamma_pagination_mode: str = "offset"
    discovery_gamma_keyset_missing_cursor_count: int = 0
    discovery_gamma_keyset_duplicate_cursor_count: int = 0
    discovery_sampling_mode: str = ""
    discovery_market_limit_role: str = ""
    discovery_coverage_candidate_budget_exhausted: bool = False
    discovery_coverage_discovered_ratio: float = 0.0
    discovery_coverage_prefilter_ratio: float = 0.0
    discovery_coverage_book_probe_ratio: float = 0.0
    discovery_coverage_unprobed_prefiltered_count: int = 0
    discovery_coverage_gap_reason_counts: dict[str, int] = field(default_factory=dict)
    discovery_universe_complete: bool = False
    discovery_universe_stop_reason: str = ""
    discovery_universe_blockers: tuple[str, ...] = field(default_factory=tuple)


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
    discovery_wide_mode_enabled: bool = False
    discovery_prefilter_passed_count: int = 0
    discovery_book_probe_budget: int = 0
    discovery_book_probe_budget_exhausted: bool = False
    discovery_book_probe_chunk_size: int = 0
    discovery_book_probe_pause_count: int = 0
    discovery_usable_bundle_shortfall: int = 0
    discovery_budget_exhausted: bool = False
    discovery_exhaustion_reason_counts: dict[str, int] = field(default_factory=dict)
    discovery_gamma_pagination_enabled: bool = False
    discovery_gamma_page_size: int = 0
    discovery_gamma_markets_pages_fetched: int = 0
    discovery_gamma_events_pages_fetched: int = 0
    discovery_gamma_market_offsets: tuple[int, ...] = field(default_factory=tuple)
    discovery_gamma_event_offsets: tuple[int, ...] = field(default_factory=tuple)
    discovery_gamma_pagination_mode: str = "offset"
    discovery_gamma_keyset_missing_cursor_count: int = 0
    discovery_gamma_keyset_duplicate_cursor_count: int = 0
    collection_mode: str = ""
    endpoint_call_counts: dict[str, int] = field(default_factory=dict)
    endpoint_error_counts: dict[str, int] = field(default_factory=dict)
    endpoint_error_samples: dict[str, tuple[dict[str, str], ...]] = field(default_factory=dict)
    schema_miss_counts: dict[str, int] = field(default_factory=dict)
    degraded: bool = False
    degradation_reasons: tuple[str, ...] = field(default_factory=tuple)
    discovery_sampling_mode: str = ""
    discovery_market_limit_role: str = ""
    discovery_coverage_candidate_budget_exhausted: bool = False
    discovery_coverage_discovered_ratio: float = 0.0
    discovery_coverage_prefilter_ratio: float = 0.0
    discovery_coverage_book_probe_ratio: float = 0.0
    discovery_coverage_unprobed_prefiltered_count: int = 0
    discovery_coverage_gap_reason_counts: dict[str, int] = field(default_factory=dict)
    discovery_universe_complete: bool = False
    discovery_universe_stop_reason: str = ""
    discovery_universe_blockers: tuple[str, ...] = field(default_factory=tuple)
    discovery_manifest_rows: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    probe_manifest_rows: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    discovery_manifest_ready: bool = False
    probe_manifest_ready: bool = False
    quote_book_freshness_row_count: int = 0
    quote_book_freshness_bundle_count: int = 0
    quote_book_freshness_row_issue_counts: dict[str, int] = field(default_factory=dict)
    quote_book_freshness_bundle_issue_counts: dict[str, int] = field(default_factory=dict)
    quote_book_freshness_max_age_seconds: float = 0.0
    quote_book_freshness_staleness_threshold_seconds: float = 0.0
    quote_book_freshness_ready: bool = False


@dataclass(slots=True)
class _GammaPaginationState:
    enabled: bool
    page_size: int
    use_keyset: bool = False
    market_offsets: list[int] = field(default_factory=list)
    event_offsets: list[int] = field(default_factory=list)
    market_cursor: str = ""
    event_cursor: str = ""
    keyset_missing_cursor_count: int = 0
    keyset_duplicate_cursor_count: int = 0


@dataclass(slots=True)
class _QuoteBookFreshnessStats:
    row_count: int = 0
    bundle_count: int = 0
    row_issue_counts: Counter[str] = field(default_factory=Counter)
    bundle_issue_counts: Counter[str] = field(default_factory=Counter)
    max_age_seconds: float = 0.0

    def add_bundle(self, row_issue_counts: list[set[str]], row_ages_seconds: list[float]) -> None:
        self.row_count += len(row_issue_counts)
        for issues in row_issue_counts:
            for issue in issues:
                self.row_issue_counts[issue] += 1
        if row_issue_counts:
            self.bundle_count += 1
            bundle_issues: set[str] = set()
            for issues in row_issue_counts:
                bundle_issues.update(issues)
            for issue in bundle_issues:
                self.bundle_issue_counts[issue] += 1
        for age in row_ages_seconds:
            if age > self.max_age_seconds:
                self.max_age_seconds = age

    @property
    def is_ready(self) -> bool:
        return bool(self.row_count > 0 and not self.row_issue_counts)


def _market_key(market: dict[str, Any]) -> str:
    return str(market.get("id") or market.get("slug") or "").strip()


def _raw_token_ids(market: dict[str, Any]) -> list[str]:
    raw_tokens = market.get("clob_token_ids", [])
    tokens: list[str] = []
    for raw in raw_tokens if isinstance(raw_tokens, list) else []:
        token_id = str(raw).strip()
        if token_id:
            tokens.append(token_id)
    return tokens


def _usable_token_ids(market: dict[str, Any]) -> list[str]:
    tokens: list[str] = []
    for token_id in _raw_token_ids(market):
        if token_id not in tokens:
            tokens.append(token_id)
    return tokens


def _coerce_text(raw: Any) -> str:
    return str(raw or "").strip()


def _manifest_candidate_key(market: dict[str, Any]) -> str:
    condition_id = _coerce_text(market.get("condition_id"))
    market_id = _market_key(market)
    token_ids = ",".join(_usable_token_ids(market))
    if condition_id and token_ids:
        return f"{condition_id}|{token_ids}"
    if condition_id:
        return condition_id
    if market_id:
        return market_id
    return token_ids or "unknown"


def _normalize_manifest_market_row(market: dict[str, Any]) -> dict[str, Any]:
    return {
        "market_id": _market_key(market),
        "condition_id": _coerce_text(market.get("condition_id")),
        "slug": _coerce_text(market.get("slug")),
        "event_id": _coerce_text(market.get("event_id")),
        "token_ids": _usable_token_ids(market),
    }


def _new_discovery_manifest_row(
    market: dict[str, Any],
    *,
    source: str,
    source_classification: str,
    generated_at: str,
    prefilter_status: str,
) -> dict[str, Any]:
    return {
        **_normalize_manifest_market_row(market),
        "source": source,
        "source_classification": source_classification,
        "generated_at": generated_at,
        "prefilter_status": prefilter_status,
        "prefilter_block_reason": "",
        "manifest_candidate_key": _manifest_candidate_key(market),
    }


def _new_probe_manifest_row(
    market: dict[str, Any],
    *,
    source: str,
    source_classification: str,
    generated_at: str,
    probe_status: str,
) -> dict[str, Any]:
    return {
        **_normalize_manifest_market_row(market),
        "source": source,
        "source_classification": source_classification,
        "generated_at": generated_at,
        "probe_status": probe_status,
        "probe_block_reason": "",
        "manifest_candidate_key": _manifest_candidate_key(market),
    }


def _coerce_manifest_rows(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, (list, tuple)):
        return []
    manifest_rows: list[dict[str, Any]] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        manifest_rows.append(dict(row))
    return manifest_rows


def _manifest_status_counts(raw_rows: Any, status_field: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for row in _coerce_manifest_rows(raw_rows):
        status = _coerce_text(row.get(status_field))
        if status:
            counts[status] += 1
    return {status: counts[status] for status in sorted(counts)}


def _manifest_ready(raw_rows: Any, required_fields: tuple[str, ...]) -> bool:
    rows = _coerce_manifest_rows(raw_rows)
    if not rows:
        return False
    for row in rows:
        for required_field in required_fields:
            if not _coerce_text(row.get(required_field)):
                return False
    return True


def _market_token_mapping_block_reason(market: dict[str, Any]) -> str | None:
    tokens = _raw_token_ids(market)
    if len(set(tokens)) != len(tokens):
        return "duplicate_clob_token_ids"
    outcomes = market.get("outcomes", [])
    if isinstance(outcomes, list) and outcomes and tokens and len(outcomes) != len(tokens):
        return "token_outcome_count_mismatch"
    outcome_prices = market.get("outcome_prices", [])
    if isinstance(outcome_prices, list) and outcome_prices and tokens and len(outcome_prices) != len(tokens):
        return "token_outcome_count_mismatch"
    return None


def _usable_target(limit: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError):
        return 0
    return max(0, value)


def _positive_int(raw: Any, default: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _coerce_bool(raw: Any, default: bool = False) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
    return default


def _coerce_offsets(raw: Any) -> tuple[int, ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    offsets: list[int] = []
    for item in raw:
        if isinstance(item, bool):
            continue
        try:
            offset = int(item)
        except (TypeError, ValueError):
            continue
        if offset >= 0:
            offsets.append(offset)
    return tuple(offsets)


def _discovery_page_size() -> int:
    return _positive_int(_DISCOVERY_PAGE_SIZE, 500)


def _new_gamma_pagination_state(limit: int, client: Any | None = None) -> _GammaPaginationState:
    page_size = _discovery_page_size()
    enabled = _usable_target(limit) > page_size
    use_keyset = bool(
        enabled
        and callable(getattr(client, "get_markets_keyset", None))
        and callable(getattr(client, "get_events_keyset", None))
    )
    return _GammaPaginationState(enabled=enabled, page_size=page_size, use_keyset=use_keyset)


def _gamma_telemetry_from_state(state: _GammaPaginationState) -> dict[str, Any]:
    market_offsets = _coerce_offsets(state.market_offsets)
    event_offsets = _coerce_offsets(state.event_offsets)
    return {
        "discovery_gamma_pagination_enabled": state.enabled,
        "discovery_gamma_page_size": state.page_size,
        "discovery_gamma_markets_pages_fetched": len(market_offsets),
        "discovery_gamma_events_pages_fetched": len(event_offsets),
        "discovery_gamma_market_offsets": () if state.use_keyset else market_offsets,
        "discovery_gamma_event_offsets": () if state.use_keyset else event_offsets,
        "discovery_gamma_pagination_mode": "keyset" if state.use_keyset else "offset",
        "discovery_gamma_keyset_missing_cursor_count": max(0, int(state.keyset_missing_cursor_count)),
        "discovery_gamma_keyset_duplicate_cursor_count": max(0, int(state.keyset_duplicate_cursor_count)),
    }


def _gamma_telemetry_from_report(report: Any) -> dict[str, Any]:
    market_offsets = _coerce_offsets(getattr(report, "discovery_gamma_market_offsets", ()))
    event_offsets = _coerce_offsets(getattr(report, "discovery_gamma_event_offsets", ()))
    return {
        "discovery_gamma_pagination_enabled": _coerce_bool(
            getattr(report, "discovery_gamma_pagination_enabled", False)
        ),
        "discovery_gamma_page_size": _usable_target(
            getattr(report, "discovery_gamma_page_size", 0)
        ),
        "discovery_gamma_markets_pages_fetched": _usable_target(
            getattr(report, "discovery_gamma_markets_pages_fetched", len(market_offsets))
        ),
        "discovery_gamma_events_pages_fetched": _usable_target(
            getattr(report, "discovery_gamma_events_pages_fetched", len(event_offsets))
        ),
        "discovery_gamma_market_offsets": market_offsets,
        "discovery_gamma_event_offsets": event_offsets,
        "discovery_gamma_pagination_mode": str(
            getattr(report, "discovery_gamma_pagination_mode", "offset") or "offset"
        ),
        "discovery_gamma_keyset_missing_cursor_count": _usable_target(
            getattr(report, "discovery_gamma_keyset_missing_cursor_count", 0)
        ),
        "discovery_gamma_keyset_duplicate_cursor_count": _usable_target(
            getattr(report, "discovery_gamma_keyset_duplicate_cursor_count", 0)
        ),
    }


def _source_candidate_budget(target: int) -> int:
    if target <= 0:
        return 0
    return target * _DISCOVERY_SOURCE_BUDGET_MULTIPLIER


def _safe_float(raw: Any, default: float = 0.0) -> float:
    if isinstance(raw, bool):
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _safe_ratio(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return max(0.0, min(1.0, numerator / denominator))


_CRYPTO_UPDOWN_RE = re.compile(r"\b(btc|bitcoin|eth|ethereum|sol|solana|xrp|doge|dogecoin|bnb|hyperliquid|hype)\b.*\b(up\s+or\s+down|updown)\b", re.IGNORECASE)


def _is_crypto_updown_market(market: dict[str, Any]) -> bool:
    fields = (
        market.get("question"),
        market.get("title"),
        market.get("slug"),
        market.get("event_slug"),
        market.get("event_title"),
    )
    text = " ".join(str(value or "") for value in fields)
    return bool(_CRYPTO_UPDOWN_RE.search(text))


def _cheap_probe_rank_key(market: dict[str, Any]) -> tuple[int, float, str]:
    # Cheap Gamma-side ordering only: no CLOB/book calls and no runtime policy changes.
    # Crypto up/down events carry source-local direction/expiry semantics useful for
    # exactness diagnostics; rank them before generic high-volume binaries without
    # weakening downstream equivalence gates.
    return (0 if _is_crypto_updown_market(market) else 1, -_safe_float(market.get("volume"), 0.0), _market_key(market))


def _book_quote_block_reason(book: dict[str, Any]) -> str | None:
    return summarize_probability_book_quote(book).block_reason


def _coerce_float(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, dt.datetime):
        if raw.tzinfo is None:
            raw = raw.replace(tzinfo=dt.timezone.utc)
        return raw.timestamp()
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _coerce_timestamp_seconds(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip()
    value = _coerce_float(text)
    if value is None:
        if not text:
            return None
        try:
            parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()

    value = abs(value) if value < 0 else value
    if value >= 10**18:
        return value / 1_000_000_000.0
    if value >= 10**15:
        return value / 1_000_000.0
    if value >= 10**12:
        return value / 1000.0
    return value


def _extract_timestamps_from_mapping(raw: Any, keys: tuple[str, ...]) -> tuple[list[float], int]:
    if not isinstance(raw, dict):
        return [], 0
    timestamps: list[float] = []
    invalid_count = 0
    for key in keys:
        if key not in raw:
            continue
        parsed = _coerce_timestamp_seconds(raw.get(key))
        if parsed is None:
            invalid_count += 1
            continue
        timestamps.append(parsed)
    return timestamps, invalid_count


def _extract_book_row_timestamps(raw_rows: Any) -> tuple[list[float], int]:
    if not isinstance(raw_rows, (list, tuple)):
        return [], 0
    timestamps: list[float] = []
    invalid_count = 0
    for row in raw_rows:
        if isinstance(row, dict):
            row_timestamps, row_invalid_count = _extract_timestamps_from_mapping(
                row,
                _QUOTE_BOOK_PROVIDER_TIMESTAMP_KEYS,
            )
            timestamps.extend(row_timestamps)
            invalid_count += row_invalid_count
        elif isinstance(row, (list, tuple)) and len(row) >= 3:
            parsed = _coerce_timestamp_seconds(row[2])
            if parsed is not None:
                timestamps.append(parsed)
            else:
                invalid_count += 1
    return timestamps, invalid_count


def _timestamp_iso_utc(raw_timestamp: float) -> str:
    return dt.datetime.fromtimestamp(raw_timestamp, tz=dt.timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def _book_with_collection_timestamps(raw_book: dict[str, Any], *, requested_at: float, received_at: float) -> dict[str, Any]:
    book = dict(raw_book)
    book.setdefault("request_ts", _timestamp_iso_utc(requested_at))
    book.setdefault("received_at", _timestamp_iso_utc(received_at))
    book.setdefault("collected_at", _timestamp_iso_utc(received_at))
    book.setdefault("snapshot_ts", _timestamp_iso_utc(received_at))
    return book


def _record_timestamp_scope_health(
    issues: set[str],
    *,
    scope: str,
    timestamps: list[float],
    invalid_count: int,
    as_of_timestamp: float,
    staleness_threshold_seconds: float,
) -> float:
    if invalid_count > 0:
        issues.add(f"invalid_{scope}_timestamp")
        issues.add(_QUOTE_BOOK_FRESHNESS_ISSUE_INVALID)
    if not timestamps:
        return 0.0
    if any(timestamp > as_of_timestamp for timestamp in timestamps):
        issues.add(f"future_{scope}_timestamp")
        issues.add(_QUOTE_BOOK_FRESHNESS_ISSUE_FUTURE)
    ages = [as_of_timestamp - timestamp for timestamp in timestamps]
    max_age_seconds = max(ages) if ages else 0.0
    stale_threshold_seconds = max(0.0, staleness_threshold_seconds)
    if stale_threshold_seconds > 0.0 and max_age_seconds > stale_threshold_seconds:
        issues.add(f"stale_{scope}_timestamp")
        issues.add(_QUOTE_BOOK_FRESHNESS_ISSUE_STALE)
    return max(max_age_seconds, 0.0)


def _assess_quote_book_timestamp_health(
    raw_book: Any,
    *,
    as_of_timestamp: float,
    staleness_threshold_seconds: float = _QUOTE_BOOK_FRESHNESS_STALE_SECONDS,
) -> tuple[set[str], float]:
    issues: set[str] = set()
    if not isinstance(raw_book, dict):
        issues.add(_QUOTE_BOOK_FRESHNESS_ISSUE_MISSING)
        return issues, 0.0

    collector_timestamps, collector_invalid_count = _extract_timestamps_from_mapping(
        raw_book,
        _QUOTE_BOOK_COLLECTOR_TIMESTAMP_KEYS,
    )
    provider_timestamps, provider_invalid_count = _extract_timestamps_from_mapping(
        raw_book,
        _QUOTE_BOOK_PROVIDER_TIMESTAMP_KEYS,
    )
    level_timestamps: list[float] = []
    level_invalid_count = 0
    for side in ("bids", "asks"):
        timestamps, invalid_count = _extract_book_row_timestamps(raw_book.get(side))
        level_timestamps.extend(timestamps)
        level_invalid_count += invalid_count

    max_ages = [
        _record_timestamp_scope_health(
            issues,
            scope="collector_fetch",
            timestamps=collector_timestamps,
            invalid_count=collector_invalid_count,
            as_of_timestamp=as_of_timestamp,
            staleness_threshold_seconds=staleness_threshold_seconds,
        ),
        _record_timestamp_scope_health(
            issues,
            scope="provider_book",
            timestamps=provider_timestamps,
            invalid_count=provider_invalid_count,
            as_of_timestamp=as_of_timestamp,
            staleness_threshold_seconds=staleness_threshold_seconds,
        ),
        _record_timestamp_scope_health(
            issues,
            scope="level_order",
            timestamps=level_timestamps,
            invalid_count=level_invalid_count,
            as_of_timestamp=as_of_timestamp,
            staleness_threshold_seconds=staleness_threshold_seconds,
        ),
    ]
    if not collector_timestamps and not provider_timestamps and not level_timestamps:
        issues.add(_QUOTE_BOOK_FRESHNESS_ISSUE_MISSING)
    elif (
        collector_timestamps
        and not provider_timestamps
        and not level_timestamps
        and provider_invalid_count <= 0
        and level_invalid_count <= 0
    ):
        issues.add(_QUOTE_BOOK_FRESHNESS_ISSUE_MISSING_EXECUTABLE)
    return issues, max(max_ages, default=0.0)


def _blocking_quote_book_freshness_reason(row_issues: set[str]) -> str | None:
    for reason in sorted(_QUOTE_BOOK_BLOCKING_GENERIC_ISSUES):
        if reason in row_issues:
            return reason
    return None


def _derive_book_prices(book: dict[str, Any]) -> tuple[float, float, float]:
    summary = summarize_probability_book_quote(book)
    if not summary.executable_quote:
        return 0.0, 0.0, 0.0
    return summary.midpoint or 0.0, summary.best_ask or 0.0, summary.spread or 0.0


def _drop_reason_for_empty_bundle(bundle: dict[str, Any]) -> str:
    raw_counts = bundle.get("token_quote_block_reason_counts")
    if isinstance(raw_counts, dict):
        for reason in sorted(raw_counts):
            count = raw_counts.get(reason)
            if isinstance(count, int) and count > 0:
                return reason
    return "no_usable_book"


def _positive_count_mapping(raw: Counter[str] | dict[str, int] | None) -> dict[str, int]:
    if raw is None:
        return {}
    counts: dict[str, int] = {}
    for key, value in raw.items():
        normalized_key = str(key).strip()
        if not normalized_key:
            continue
        try:
            normalized_value = int(value)
        except (TypeError, ValueError):
            continue
        if normalized_value > 0:
            counts[normalized_key] = normalized_value
    return {key: counts[key] for key in sorted(counts)}


def _discover_universe_readiness(
    *,
    shortfall: int,
    gamma_telemetry: dict[str, Any],
    coverage_gap_reason_counts: Counter[str] | dict[str, int] | None,
    endpoint_error_counts: Counter[str] | dict[str, int] | None,
    schema_miss_counts: Counter[str] | dict[str, int] | None,
    exhaustion_reason_counts: Counter[str] | dict[str, int] | None,
) -> tuple[bool, str, tuple[str, ...]]:
    blockers: list[str] = []

    coverage_gaps = Counter(_positive_count_mapping(coverage_gap_reason_counts))
    keyset_mode = str(gamma_telemetry.get("discovery_gamma_pagination_mode", "offset") or "offset").strip().lower()
    if keyset_mode == "keyset":
        if _usable_target(gamma_telemetry.get("discovery_gamma_keyset_missing_cursor_count", 0)) > 0:
            blockers.append("missing_keyset_cursor")
        if _usable_target(gamma_telemetry.get("discovery_gamma_keyset_duplicate_cursor_count", 0)) > 0:
            blockers.append("duplicate_keyset_cursor")

    for endpoint in sorted(_positive_count_mapping(endpoint_error_counts)):
        blockers.append(f"endpoint_error:{endpoint}")
    for endpoint in sorted(_positive_count_mapping(schema_miss_counts)):
        blockers.append(f"schema_miss:{endpoint}")

    if coverage_gaps["candidate_budget_reached"] > 0:
        blockers.append("candidate_budget_reached")
    if coverage_gaps["usable_target_reached_before_prefilter_exhausted"] > 0:
        blockers.append("usable_target_reached_before_prefilter_exhausted")
    if coverage_gaps["book_probe_budget_reached_before_prefilter_exhausted"] > 0:
        blockers.append("book_probe_budget_reached_before_prefilter_exhausted")

    if shortfall:
        for reason in sorted(_positive_count_mapping(exhaustion_reason_counts)):
            if not reason:
                continue
            blockers.append(reason)

    if blockers:
        if "missing_keyset_cursor" in blockers:
            stop_reason = "missing_keyset_cursor"
        elif "duplicate_keyset_cursor" in blockers:
            stop_reason = "duplicate_keyset_cursor"
        elif "usable_target_reached_before_prefilter_exhausted" in blockers:
            stop_reason = "usable_target_reached_before_prefilter_exhausted"
        elif any(reason.startswith("endpoint_error:") for reason in blockers):
            stop_reason = next(reason for reason in blockers if reason.startswith("endpoint_error:"))
        elif any(reason.startswith("schema_miss:") for reason in blockers):
            stop_reason = next(reason for reason in blockers if reason.startswith("schema_miss:"))
        else:
            stop_reason = str(blockers[0])
        return False, stop_reason, tuple(blockers)

    return True, "target_reached", ()


def _positive_float(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0.0:
        return None
    return value


def _sleep_book_probe_pause(seconds: float) -> None:
    time.sleep(seconds)


def _sanitize_book_probe_chunk_size(raw: int | None) -> int:
    if raw is None:
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return value if value > 0 else 0


def _sanitize_book_probe_chunk_sleep_seconds(raw: float | None) -> float:
    if raw is None:
        return 0.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(value) or value <= 0.0:
        return 0.0
    return value


def _quote_probability_float_with_block_reason(raw: Any) -> tuple[float | None, str]:
    if isinstance(raw, bool):
        return None, "schema_miss"
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None, "schema_miss"
    if not math.isfinite(value) or value > 1.0:
        return None, "invalid_quote_number"
    if value <= 0.0:
        return None, "schema_miss"
    return value, ""


def _valid_batch_probability(raw: Any) -> float | None:
    value, _reason = _quote_probability_float_with_block_reason(raw)
    return value


def _batch_quote_rank_key(market: dict[str, Any], quotes_by_token: dict[str, dict[str, float]]) -> tuple[int, int, float, float, float, str]:
    crypto_priority = 0 if _is_crypto_updown_market(market) else 1
    tokens = _usable_token_ids(market)
    market_quotes = [quotes_by_token[token_id] for token_id in tokens if token_id in quotes_by_token]
    if not market_quotes:
        return (crypto_priority, 1, 1.0, 1.0, -_safe_float(market.get("volume"), 0.0), _market_key(market))
    midpoint_balance = min(
        (abs((quote.get("midpoint", 0.0) or quote.get("price", 0.0)) - 0.5) for quote in market_quotes),
        default=1.0,
    )
    best_spread = min((quote.get("spread", 1.0) for quote in market_quotes if quote.get("spread", 0.0) > 0.0), default=1.0)
    return (crypto_priority, 0, best_spread, midpoint_balance, -_safe_float(market.get("volume"), 0.0), _market_key(market))


_BATCH_QUOTE_TOKEN_CHUNK_SIZE = 200
_BATCH_QUOTE_MAX_PROBE_SPREAD = 0.20


@dataclass(slots=True)
class PolymarketIngestor:
    client: PolymarketClient

    def _safe_call(
        self,
        fn,
        default,
        *,
        endpoint: str = "",
        endpoint_error_counts: Counter[str] | None = None,
        endpoint_error_samples: dict[str, list[dict[str, str]]] | None = None,
    ):
        try:
            return fn()
        except Exception as exc:
            if endpoint and endpoint_error_counts is not None:
                endpoint_error_counts[endpoint] += 1
            _record_endpoint_error_sample(endpoint_error_samples, endpoint, exc)
            return default

    def _call_gamma_page(self, getter: Any, *, limit: int, offset: int) -> Any:
        try:
            if offset > 0:
                rows = getter(limit=limit, offset=offset)
            else:
                rows = getter(limit=limit)
        except TypeError:
            if offset > 0:
                return []
            raise
        return rows

    def _call_gamma_keyset_page(self, getter: Any, *, limit: int, cursor: str) -> Any:
        try:
            if cursor:
                payload = getter(limit=limit, cursor=cursor)
            else:
                payload = getter(limit=limit)
        except TypeError:
            return [], ""
        if not isinstance(payload, tuple) or len(payload) != 2:
            return payload
        rows, next_cursor = payload
        return rows, str(next_cursor or "").strip()

    def _iter_gamma_pages(
        self,
        *,
        source: str,
        limit: int,
        state: _GammaPaginationState,
        endpoint_error_counts: Counter[str] | None = None,
        endpoint_error_samples: dict[str, list[dict[str, str]]] | None = None,
        schema_miss_counts: Counter[str] | None = None,
    ):
        source_limit = _usable_target(limit)
        if source_limit <= 0:
            return

        fetched_budget = 0
        offsets = state.market_offsets if source == "markets" else state.event_offsets
        if state.use_keyset:
            keyset_getter = (
                getattr(self.client, "get_markets_keyset")
                if source == "markets"
                else getattr(self.client, "get_events_keyset")
            )
            seen_cursors: set[str] = set()
            while fetched_budget < source_limit:
                page_limit = min(state.page_size, source_limit - fetched_budget)
                cursor = state.market_cursor if source == "markets" else state.event_cursor
                if cursor in seen_cursors and cursor:
                    state.keyset_duplicate_cursor_count += 1
                    break
                if cursor:
                    seen_cursors.add(cursor)
                endpoint = f"gamma_{source}_keyset"
                payload = self._safe_call(
                    lambda: self._call_gamma_keyset_page(keyset_getter, limit=page_limit, cursor=cursor),
                    None,
                    endpoint=endpoint,
                    endpoint_error_counts=endpoint_error_counts,
                    endpoint_error_samples=endpoint_error_samples,
                )
                if not isinstance(payload, tuple) or len(payload) != 2:
                    if payload is not None:
                        self._record_schema_miss(schema_miss_counts, endpoint)
                    page, next_cursor = [], ""
                else:
                    page, next_cursor = payload
                if not isinstance(page, list):
                    self._record_schema_miss(schema_miss_counts, endpoint)
                    page = []
                offsets.append(fetched_budget)
                bounded_page = page[:page_limit]
                yield bounded_page
                fetched_budget += len(bounded_page)
                if not next_cursor:
                    if len(page) >= page_limit and fetched_budget < source_limit:
                        state.keyset_missing_cursor_count += 1
                    break
                if next_cursor == cursor:
                    state.keyset_duplicate_cursor_count += 1
                    break
                if source == "markets":
                    state.market_cursor = next_cursor
                else:
                    state.event_cursor = next_cursor
                if len(page) < page_limit:
                    break
            return

        getter = self.client.get_markets if source == "markets" else self.client.get_events
        while fetched_budget < source_limit:
            page_limit = min(state.page_size, source_limit - fetched_budget)
            offset = fetched_budget
            offsets.append(offset)
            endpoint = f"gamma_{source}"
            page = self._safe_call(
                lambda: self._call_gamma_page(getter, limit=page_limit, offset=offset),
                None,
                endpoint=endpoint,
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
            )
            if not isinstance(page, list):
                if page is not None:
                    self._record_schema_miss(schema_miss_counts, endpoint)
                page = []
            bounded_page = page[:page_limit]
            yield bounded_page
            if len(page) < page_limit:
                break
            fetched_budget += page_limit

    def _iter_recent_event_market_pages(
        self,
        *,
        limit: int,
        endpoint_error_counts: Counter[str] | None = None,
        endpoint_error_samples: dict[str, list[dict[str, str]]] | None = None,
        schema_miss_counts: Counter[str] | None = None,
    ):
        getter = getattr(self.client, "get_recent_events", None)
        if not callable(getter):
            return
        source_limit = _usable_target(limit)
        if source_limit <= 0:
            return
        endpoint = "gamma_events_recent"
        events = self._safe_call(
            lambda: getter(limit=source_limit),
            None,
            endpoint=endpoint,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
        )
        if not isinstance(events, list):
            if events is not None:
                self._record_schema_miss(schema_miss_counts, endpoint)
            return
        page: list[dict[str, Any]] = []
        for event in events[:source_limit]:
            if not isinstance(event, dict):
                self._record_schema_miss(schema_miss_counts, endpoint)
                continue
            event_markets = event.get("markets", []) if isinstance(event.get("markets"), list) else []
            for raw in event_markets:
                if not isinstance(raw, dict):
                    self._record_schema_miss(schema_miss_counts, endpoint)
                    continue
                parsed = self.client.parse_market(raw)
                if _is_crypto_updown_market(parsed):
                    page.append(parsed)
        if page:
            yield page

    def discover_markets(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.discover_markets_with_report(limit=limit).markets

    def discover_markets_with_report(self, limit: int = 50) -> MarketDiscoveryReport:
        source_limit = _usable_target(limit)
        gamma_pagination = _new_gamma_pagination_state(source_limit, client=self.client)
        discovered: dict[str, dict[str, Any]] = {}
        source_by_market_id: dict[str, str] = {}
        primary_count = 0
        event_count = 0
        duplicate_count = 0
        candidate_rows_seen = 0

        for market_page in self._iter_gamma_pages(
            source="markets",
            limit=source_limit,
            state=gamma_pagination,
        ):
            for market in market_page:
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

        for event_page in self._iter_gamma_pages(
            source="events",
            limit=source_limit,
            state=gamma_pagination,
        ):
            for event in event_page:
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
            **_gamma_telemetry_from_state(gamma_pagination),
        )

    def _record_endpoint_call(self, endpoint_call_counts: Counter[str] | None, endpoint: str) -> None:
        if endpoint_call_counts is not None:
            endpoint_call_counts[endpoint] += 1

    def _record_schema_miss(self, schema_miss_counts: Counter[str] | None, endpoint: str) -> None:
        if schema_miss_counts is not None:
            schema_miss_counts[endpoint] += 1

    def _batch_quote_screen(
        self,
        markets: list[dict[str, Any]],
        *,
        endpoint_call_counts: Counter[str],
        endpoint_error_counts: Counter[str],
        endpoint_error_samples: dict[str, list[dict[str, str]]],
        schema_miss_counts: Counter[str],
    ) -> tuple[list[dict[str, Any]], Counter[str], dict[str, str]]:
        if not markets:
            return [], Counter(), {}
        if not all(hasattr(self.client, endpoint) for endpoint in ("get_midpoints", "get_prices", "get_spreads")):
            return sorted(markets, key=_cheap_probe_rank_key), Counter(), {}
        if isinstance(self.client, PolymarketClient) and self.client.requester is not None:
            return sorted(markets, key=_cheap_probe_rank_key), Counter(), {}

        token_ids: list[str] = []
        for market in markets:
            for token_id in _usable_token_ids(market):
                if token_id not in token_ids:
                    token_ids.append(token_id)
        if not token_ids:
            return sorted(markets, key=_cheap_probe_rank_key), Counter(), {}

        def _call_batch(endpoint: str, fn) -> dict[str, Any]:
            merged: dict[str, Any] = {}
            chunk_size = _BATCH_QUOTE_TOKEN_CHUNK_SIZE
            for start in range(0, len(token_ids), chunk_size):
                chunk = token_ids[start : start + chunk_size]
                self._record_endpoint_call(endpoint_call_counts, endpoint)
                payload = self._safe_call(
                    lambda chunk=chunk: fn(chunk),
                    {},
                    endpoint=endpoint,
                    endpoint_error_counts=endpoint_error_counts,
                    endpoint_error_samples=endpoint_error_samples,
                )
                if not isinstance(payload, dict):
                    self._record_schema_miss(schema_miss_counts, endpoint)
                    continue
                merged.update(payload)
            return merged

        midpoint_payload = _call_batch("get_midpoints", lambda chunk: self.client.get_midpoints(chunk))
        price_payload = _call_batch("get_prices", lambda chunk: self.client.get_prices(chunk, side="BUY"))
        spread_payload = _call_batch("get_spreads", lambda chunk: self.client.get_spreads(chunk))
        if not (midpoint_payload or price_payload or spread_payload):
            return sorted(markets, key=_cheap_probe_rank_key), Counter(), {}

        quotes_by_token: dict[str, dict[str, float]] = {}
        quality_quotes_by_token: dict[str, dict[str, float]] = {}
        for token_id in token_ids:
            midpoint = _valid_batch_probability(midpoint_payload.get(token_id))
            price = _valid_batch_probability(price_payload.get(token_id))
            spread = _positive_float(spread_payload.get(token_id))
            if midpoint is None and price is None and spread is None:
                continue
            quote = {
                "midpoint": midpoint or 0.0,
                "price": price or 0.0,
                "spread": spread or 0.0,
            }
            quotes_by_token[token_id] = quote
            if spread is not None and spread <= _BATCH_QUOTE_MAX_PROBE_SPREAD and (midpoint is not None or price is not None):
                quality_quotes_by_token[token_id] = quote

        if not quotes_by_token:
            return sorted(markets, key=_cheap_probe_rank_key), Counter(), {}
        if not quality_quotes_by_token:
            return sorted(markets, key=_cheap_probe_rank_key), Counter(), {}

        drop_reason_counts: Counter[str] = Counter()
        market_drop_reason: dict[str, str] = {}
        quote_screened: list[dict[str, Any]] = []
        for market in markets:
            market_id = _market_key(market)
            tokens = _usable_token_ids(market)
            if any(token_id in quality_quotes_by_token for token_id in tokens):
                quote_screened.append(market)
            elif any(token_id in quotes_by_token for token_id in tokens):
                drop_reason_counts["low_quality_batch_quote"] += 1
                if market_id:
                    market_drop_reason[market_id] = "low_quality_batch_quote"
            else:
                drop_reason_counts["no_batch_quote"] += 1
                if market_id:
                    market_drop_reason[market_id] = "no_batch_quote"
        return (
            sorted(quote_screened, key=lambda market: _batch_quote_rank_key(market, quality_quotes_by_token)),
            drop_reason_counts,
            market_drop_reason,
        )

    def _market_bundle_from_token_data(
        self,
        *,
        market: dict[str, Any],
        tokens: list[str],
        token_data: dict[str, dict[str, Any]],
        market_info: dict[str, Any],
        token_quote_block_reason_counts: Counter[str] | dict[str, int] | None = None,
    ) -> dict[str, Any]:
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
            "token_quote_block_reason_counts": _positive_count_mapping(token_quote_block_reason_counts),
        }

    def _collect_market_bundle_full(
        self,
        market: dict[str, Any],
        *,
        quote_book_freshness_stats: _QuoteBookFreshnessStats | None = None,
        endpoint_call_counts: Counter[str] | None = None,
        endpoint_error_counts: Counter[str] | None = None,
        endpoint_error_samples: dict[str, list[dict[str, str]]] | None = None,
        schema_miss_counts: Counter[str] | None = None,
    ) -> dict[str, Any]:
        raw_tokens = market.get("clob_token_ids", [])
        tokens: list[str] = []
        for raw in raw_tokens if isinstance(raw_tokens, list) else []:
            token_id = str(raw).strip()
            if token_id and token_id not in tokens:
                tokens.append(token_id)

        condition_id = str(market.get("condition_id", ""))
        trades = []
        if condition_id:
            self._record_endpoint_call(endpoint_call_counts, "get_trades")
            trades = self._safe_call(
                lambda: self.client.get_trades(condition_id, limit=50),
                [],
                endpoint="get_trades",
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
            )
        market_info = {}
        if condition_id:
            self._record_endpoint_call(endpoint_call_counts, "get_clob_market_info")
            market_info = self._safe_call(
                lambda: self.client.get_clob_market_info(condition_id),
                {},
                endpoint="get_clob_market_info",
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
            )
        if not isinstance(market_info, dict):
            self._record_schema_miss(schema_miss_counts, "get_clob_market_info")
            market_info = {}

        token_data: dict[str, dict[str, Any]] = {}
        token_quote_block_reason_counts: Counter[str] = Counter()
        quote_book_row_issue_counts: list[set[str]] = []
        quote_book_row_ages_seconds: list[float] = []

        def _safe_token_call(endpoint: str, fn, default):
            before = endpoint_error_counts.get(endpoint, 0) if endpoint_error_counts is not None else 0
            value = self._safe_call(
                fn,
                default,
                endpoint=endpoint,
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
            )
            after = endpoint_error_counts.get(endpoint, 0) if endpoint_error_counts is not None else before
            if after > before:
                token_quote_block_reason_counts[f"endpoint_error:{endpoint}"] += after - before
            return value

        for token_id in tokens:
            self._record_endpoint_call(endpoint_call_counts, "get_book")
            request_timestamp = dt.datetime.now(tz=dt.timezone.utc).timestamp()
            book = _safe_token_call("get_book", lambda: self.client.get_book(token_id), None)
            received_timestamp = dt.datetime.now(tz=dt.timezone.utc).timestamp()
            if not isinstance(book, dict):
                if book is not None:
                    self._record_schema_miss(schema_miss_counts, "get_book")
                    token_quote_block_reason_counts["schema_miss:get_book"] += 1
                continue
            book = _book_with_collection_timestamps(
                book,
                requested_at=request_timestamp,
                received_at=received_timestamp,
            )
            quote_block_reason = _book_quote_block_reason(book)
            if quote_block_reason is not None:
                token_quote_block_reason_counts[quote_block_reason] += 1
                continue
            row_issues, row_age = _assess_quote_book_timestamp_health(
                book,
                as_of_timestamp=received_timestamp,
            )
            quote_book_row_issue_counts.append(row_issues)
            quote_book_row_ages_seconds.append(row_age)
            freshness_block_reason = _blocking_quote_book_freshness_reason(row_issues)
            if freshness_block_reason is not None:
                token_quote_block_reason_counts[freshness_block_reason] += 1
                continue

            self._record_endpoint_call(endpoint_call_counts, "get_midpoint")
            midpoint_raw = _safe_token_call("get_midpoint", lambda: self.client.get_midpoint(token_id), None)
            midpoint, midpoint_block_reason = _quote_probability_float_with_block_reason(midpoint_raw)
            if midpoint is None:
                if midpoint_raw is not None:
                    if midpoint_block_reason == "schema_miss":
                        self._record_schema_miss(schema_miss_counts, "get_midpoint")
                    token_quote_block_reason_counts[f"{midpoint_block_reason}:get_midpoint"] += 1
                continue
            self._record_endpoint_call(endpoint_call_counts, "get_price")
            price_raw = _safe_token_call("get_price", lambda: self.client.get_price(token_id, side="BUY"), None)
            price, price_block_reason = _quote_probability_float_with_block_reason(price_raw)
            if price is None:
                if price_raw is not None:
                    if price_block_reason == "schema_miss":
                        self._record_schema_miss(schema_miss_counts, "get_price")
                    token_quote_block_reason_counts[f"{price_block_reason}:get_price"] += 1
                continue
            self._record_endpoint_call(endpoint_call_counts, "get_spread")
            spread_raw = _safe_token_call("get_spread", lambda: self.client.get_spread(token_id), None)
            spread, spread_block_reason = _quote_probability_float_with_block_reason(spread_raw)
            if spread is None:
                if spread_raw is not None:
                    if spread_block_reason == "schema_miss":
                        self._record_schema_miss(schema_miss_counts, "get_spread")
                    token_quote_block_reason_counts[f"{spread_block_reason}:get_spread"] += 1
                continue

            token_data[token_id] = {
                "book": book,
                "market_info": market_info,
                "midpoint": midpoint,
                "price": price,
                "spread": spread,
                "trades": trades if isinstance(trades, list) else [],
            }

        if quote_book_freshness_stats is not None:
            quote_book_freshness_stats.add_bundle(
                row_issue_counts=quote_book_row_issue_counts,
                row_ages_seconds=quote_book_row_ages_seconds,
            )

        return self._market_bundle_from_token_data(
            market=market,
            tokens=tokens,
            token_data=token_data,
            market_info=market_info,
            token_quote_block_reason_counts=token_quote_block_reason_counts,
        )

    def _collect_market_bundle_book_only(
        self,
        market: dict[str, Any],
        *,
        quote_book_freshness_stats: _QuoteBookFreshnessStats | None = None,
        endpoint_call_counts: Counter[str] | None = None,
        endpoint_error_counts: Counter[str] | None = None,
        endpoint_error_samples: dict[str, list[dict[str, str]]] | None = None,
        schema_miss_counts: Counter[str] | None = None,
    ) -> dict[str, Any]:
        raw_tokens = market.get("clob_token_ids", [])
        tokens: list[str] = []
        for raw in raw_tokens if isinstance(raw_tokens, list) else []:
            token_id = str(raw).strip()
            if token_id and token_id not in tokens:
                tokens.append(token_id)

        token_data: dict[str, dict[str, Any]] = {}
        token_quote_block_reason_counts: Counter[str] = Counter()
        quote_book_row_issue_counts: list[set[str]] = []
        quote_book_row_ages_seconds: list[float] = []
        for token_id in tokens:
            self._record_endpoint_call(endpoint_call_counts, "get_book")
            request_timestamp = dt.datetime.now(tz=dt.timezone.utc).timestamp()
            book = self._safe_call(
                lambda: self.client.get_book(token_id),
                None,
                endpoint="get_book",
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
            )
            received_timestamp = dt.datetime.now(tz=dt.timezone.utc).timestamp()
            if not isinstance(book, dict):
                if book is not None:
                    self._record_schema_miss(schema_miss_counts, "get_book")
                continue
            book = _book_with_collection_timestamps(
                book,
                requested_at=request_timestamp,
                received_at=received_timestamp,
            )
            quote_block_reason = _book_quote_block_reason(book)
            if quote_block_reason is not None:
                token_quote_block_reason_counts[quote_block_reason] += 1
                continue
            row_issues, row_age = _assess_quote_book_timestamp_health(
                book,
                as_of_timestamp=received_timestamp,
            )
            quote_book_row_issue_counts.append(row_issues)
            quote_book_row_ages_seconds.append(row_age)
            freshness_block_reason = _blocking_quote_book_freshness_reason(row_issues)
            if freshness_block_reason is not None:
                token_quote_block_reason_counts[freshness_block_reason] += 1
                continue
            midpoint, price, spread = _derive_book_prices(book)
            if midpoint <= 0.0 or price <= 0.0:
                token_quote_block_reason_counts["invalid_executable_quote"] += 1
                continue
            token_data[token_id] = {
                "book": book,
                "market_info": {},
                "midpoint": midpoint,
                "price": price,
                "spread": spread,
                "trades": [],
            }

        if quote_book_freshness_stats is not None:
            quote_book_freshness_stats.add_bundle(
                row_issue_counts=quote_book_row_issue_counts,
                row_ages_seconds=quote_book_row_ages_seconds,
            )

        return self._market_bundle_from_token_data(
            market=market,
            tokens=tokens,
            token_data=token_data,
            market_info={},
            token_quote_block_reason_counts=token_quote_block_reason_counts,
        )

    def collect_market_bundle(self, market: dict[str, Any]) -> dict[str, Any]:
        return self._collect_market_bundle_full(market)

    def _collection_mode_for_ingest(self, *, wide_mode: bool) -> str:
        if type(self).collect_market_bundle is not PolymarketIngestor.collect_market_bundle:
            return "custom"
        return "book_only" if wide_mode else "full"

    def _collect_bundle_for_ingest(
        self,
        market: dict[str, Any],
        *,
        wide_mode: bool,
        quote_book_freshness_stats: _QuoteBookFreshnessStats | None = None,
        endpoint_call_counts: Counter[str],
        endpoint_error_counts: Counter[str],
        endpoint_error_samples: dict[str, list[dict[str, str]]],
        schema_miss_counts: Counter[str],
    ) -> dict[str, Any]:
        if type(self).collect_market_bundle is not PolymarketIngestor.collect_market_bundle:
            return self.collect_market_bundle(market)
        if wide_mode:
            return self._collect_market_bundle_book_only(
                market,
                quote_book_freshness_stats=quote_book_freshness_stats,
                endpoint_call_counts=endpoint_call_counts,
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
                schema_miss_counts=schema_miss_counts,
            )
        return self._collect_market_bundle_full(
            market,
            quote_book_freshness_stats=quote_book_freshness_stats,
            endpoint_call_counts=endpoint_call_counts,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
        )

    def ingest(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.ingest_with_report(limit=limit).bundles

    def ingest_with_report(
        self,
        limit: int = 50,
        *,
        discovery_limit: int | None = None,
        book_probe_limit: int | None = None,
        book_probe_chunk_size: int | None = None,
        book_probe_chunk_sleep_seconds: float | None = None,
    ) -> IngestReport:
        if discovery_limit is not None or book_probe_limit is not None:
            return self._ingest_wide_target(
                limit=limit,
                discovery_limit=discovery_limit,
                book_probe_limit=book_probe_limit,
                book_probe_chunk_size=book_probe_chunk_size,
                book_probe_chunk_sleep_seconds=book_probe_chunk_sleep_seconds,
            )
        if self._should_use_legacy_discovery_for_ingest():
            discovery = self._discovery_report_for_ingest(limit=limit)
            return self._collect_ingest_report_from_discovery(discovery=discovery, limit=limit)
        return self._ingest_usable_target(limit=limit)

    def _ingest_usable_target(self, limit: int) -> IngestReport:
        target = _usable_target(limit)
        source_budget = _source_candidate_budget(target)
        candidate_budget = source_budget * 2
        gamma_pagination = _new_gamma_pagination_state(source_budget, client=self.client)
        endpoint_call_counts: Counter[str] = Counter()
        endpoint_error_counts: Counter[str] = Counter()
        endpoint_error_samples: dict[str, list[dict[str, str]]] = {}
        schema_miss_counts: Counter[str] = Counter()
        collection_mode = self._collection_mode_for_ingest(wide_mode=False)
        quote_book_freshness_stats = _QuoteBookFreshnessStats()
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
                collection_mode=collection_mode,
                endpoint_call_counts={},
                endpoint_error_samples={},
                **_gamma_telemetry_from_state(gamma_pagination),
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

            token_mapping_block_reason = _market_token_mapping_block_reason(market)
            if token_mapping_block_reason is not None:
                drop_reason_counts[token_mapping_block_reason] += 1
                return True
            if not _usable_token_ids(market):
                drop_reason_counts["no_clob_token_ids"] += 1
                return True

            book_probe_attempts += 1
            try:
                bundle = self._collect_bundle_for_ingest(
                    market,
                    wide_mode=False,
                    quote_book_freshness_stats=quote_book_freshness_stats,
                    endpoint_call_counts=endpoint_call_counts,
                    endpoint_error_counts=endpoint_error_counts,
                    endpoint_error_samples=endpoint_error_samples,
                    schema_miss_counts=schema_miss_counts,
                )
            except Exception:
                drop_reason_counts["bundle_collection_error"] += 1
                return True
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                drop_reason_counts[_drop_reason_for_empty_bundle(bundle)] += 1
                return True
            bundles.append(bundle)
            return len(bundles) < target

        stop_primary = False
        for market_page in self._iter_recent_event_market_pages(
            limit=source_budget,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
        ):
            for market in market_page:
                if not consider_market(market, "recent_event"):
                    stop_primary = True
                    break
            if stop_primary:
                break
        for market_page in self._iter_gamma_pages(
            source="markets",
            limit=source_budget,
            state=gamma_pagination,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
        ):
            for market in market_page:
                if not consider_market(market, "primary"):
                    stop_primary = True
                    break
            if stop_primary:
                break

        events_called = False
        if len(bundles) < target and candidate_rows_seen < candidate_budget:
            events_called = True
            stop_events = False
            for event_page in self._iter_gamma_pages(
                source="events",
                limit=source_budget,
                state=gamma_pagination,
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
                schema_miss_counts=schema_miss_counts,
            ):
                for event in event_page:
                    event_markets = event.get("markets", []) if isinstance(event.get("markets"), list) else []
                    for raw in event_markets:
                        if not isinstance(raw, dict):
                            continue
                        market = self.client.parse_market(raw)
                        if not consider_market(market, "event"):
                            stop_events = True
                            break
                    if stop_events or len(bundles) >= target or candidate_rows_seen >= candidate_budget:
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
            gamma_telemetry=_gamma_telemetry_from_state(gamma_pagination),
            collection_mode=collection_mode,
            endpoint_call_counts=endpoint_call_counts,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
            quote_book_freshness_stats=quote_book_freshness_stats,
        )

    def _ingest_wide_target(
        self,
        *,
        limit: int,
        discovery_limit: int | None,
        book_probe_limit: int | None,
        book_probe_chunk_size: int | None,
        book_probe_chunk_sleep_seconds: float | None,
    ) -> IngestReport:
        target = _usable_target(limit)
        discovery_budget = _usable_target(discovery_limit if discovery_limit is not None else _source_candidate_budget(target))
        if target > 0 and discovery_budget <= 0:
            discovery_budget = _source_candidate_budget(target)
        book_probe_budget = _usable_target(book_probe_limit if book_probe_limit is not None else target)
        probe_chunk_size = _sanitize_book_probe_chunk_size(book_probe_chunk_size)
        probe_chunk_sleep_seconds = _sanitize_book_probe_chunk_sleep_seconds(book_probe_chunk_sleep_seconds)
        gamma_pagination = _new_gamma_pagination_state(discovery_budget, client=self.client)
        endpoint_call_counts: Counter[str] = Counter()
        endpoint_error_counts: Counter[str] = Counter()
        endpoint_error_samples: dict[str, list[dict[str, str]]] = {}
        schema_miss_counts: Counter[str] = Counter()
        collection_mode = self._collection_mode_for_ingest(wide_mode=True)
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
                discovery_candidate_budget=discovery_budget,
                discovery_wide_mode_enabled=True,
                discovery_book_probe_budget=book_probe_budget,
                collection_mode=collection_mode,
                endpoint_call_counts={},
                endpoint_error_samples={},
                **_gamma_telemetry_from_state(gamma_pagination),
            )

        discovered: dict[str, dict[str, Any]] = {}
        source_by_market_id: dict[str, str] = {}
        drop_reason_counts: Counter[str] = Counter()
        primary_count = 0
        event_count = 0
        duplicate_count = 0
        candidate_rows_seen = 0
        quote_book_freshness_stats = _QuoteBookFreshnessStats()
        manifest_generated_at = dt.datetime.now(dt.UTC).isoformat()
        discovery_manifest_by_key: dict[str, dict[str, Any]] = {}
        probe_manifest_by_key: dict[str, dict[str, Any]] = {}

        def record_market(market: dict[str, Any], source: str) -> bool:
            nonlocal primary_count
            nonlocal event_count
            nonlocal duplicate_count
            nonlocal candidate_rows_seen
            if candidate_rows_seen >= discovery_budget:
                return False
            candidate_rows_seen += 1
            key = _market_key(market)
            if not key:
                manifest_key = f"keyless:{candidate_rows_seen}"
                row = _new_discovery_manifest_row(
                    market,
                    source=source,
                    source_classification=source,
                    generated_at=manifest_generated_at,
                    prefilter_status="skipped",
                )
                row["prefilter_block_reason"] = "missing_market_identifier"
                discovery_manifest_by_key[manifest_key] = row
                drop_reason_counts["missing_market_identifier"] += 1
                return True
            if key in discovered:
                duplicate_count += 1
                return True
            discovered[key] = market
            source_by_market_id[key] = source
            discovery_manifest_by_key[key] = _new_discovery_manifest_row(
                market,
                source=source,
                source_classification=source,
                generated_at=manifest_generated_at,
                prefilter_status="discovered",
            )
            if source == "primary":
                primary_count += 1
            else:
                event_count += 1
            return candidate_rows_seen < discovery_budget

        stop_primary = False
        for market_page in self._iter_recent_event_market_pages(
            limit=discovery_budget,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
        ):
            for market in market_page:
                if not record_market(market, "recent_event"):
                    stop_primary = True
                    break
            if stop_primary or candidate_rows_seen >= discovery_budget:
                break
        for market_page in self._iter_gamma_pages(
            source="markets",
            limit=discovery_budget,
            state=gamma_pagination,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
        ):
            for market in market_page:
                if not record_market(market, "primary"):
                    stop_primary = True
                    break
            if stop_primary or candidate_rows_seen >= discovery_budget:
                break

        events_called = False
        if candidate_rows_seen < discovery_budget:
            events_called = True
            stop_events = False
            for event_page in self._iter_gamma_pages(
                source="events",
                limit=discovery_budget,
                state=gamma_pagination,
                endpoint_error_counts=endpoint_error_counts,
                endpoint_error_samples=endpoint_error_samples,
                schema_miss_counts=schema_miss_counts,
            ):
                for event in event_page:
                    event_markets = event.get("markets", []) if isinstance(event.get("markets"), list) else []
                    for raw in event_markets:
                        if not isinstance(raw, dict):
                            continue
                        market = self.client.parse_market(raw)
                        if not record_market(market, "event"):
                            stop_events = True
                            break
                    if stop_events or candidate_rows_seen >= discovery_budget:
                        stop_events = True
                        break
                if stop_events or candidate_rows_seen >= discovery_budget:
                    break

        prefiltered: list[dict[str, Any]] = []
        for market in sorted(discovered.values(), key=_cheap_probe_rank_key):
            manifest_key = _market_key(market)
            discovery_manifest_row = discovery_manifest_by_key.get(manifest_key)
            token_mapping_block_reason = _market_token_mapping_block_reason(market)
            if token_mapping_block_reason is not None:
                drop_reason_counts[token_mapping_block_reason] += 1
                if discovery_manifest_row is not None:
                    discovery_manifest_row["prefilter_status"] = "skipped"
                    discovery_manifest_row["prefilter_block_reason"] = token_mapping_block_reason
                continue
            if not _usable_token_ids(market):
                drop_reason_counts["no_clob_token_ids"] += 1
                if discovery_manifest_row is not None:
                    discovery_manifest_row["prefilter_status"] = "skipped"
                    discovery_manifest_row["prefilter_block_reason"] = "no_clob_token_ids"
                continue
            if discovery_manifest_row is not None:
                discovery_manifest_row["prefilter_status"] = "passed"
            probe_manifest_by_key[manifest_key] = _new_probe_manifest_row(
                market,
                source=source_by_market_id.get(manifest_key, "unknown"),
                source_classification=source_by_market_id.get(manifest_key, "unknown"),
                generated_at=manifest_generated_at,
                probe_status="unprobed",
            )
            prefiltered.append(market)

        bundles: list[dict[str, Any]] = []
        prefiltered, batch_quote_drop_reason_counts, batch_quote_drop_reason_by_market = self._batch_quote_screen(
            prefiltered,
            endpoint_call_counts=endpoint_call_counts,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
        )
        drop_reason_counts.update(batch_quote_drop_reason_counts)
        for market_id, reason in batch_quote_drop_reason_by_market.items():
            probe_manifest_row = probe_manifest_by_key.get(market_id)
            if probe_manifest_row is not None:
                probe_manifest_row["probe_status"] = "skipped"
                probe_manifest_row["probe_block_reason"] = reason
        book_probe_attempts = 0
        book_probe_pause_count = 0
        for market in prefiltered:
            if len(bundles) >= target or book_probe_attempts >= book_probe_budget:
                break
            if (
                book_probe_attempts > 0
                and probe_chunk_size > 0
                and probe_chunk_sleep_seconds > 0.0
                and book_probe_attempts % probe_chunk_size == 0
            ):
                _sleep_book_probe_pause(probe_chunk_sleep_seconds)
                book_probe_pause_count += 1
            book_probe_attempts += 1
            manifest_key = _market_key(market)
            probe_manifest_row = probe_manifest_by_key.get(manifest_key)
            if probe_manifest_row is not None:
                probe_manifest_row["probe_status"] = "probed"
            try:
                bundle = self._collect_bundle_for_ingest(
                    market,
                    wide_mode=True,
                    quote_book_freshness_stats=quote_book_freshness_stats,
                    endpoint_call_counts=endpoint_call_counts,
                    endpoint_error_counts=endpoint_error_counts,
                    endpoint_error_samples=endpoint_error_samples,
                    schema_miss_counts=schema_miss_counts,
                )
            except Exception:
                drop_reason_counts["bundle_collection_error"] += 1
                if probe_manifest_row is not None:
                    probe_manifest_row["probe_status"] = "failed"
                    probe_manifest_row["probe_block_reason"] = "bundle_collection_error"
                continue
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                drop_reason = _drop_reason_for_empty_bundle(bundle)
                drop_reason_counts[drop_reason] += 1
                if probe_manifest_row is not None:
                    probe_manifest_row["probe_status"] = "failed"
                    probe_manifest_row["probe_block_reason"] = drop_reason
                continue
            if probe_manifest_row is not None:
                probe_manifest_row["probe_status"] = "usable"
            bundles.append(bundle)

        book_probe_budget_exhausted = bool(
            len(bundles) < target
            and book_probe_budget > 0
            and book_probe_attempts >= book_probe_budget
            and len(prefiltered) > book_probe_attempts
        )
        coverage_unprobed_prefiltered_count = max(0, len(prefiltered) - book_probe_attempts)
        coverage_gap_reason_counts: Counter[str] = Counter()
        if len(bundles) >= target and coverage_unprobed_prefiltered_count > 0:
            coverage_gap_reason_counts["usable_target_reached_before_prefilter_exhausted"] += 1
        if book_probe_budget_exhausted:
            coverage_gap_reason_counts["book_probe_budget_reached_before_prefilter_exhausted"] += 1
        return self._finalize_ingest_report(
            bundles=bundles,
            target=target,
            candidate_budget=discovery_budget,
            candidate_rows_seen=candidate_rows_seen,
            primary_count=primary_count,
            event_count=event_count,
            discovered_total=len(source_by_market_id),
            duplicate_count=duplicate_count,
            book_probe_attempts=book_probe_attempts,
            drop_reason_counts=drop_reason_counts,
            source_by_market_id=source_by_market_id,
            events_called=events_called,
            gamma_telemetry=_gamma_telemetry_from_state(gamma_pagination),
            wide_mode_enabled=True,
            prefilter_passed_count=len(prefiltered),
            book_probe_budget=book_probe_budget,
            book_probe_budget_exhausted=book_probe_budget_exhausted,
            book_probe_chunk_size=probe_chunk_size,
            book_probe_pause_count=book_probe_pause_count,
            collection_mode=collection_mode,
            endpoint_call_counts=endpoint_call_counts,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
            quote_book_freshness_stats=quote_book_freshness_stats,
            sampling_mode="coverage_aware_budgeted",
            market_limit_role="usable_bundle_target_not_universe_cap",
            coverage_unprobed_prefiltered_count=coverage_unprobed_prefiltered_count,
            coverage_gap_reason_counts=coverage_gap_reason_counts,
            discovery_manifest_rows=tuple(discovery_manifest_by_key[key] for key in sorted(discovery_manifest_by_key)),
            probe_manifest_rows=tuple(probe_manifest_by_key[key] for key in sorted(probe_manifest_by_key)),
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
        endpoint_call_counts: Counter[str] = Counter()
        endpoint_error_counts: Counter[str] = Counter()
        endpoint_error_samples: dict[str, list[dict[str, str]]] = {}
        schema_miss_counts: Counter[str] = Counter()
        collection_mode = self._collection_mode_for_ingest(wide_mode=False)
        quote_book_freshness_stats = _QuoteBookFreshnessStats()
        book_probe_attempts = 0
        candidate_rows_seen = 0
        for market in discovery.markets:
            if len(bundles) >= target:
                break
            candidate_rows_seen += 1
            token_mapping_block_reason = _market_token_mapping_block_reason(market)
            if token_mapping_block_reason is not None:
                drop_reason_counts[token_mapping_block_reason] += 1
                continue
            if not _usable_token_ids(market):
                drop_reason_counts["no_clob_token_ids"] += 1
                continue
            book_probe_attempts += 1
            try:
                bundle = self._collect_bundle_for_ingest(
                    market,
                    wide_mode=False,
                    quote_book_freshness_stats=quote_book_freshness_stats,
                    endpoint_call_counts=endpoint_call_counts,
                    endpoint_error_counts=endpoint_error_counts,
                    endpoint_error_samples=endpoint_error_samples,
                    schema_miss_counts=schema_miss_counts,
                )
            except Exception:
                drop_reason_counts["bundle_collection_error"] += 1
                continue
            if not isinstance(bundle.get("token_data"), dict) or not bundle.get("token_data"):
                drop_reason_counts[_drop_reason_for_empty_bundle(bundle)] += 1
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
            gamma_telemetry=_gamma_telemetry_from_report(discovery),
            collection_mode=collection_mode,
            endpoint_call_counts=endpoint_call_counts,
            endpoint_error_counts=endpoint_error_counts,
            endpoint_error_samples=endpoint_error_samples,
            schema_miss_counts=schema_miss_counts,
            quote_book_freshness_stats=quote_book_freshness_stats,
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
        gamma_telemetry: dict[str, Any] | None = None,
        wide_mode_enabled: bool = False,
        prefilter_passed_count: int = 0,
        book_probe_budget: int = 0,
        book_probe_budget_exhausted: bool = False,
        book_probe_chunk_size: int = 0,
        book_probe_pause_count: int = 0,
        collection_mode: str = "",
        endpoint_call_counts: Counter[str] | dict[str, int] | None = None,
        endpoint_error_counts: Counter[str] | dict[str, int] | None = None,
        endpoint_error_samples: dict[str, list[dict[str, str]]] | None = None,
        schema_miss_counts: Counter[str] | dict[str, int] | None = None,
        sampling_mode: str = "",
        market_limit_role: str = "",
        coverage_unprobed_prefiltered_count: int = 0,
        coverage_gap_reason_counts: Counter[str] | dict[str, int] | None = None,
        discovery_manifest_rows: tuple[dict[str, Any], ...] = (),
        probe_manifest_rows: tuple[dict[str, Any], ...] = (),
        quote_book_freshness_stats: _QuoteBookFreshnessStats | None = None,
    ) -> IngestReport:
        quote_book_freshness_stats = quote_book_freshness_stats or _QuoteBookFreshnessStats()
        shortfall = max(0, target - len(bundles))
        candidate_budget_exhausted = bool(candidate_budget > 0 and candidate_rows_seen >= candidate_budget)
        budget_exhausted = bool(shortfall and candidate_budget_exhausted)
        exhaustion_reason_counts: Counter[str] = Counter()
        if shortfall:
            if book_probe_budget_exhausted:
                exhaustion_reason_counts["book_probe_budget_exhausted"] += 1
            elif budget_exhausted:
                exhaustion_reason_counts["candidate_budget_exhausted"] += 1
            elif events_called:
                exhaustion_reason_counts["event_candidates_exhausted"] += 1
            else:
                exhaustion_reason_counts["primary_candidates_exhausted"] += 1
        coverage_gaps = Counter(_positive_count_mapping(coverage_gap_reason_counts))
        if candidate_budget_exhausted:
            coverage_gaps["candidate_budget_reached"] += 1

        discovery_universe_complete, discovery_universe_stop_reason, discovery_universe_blockers = _discover_universe_readiness(
            shortfall=shortfall,
            gamma_telemetry=gamma_telemetry or {},
            coverage_gap_reason_counts=coverage_gaps,
            endpoint_error_counts=endpoint_error_counts,
            schema_miss_counts=schema_miss_counts,
            exhaustion_reason_counts=exhaustion_reason_counts,
        )

        endpoint_errors = _positive_count_mapping(endpoint_error_counts)
        schema_misses = _positive_count_mapping(schema_miss_counts)
        degradation_reasons = tuple(
            [f"endpoint_error:{endpoint}" for endpoint in sorted(endpoint_errors)]
            + [f"schema_miss:{endpoint}" for endpoint in sorted(schema_misses)]
        )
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
            discovery_wide_mode_enabled=wide_mode_enabled,
            discovery_prefilter_passed_count=max(0, int(prefilter_passed_count)),
            discovery_book_probe_budget=max(0, int(book_probe_budget)),
            discovery_book_probe_budget_exhausted=book_probe_budget_exhausted,
            discovery_book_probe_chunk_size=max(0, int(book_probe_chunk_size)),
            discovery_book_probe_pause_count=max(0, int(book_probe_pause_count)),
            discovery_usable_bundle_shortfall=shortfall,
            discovery_budget_exhausted=budget_exhausted,
            discovery_exhaustion_reason_counts={
                reason: exhaustion_reason_counts[reason] for reason in sorted(exhaustion_reason_counts)
            },
            collection_mode=str(collection_mode or "").strip(),
            endpoint_call_counts=_positive_count_mapping(endpoint_call_counts),
            endpoint_error_counts=endpoint_errors,
            endpoint_error_samples=_freeze_endpoint_error_samples(endpoint_error_samples),
            schema_miss_counts=schema_misses,
            degraded=bool(degradation_reasons),
            degradation_reasons=degradation_reasons,
            discovery_sampling_mode=str(sampling_mode or "").strip(),
            discovery_market_limit_role=str(market_limit_role or "").strip(),
            discovery_coverage_candidate_budget_exhausted=candidate_budget_exhausted,
            discovery_coverage_discovered_ratio=_safe_ratio(discovered_total, candidate_budget),
            discovery_coverage_prefilter_ratio=_safe_ratio(prefilter_passed_count, discovered_total),
            discovery_coverage_book_probe_ratio=_safe_ratio(book_probe_attempts, prefilter_passed_count),
            discovery_coverage_unprobed_prefiltered_count=max(0, int(coverage_unprobed_prefiltered_count)),
            discovery_coverage_gap_reason_counts={
                reason: coverage_gaps[reason] for reason in sorted(coverage_gaps)
            },
            discovery_universe_complete=discovery_universe_complete,
            discovery_universe_stop_reason=discovery_universe_stop_reason,
            discovery_universe_blockers=discovery_universe_blockers,
            discovery_manifest_rows=tuple(_coerce_manifest_rows(discovery_manifest_rows)),
            probe_manifest_rows=tuple(_coerce_manifest_rows(probe_manifest_rows)),
            discovery_manifest_ready=_manifest_ready(
                discovery_manifest_rows,
                ("market_id", "generated_at", "prefilter_status", "manifest_candidate_key"),
            ),
            probe_manifest_ready=_manifest_ready(
                probe_manifest_rows,
                ("market_id", "generated_at", "probe_status", "manifest_candidate_key"),
            ),
            quote_book_freshness_row_count=quote_book_freshness_stats.row_count,
            quote_book_freshness_bundle_count=quote_book_freshness_stats.bundle_count,
            quote_book_freshness_row_issue_counts=_positive_count_mapping(
                quote_book_freshness_stats.row_issue_counts
            ),
            quote_book_freshness_bundle_issue_counts=_positive_count_mapping(
                quote_book_freshness_stats.bundle_issue_counts
            ),
            quote_book_freshness_max_age_seconds=quote_book_freshness_stats.max_age_seconds,
            quote_book_freshness_staleness_threshold_seconds=_QUOTE_BOOK_FRESHNESS_STALE_SECONDS,
            quote_book_freshness_ready=quote_book_freshness_stats.is_ready,
            **(gamma_telemetry or {}),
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
