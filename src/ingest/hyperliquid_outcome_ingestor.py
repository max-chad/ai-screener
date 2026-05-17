from __future__ import annotations

import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from src.clients.hyperliquid_client import HyperliquidClient, HyperliquidInfoResult, Json
from src.venues.hyperliquid_outcome_parser import parse_hyperliquid_outcome_description
from src.venues.models import NormalizedOrderBook, OutcomeContractKey


@dataclass(slots=True, frozen=True)
class HyperliquidOutcomeRow:
    contract_key: OutcomeContractKey
    book: NormalizedOrderBook | None
    executable_evidence: bool
    block_reason: str | None = None


@dataclass(slots=True, frozen=True)
class HyperliquidOutcomeIngestReport:
    rows: list[HyperliquidOutcomeRow]
    hyperliquid_outcomes_seen: int
    hyperliquid_outcomes_parse_failed: int
    hyperliquid_books_valid: int
    hyperliquid_books_one_sided: int
    hyperliquid_books_schema_miss: int
    hyperliquid_books_crossed: int = 0
    hyperliquid_books_stale: int = 0
    hyperliquid_books_future: int = 0
    hyperliquid_book_block_reason_counts: dict[str, int] = field(default_factory=dict)
    endpoint_error_counts: dict[str, int] = field(default_factory=dict)
    schema_miss_counts: dict[str, int] = field(default_factory=dict)
    hyperliquid_degraded: bool = False
    hyperliquid_degradation_reasons: tuple[str, ...] = ()
    hyperliquid_outcomes_parse_success: int = 0
    hyperliquid_outcome_parse_failure_reason_counts: dict[str, int] = field(default_factory=dict)
    hyperliquid_outcome_parse_failure_samples: tuple[str, ...] = ()
    hyperliquid_all_mids_reference_key_count: int = 0


@dataclass(slots=True)
class HyperliquidOutcomeIngestor:
    """Observe-only Hyperliquid HIP-4 outcome normalizer.

    This layer intentionally fetches only public ``/info`` data via
    ``HyperliquidClient``. It builds deterministic outcome identities and
    executable orderbook evidence, but does not generate signals, submit orders,
    use ``allMids`` as executable evidence, or touch runtime policy.
    """

    client: HyperliquidClient
    sides: tuple[int, ...] = (0, 1)
    settlement_source: str = "hyperliquid_outcome_meta"
    now_ms: int | None = None
    max_book_age_ms: int = 120_000
    reference_diagnostics_enabled: bool = False

    def ingest(self) -> HyperliquidOutcomeIngestReport:
        endpoint_errors: Counter[str] = Counter()
        schema_misses: Counter[str] = Counter()
        degradation_reasons: Counter[str] = Counter()
        rows: list[HyperliquidOutcomeRow] = []
        outcomes_seen = 0
        parse_failed = 0
        parse_success = 0
        parse_failure_reasons: Counter[str] = Counter()
        parse_failure_samples: list[str] = []
        all_mids_reference_key_count = 0
        books_valid = 0
        books_one_sided = 0
        books_schema_miss = 0
        books_crossed = 0
        books_stale = 0
        books_future = 0
        book_block_reasons: Counter[str] = Counter()
        now_ms = self.now_ms if self.now_ms is not None else int(time.time() * 1000)

        meta_result = self.client.outcome_meta()
        _merge_result_telemetry(meta_result, endpoint_errors, schema_misses, degradation_reasons)
        if self.reference_diagnostics_enabled:
            mids_result = self.client.all_mids()
            _merge_result_telemetry(mids_result, endpoint_errors, schema_misses, degradation_reasons)
            all_mids_reference_key_count = _all_mids_reference_key_count(mids_result.payload)
        if meta_result.degraded:
            return HyperliquidOutcomeIngestReport(
                rows=[],
                hyperliquid_outcomes_seen=0,
                hyperliquid_outcomes_parse_failed=0,
                hyperliquid_books_valid=0,
                hyperliquid_books_one_sided=0,
                hyperliquid_books_schema_miss=0,
                endpoint_error_counts=_positive_counts(endpoint_errors),
                schema_miss_counts=_positive_counts(schema_misses),
                hyperliquid_degraded=True,
                hyperliquid_degradation_reasons=_reason_tuple(degradation_reasons),
                hyperliquid_all_mids_reference_key_count=all_mids_reference_key_count,
            )

        outcomes = _extract_outcomes(meta_result.payload)
        if outcomes is None:
            schema_misses["outcomeMeta.outcomes"] += 1
            degradation_reasons["schema_miss:outcomeMeta.outcomes"] += 1
            return HyperliquidOutcomeIngestReport(
                rows=[],
                hyperliquid_outcomes_seen=0,
                hyperliquid_outcomes_parse_failed=0,
                hyperliquid_books_valid=0,
                hyperliquid_books_one_sided=0,
                hyperliquid_books_schema_miss=0,
                endpoint_error_counts=_positive_counts(endpoint_errors),
                schema_miss_counts=_positive_counts(schema_misses),
                hyperliquid_degraded=True,
                hyperliquid_degradation_reasons=_reason_tuple(degradation_reasons),
                hyperliquid_all_mids_reference_key_count=all_mids_reference_key_count,
            )

        outcomes_seen = len(outcomes)
        for outcome in outcomes:
            outcome_id = _extract_outcome_id(outcome)
            description = _extract_description(outcome)
            if outcome_id is None or not description:
                parse_failed += 1
                parse_failure_reasons["missing_outcome_id_or_description"] += 1
                if len(parse_failure_samples) < 5:
                    parse_failure_samples.append(description or "<missing_description>")
                degradation_reasons["outcome_description_parse_failed"] += 1
                continue
            try:
                spec = parse_hyperliquid_outcome_description(description)
            except ValueError:
                parse_failed += 1
                parse_failure_reasons[_parse_failure_label(description)] += 1
                if len(parse_failure_samples) < 5:
                    parse_failure_samples.append(description)
                degradation_reasons["outcome_description_parse_failed"] += 1
                continue

            parse_success += 1
            normalized_event_id = _normalized_event_id(spec.underlying, description)
            for side in self.sides:
                key = OutcomeContractKey.for_hyperliquid_outcome(
                    outcome_id=outcome_id,
                    side=side,
                    normalized_event_id=normalized_event_id,
                    underlying=spec.underlying,
                    expiry_ts_utc=spec.expiry_ts_utc,
                    target_price=spec.target_price,
                    settlement_source=self.settlement_source,
                    contract_class=spec.contract_class,
                )
                book_result = self.client.l2_book(_book_coin_for_outcome_side(outcome_id, side))
                _merge_result_telemetry(book_result, endpoint_errors, schema_misses, degradation_reasons)
                if book_result.degraded:
                    books_schema_miss += _schema_miss_increment(book_result)
                    rows.append(
                        HyperliquidOutcomeRow(
                            contract_key=key,
                            book=None,
                            executable_evidence=False,
                            block_reason=_first_reason(book_result.degradation_reasons)
                            or "hyperliquid_book_degraded",
                        )
                    )
                    continue

                book = _normalized_book_from_l2_payload(
                    payload=book_result.payload,
                    asset_id=str(key.asset_id or ""),
                )
                if book is None:
                    schema_misses["l2Book.levels"] += 1
                    degradation_reasons["schema_miss:l2Book.levels"] += 1
                    books_schema_miss += 1
                    rows.append(
                        HyperliquidOutcomeRow(
                            contract_key=key,
                            book=None,
                            executable_evidence=False,
                            block_reason="schema_miss:l2Book.levels",
                        )
                    )
                    continue
                if not book.is_two_sided:
                    reason = book.signal_block_reason or "book_blocked"
                    if reason == "crossed_book":
                        books_crossed += 1
                    else:
                        books_one_sided += 1
                    book_block_reasons[reason] += 1
                    degradation_reasons[reason] += 1
                    rows.append(
                        HyperliquidOutcomeRow(
                            contract_key=key,
                            book=book,
                            executable_evidence=False,
                            block_reason=reason,
                        )
                    )
                    continue
                if _book_is_future(book.snapshot_ts_ms, now_ms=now_ms):
                    reason = "future_book_timestamp"
                    books_future += 1
                    book_block_reasons[reason] += 1
                    degradation_reasons[reason] += 1
                    rows.append(
                        HyperliquidOutcomeRow(
                            contract_key=key,
                            book=book,
                            executable_evidence=False,
                            block_reason=reason,
                        )
                    )
                    continue
                if _book_is_stale(book.snapshot_ts_ms, now_ms=now_ms, max_age_ms=self.max_book_age_ms):
                    reason = "stale_book_timestamp"
                    books_stale += 1
                    book_block_reasons[reason] += 1
                    degradation_reasons[reason] += 1
                    rows.append(
                        HyperliquidOutcomeRow(
                            contract_key=key,
                            book=book,
                            executable_evidence=False,
                            block_reason=reason,
                        )
                    )
                    continue
                books_valid += 1
                rows.append(
                    HyperliquidOutcomeRow(
                        contract_key=key,
                        book=book,
                        executable_evidence=True,
                    )
                )

        degraded = bool(
            endpoint_errors
            or schema_misses
            or parse_failed
            or books_one_sided
            or books_crossed
            or books_stale
            or books_future
            or books_schema_miss
        )
        return HyperliquidOutcomeIngestReport(
            rows=rows,
            hyperliquid_outcomes_seen=outcomes_seen,
            hyperliquid_outcomes_parse_failed=parse_failed,
            hyperliquid_books_valid=books_valid,
            hyperliquid_books_one_sided=books_one_sided,
            hyperliquid_books_schema_miss=books_schema_miss,
            hyperliquid_books_crossed=books_crossed,
            hyperliquid_books_stale=books_stale,
            hyperliquid_books_future=books_future,
            hyperliquid_book_block_reason_counts=_positive_counts(book_block_reasons),
            endpoint_error_counts=_positive_counts(endpoint_errors),
            schema_miss_counts=_positive_counts(schema_misses),
            hyperliquid_degraded=degraded,
            hyperliquid_degradation_reasons=_reason_tuple(degradation_reasons),
            hyperliquid_outcomes_parse_success=parse_success,
            hyperliquid_outcome_parse_failure_reason_counts=_positive_counts(parse_failure_reasons),
            hyperliquid_outcome_parse_failure_samples=tuple(parse_failure_samples),
            hyperliquid_all_mids_reference_key_count=all_mids_reference_key_count,
        )


def _all_mids_reference_key_count(payload: Json) -> int:
    if isinstance(payload, Mapping):
        mids = payload.get("mids")
        if isinstance(mids, Mapping):
            return len(mids)
        return len(payload)
    return 0


def _parse_failure_label(description: str) -> str:
    if not description:
        return "empty_description"
    if "|" not in description or ":" not in description:
        return "non_machine_readable_description"
    return "invalid_machine_readable_description"


def _extract_outcomes(payload: Json) -> list[Mapping[str, Any]] | None:
    if not isinstance(payload, Mapping):
        return None
    outcomes = payload.get("outcomes")
    if not isinstance(outcomes, list):
        return None
    valid: list[Mapping[str, Any]] = []
    for outcome in outcomes:
        if isinstance(outcome, Mapping):
            valid.append(outcome)
    return valid


def _extract_outcome_id(outcome: Mapping[str, Any]) -> int | None:
    raw = outcome.get("id", outcome.get("outcomeId", outcome.get("outcome_id", outcome.get("outcome"))))
    if isinstance(raw, bool):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _extract_description(outcome: Mapping[str, Any]) -> str:
    raw = outcome.get("description", outcome.get("desc", ""))
    return str(raw or "").strip()


def _normalized_event_id(underlying: str, description: str) -> str:
    parts = dict(_iter_description_fields(description))
    expiry = parts.get("expiry", "unknown")
    target = parts.get("targetPrice", "unknown")
    period = parts.get("period", "unknown")
    return f"hyperliquid:{underlying}:{expiry}:{target}:{period}"


def _book_coin_for_outcome_side(outcome_id: int, side: int) -> str:
    """Return Hyperliquid's official HIP-4 outcome-side spot coin identifier."""

    if side not in (0, 1):
        raise ValueError("Hyperliquid outcome side must be 0 or 1")
    if outcome_id < 0:
        raise ValueError("Hyperliquid outcome_id must be non-negative")
    return f"#{10 * outcome_id + side}"


def _iter_description_fields(description: str) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = []
    for raw in description.split("|"):
        if ":" not in raw:
            continue
        key, value = raw.split(":", 1)
        fields.append((key.strip(), value.strip()))
    return fields


def _normalized_book_from_l2_payload(*, payload: Json, asset_id: str) -> NormalizedOrderBook | None:
    if not isinstance(payload, Mapping):
        return None
    levels = payload.get("levels")
    if not isinstance(levels, Sequence) or isinstance(levels, (str, bytes)) or len(levels) < 2:
        return None
    bids = levels[0]
    asks = levels[1]
    if not isinstance(bids, list) or not isinstance(asks, list):
        return None
    return NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=asset_id,
        bids=bids,
        asks=asks,
        snapshot_ts_ms=_extract_snapshot_ts_ms(payload),
    )


def _extract_snapshot_ts_ms(payload: Mapping[str, Any]) -> int:
    raw = payload.get("time", payload.get("timestamp", payload.get("ts", 0)))
    if isinstance(raw, bool):
        return 0
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 0
    return max(0, value)


def _book_is_future(snapshot_ts_ms: int, *, now_ms: int) -> bool:
    if snapshot_ts_ms <= 0:
        return False
    return snapshot_ts_ms > now_ms


def _book_is_stale(snapshot_ts_ms: int, *, now_ms: int, max_age_ms: int) -> bool:
    if max_age_ms <= 0:
        return False
    if snapshot_ts_ms <= 0:
        return True
    age_ms = now_ms - snapshot_ts_ms
    return age_ms > max_age_ms


def _merge_result_telemetry(
    result: HyperliquidInfoResult,
    endpoint_errors: Counter[str],
    schema_misses: Counter[str],
    degradation_reasons: Counter[str],
) -> None:
    for key, value in (result.endpoint_error_counts or {}).items():
        endpoint_errors[str(key)] += max(0, int(value))
    for key, value in (result.schema_miss_counts or {}).items():
        schema_misses[str(key)] += max(0, int(value))
    for reason in result.degradation_reasons:
        normalized = str(reason or "").strip()
        if normalized:
            degradation_reasons[normalized] += 1


def _schema_miss_increment(result: HyperliquidInfoResult) -> int:
    total = sum(max(0, int(value)) for value in (result.schema_miss_counts or {}).values())
    return total if total > 0 else int(result.degraded)


def _first_reason(reasons: tuple[str, ...]) -> str | None:
    for reason in reasons:
        normalized = str(reason or "").strip()
        if normalized:
            return normalized
    return None


def _positive_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}


def _reason_tuple(counter: Counter[str]) -> tuple[str, ...]:
    return tuple(key for key in sorted(counter) if counter[key] > 0)
