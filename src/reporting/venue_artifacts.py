from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeRow
from src.venues.models import NormalizedOutcomeMarket
from src.venues.polymarket_adapter import polymarket_bundle_to_outcome_markets


def build_venue_evidence_artifact(
    *,
    polymarket_bundles: Iterable[Mapping[str, Any]],
    hyperliquid_report: HyperliquidOutcomeIngestReport | None = None,
) -> dict[str, Any]:
    """Build an offline/advisory multi-venue evidence artifact.

    The artifact is a normalized evidence view only. It intentionally has no
    runtime policy hooks and treats Hyperliquid ``allMids`` as non-executable.
    """

    rows = normalize_venue_evidence_rows(
        polymarket_bundles=polymarket_bundles,
        hyperliquid_report=hyperliquid_report,
    )

    artifact_rows = [row.to_artifact_dict() for row in rows]
    venue_counts: Counter[str] = Counter()
    executable_counts: Counter[str] = Counter()
    blocked_counts: Counter[str] = Counter()
    for row in rows:
        venue = row.contract_key.venue
        venue_counts[venue] += 1
        if row.executable_evidence:
            executable_counts[venue] += 1
        elif row.quote_block_reason:
            blocked_counts[row.quote_block_reason] += 1

    payload: dict[str, Any] = {
        "schema": "venue_evidence_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "all_mids_executable_evidence": False,
        "rows": artifact_rows,
        "venue_counts": _positive_counts(venue_counts),
        "executable_evidence_counts": _positive_counts(executable_counts),
        "blocked_counts": _positive_counts(blocked_counts),
    }
    if hyperliquid_report is not None:
        payload.update(
            {
                "hyperliquid_degraded": hyperliquid_report.hyperliquid_degraded,
                "hyperliquid_endpoint_error_counts": dict(hyperliquid_report.endpoint_error_counts),
                "hyperliquid_schema_miss_counts": dict(hyperliquid_report.schema_miss_counts),
                "hyperliquid_degradation_reasons": list(hyperliquid_report.hyperliquid_degradation_reasons),
                "hyperliquid_outcomes_seen": hyperliquid_report.hyperliquid_outcomes_seen,
                "hyperliquid_books_valid": hyperliquid_report.hyperliquid_books_valid,
                "hyperliquid_books_one_sided": hyperliquid_report.hyperliquid_books_one_sided,
                "hyperliquid_books_schema_miss": hyperliquid_report.hyperliquid_books_schema_miss,
            }
        )
    return payload


def normalize_venue_evidence_rows(
    *,
    polymarket_bundles: Iterable[Mapping[str, Any]],
    hyperliquid_report: HyperliquidOutcomeIngestReport | None = None,
) -> list[NormalizedOutcomeMarket]:
    """Return normalized advisory evidence rows without building a JSON artifact."""

    rows: list[NormalizedOutcomeMarket] = []
    for bundle in polymarket_bundles:
        rows.extend(polymarket_bundle_to_outcome_markets(bundle))
    if hyperliquid_report is not None:
        rows.extend(_hyperliquid_rows_to_markets(hyperliquid_report.rows))
    return rows


def _hyperliquid_rows_to_markets(rows: Iterable[HyperliquidOutcomeRow]) -> list[NormalizedOutcomeMarket]:
    normalized: list[NormalizedOutcomeMarket] = []
    for row in rows:
        normalized.append(
            NormalizedOutcomeMarket.from_contract_key(
                contract_key=row.contract_key,
                book=row.book,
                rules_text=_hyperliquid_rules_text(row.contract_key),
                rules_source="hyperliquid.outcomeMeta",
                quote_block_reason=row.block_reason,
            )
        )
    return normalized


def _hyperliquid_rules_text(contract_key: Any) -> str:
    return "|".join(
        (
            f"class:{contract_key.contract_class or ''}",
            f"underlying:{contract_key.underlying or ''}",
            f"expiry_ts_utc:{contract_key.expiry_ts_utc if contract_key.expiry_ts_utc is not None else ''}",
            f"target_price:{contract_key.target_price if contract_key.target_price is not None else ''}",
            f"settlement_source:{contract_key.settlement_source or ''}",
        )
    )


def _positive_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: counter[key] for key in sorted(counter) if counter[key] > 0}
