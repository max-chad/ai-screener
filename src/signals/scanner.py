from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Protocol

from src.semantics.claim_graph import annotate_claim_graph
from src.semantics.dspy_pipeline import annotate_feature_semantics
from src.signals.hypothesis_engine import generate_hypotheses
from src.signals.scenario_parser import parse_market_features
from src.strategies.semantic_risk_monitor import generate_semantic_risk_monitor_rows
from src.strategies.structural_monitor import annotate_structural_relations, generate_structural_monitor_rows


class IngestorProtocol(Protocol):
    def ingest(self, limit: int = 50) -> list[dict]:
        ...


@dataclass(slots=True, frozen=True)
class ScanReport:
    discovery_markets_primary_count: int = 0
    discovery_markets_event_count: int = 0
    discovery_discovered_total: int = 0
    discovery_usable_bundle_total: int = 0
    discovery_drop_reason_counts: dict[str, int] = field(default_factory=dict)
    discovery_usable_bundle_target: int = 0
    discovery_candidate_budget: int = 0
    discovery_candidate_rows_seen: int = 0
    discovery_duplicate_market_count: int = 0
    discovery_book_probe_attempts: int = 0
    discovery_wide_mode_enabled: bool = False
    discovery_prefilter_passed_count: int = 0
    discovery_book_probe_budget: int = 0
    discovery_book_probe_budget_exhausted: bool = False
    discovery_usable_bundle_shortfall: int = 0
    discovery_budget_exhausted: bool = False
    discovery_exhaustion_reason_counts: dict[str, int] = field(default_factory=dict)
    discovery_gamma_pagination_enabled: bool = False
    discovery_gamma_page_size: int = 0
    discovery_gamma_markets_pages_fetched: int = 0
    discovery_gamma_events_pages_fetched: int = 0
    discovery_gamma_market_offsets: tuple[int, ...] = field(default_factory=tuple)
    discovery_gamma_event_offsets: tuple[int, ...] = field(default_factory=tuple)
    collection_mode: str = ""
    endpoint_call_counts: dict[str, int] = field(default_factory=dict)
    scan_family_counts: dict[str, int] = field(default_factory=dict)
    scan_source_counts: dict[str, int] = field(default_factory=dict)


def _count_by_field(rows: list[dict], field_name: str) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for row in rows:
        value = str(row.get(field_name, "")).strip()
        if value:
            counts[value] += 1
    return {key: counts[key] for key in sorted(counts)}


def _coerce_count_mapping(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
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


def _coerce_int(raw: Any, default: int = 0) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return max(0, value)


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


def _coerce_text(raw: Any) -> str:
    return str(raw or "").strip()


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


def _source_counts(rows: list[dict], source_by_market_id: dict[str, str]) -> dict[str, int]:
    if not source_by_market_id:
        return {}
    counts: Counter[str] = Counter()
    for row in rows:
        market_id = str(row.get("market_id", "")).strip()
        source = str(source_by_market_id.get(market_id, "unknown")).strip() or "unknown"
        counts[source] += 1
    return {key: counts[key] for key in sorted(counts)}


def _should_use_ingest_with_report(ingestor: IngestorProtocol, ingest_with_report: Any) -> bool:
    if not callable(ingest_with_report):
        return False
    instance_dict = getattr(ingestor, "__dict__", {})
    if isinstance(instance_dict, dict) and "ingest_with_report" in instance_dict:
        return True
    ingestor_type = type(ingestor)
    if "ingest_with_report" in vars(ingestor_type):
        return True
    return "ingest" not in vars(ingestor_type)


@dataclass(slots=True)
class InefficiencyScanner:
    ingestor: IngestorProtocol
    semantic_pipeline: Any | None = None
    last_scan_report: ScanReport | None = None

    def scan(
        self,
        limit: int = 50,
        *,
        discovery_limit: int | None = None,
        book_probe_limit: int | None = None,
    ) -> list[dict]:
        ingest_report = None
        ingest_with_report = getattr(self.ingestor, "ingest_with_report", None)
        if _should_use_ingest_with_report(self.ingestor, ingest_with_report):
            if discovery_limit is not None or book_probe_limit is not None:
                ingest_report = ingest_with_report(
                    limit=limit,
                    discovery_limit=discovery_limit,
                    book_probe_limit=book_probe_limit,
                )
            else:
                ingest_report = ingest_with_report(limit=limit)
            bundles = list(getattr(ingest_report, "bundles", []) or [])
        else:
            bundles = self.ingestor.ingest(limit=limit)
        features = parse_market_features(bundles)
        features = annotate_feature_semantics(features, self.semantic_pipeline)
        features = annotate_claim_graph(features)
        features = annotate_structural_relations(features)
        hypotheses = generate_hypotheses(features)
        structural_rows = generate_structural_monitor_rows(features)
        semantic_risk_rows = generate_semantic_risk_monitor_rows(features)
        rows = [*hypotheses, *structural_rows, *semantic_risk_rows]
        source_by_market_id = getattr(ingest_report, "source_by_market_id", {}) if ingest_report is not None else {}
        if not isinstance(source_by_market_id, dict):
            source_by_market_id = {}
        self.last_scan_report = ScanReport(
            discovery_markets_primary_count=_coerce_int(
                getattr(ingest_report, "discovery_markets_primary_count", 0)
            ),
            discovery_markets_event_count=_coerce_int(
                getattr(ingest_report, "discovery_markets_event_count", 0)
            ),
            discovery_discovered_total=_coerce_int(
                getattr(ingest_report, "discovery_discovered_total", 0)
            ),
            discovery_usable_bundle_total=_coerce_int(
                getattr(ingest_report, "discovery_usable_bundle_total", len(bundles)),
                default=len(bundles),
            ),
            discovery_drop_reason_counts=_coerce_count_mapping(
                getattr(ingest_report, "discovery_drop_reason_counts", {})
            ),
            discovery_usable_bundle_target=_coerce_int(
                getattr(ingest_report, "discovery_usable_bundle_target", 0)
            ),
            discovery_candidate_budget=_coerce_int(
                getattr(ingest_report, "discovery_candidate_budget", 0)
            ),
            discovery_candidate_rows_seen=_coerce_int(
                getattr(ingest_report, "discovery_candidate_rows_seen", 0)
            ),
            discovery_duplicate_market_count=_coerce_int(
                getattr(ingest_report, "discovery_duplicate_market_count", 0)
            ),
            discovery_book_probe_attempts=_coerce_int(
                getattr(ingest_report, "discovery_book_probe_attempts", 0)
            ),
            discovery_wide_mode_enabled=_coerce_bool(
                getattr(ingest_report, "discovery_wide_mode_enabled", False)
            ),
            discovery_prefilter_passed_count=_coerce_int(
                getattr(ingest_report, "discovery_prefilter_passed_count", 0)
            ),
            discovery_book_probe_budget=_coerce_int(
                getattr(ingest_report, "discovery_book_probe_budget", 0)
            ),
            discovery_book_probe_budget_exhausted=_coerce_bool(
                getattr(ingest_report, "discovery_book_probe_budget_exhausted", False)
            ),
            discovery_usable_bundle_shortfall=_coerce_int(
                getattr(ingest_report, "discovery_usable_bundle_shortfall", 0)
            ),
            discovery_budget_exhausted=_coerce_bool(
                getattr(ingest_report, "discovery_budget_exhausted", False)
            ),
            discovery_exhaustion_reason_counts=_coerce_count_mapping(
                getattr(ingest_report, "discovery_exhaustion_reason_counts", {})
            ),
            discovery_gamma_pagination_enabled=_coerce_bool(
                getattr(ingest_report, "discovery_gamma_pagination_enabled", False)
            ),
            discovery_gamma_page_size=_coerce_int(
                getattr(ingest_report, "discovery_gamma_page_size", 0)
            ),
            discovery_gamma_markets_pages_fetched=_coerce_int(
                getattr(ingest_report, "discovery_gamma_markets_pages_fetched", 0)
            ),
            discovery_gamma_events_pages_fetched=_coerce_int(
                getattr(ingest_report, "discovery_gamma_events_pages_fetched", 0)
            ),
            discovery_gamma_market_offsets=_coerce_offsets(
                getattr(ingest_report, "discovery_gamma_market_offsets", ())
            ),
            discovery_gamma_event_offsets=_coerce_offsets(
                getattr(ingest_report, "discovery_gamma_event_offsets", ())
            ),
            collection_mode=_coerce_text(getattr(ingest_report, "collection_mode", "")),
            endpoint_call_counts=_coerce_count_mapping(
                getattr(ingest_report, "endpoint_call_counts", {})
            ),
            scan_family_counts=_count_by_field(rows, "family"),
            scan_source_counts=_source_counts(rows, {str(k): str(v) for k, v in source_by_market_id.items()}),
        )
        return rows
