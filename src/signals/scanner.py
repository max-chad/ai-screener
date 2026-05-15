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
    scan_family_counts: dict[str, int] = field(default_factory=dict)
    scan_source_counts: dict[str, int] = field(default_factory=dict)
    data_mode_blocked_count: int = 0
    data_mode_blocked_family_counts: dict[str, int] = field(default_factory=dict)
    data_mode_blocked_reason_counts: dict[str, int] = field(default_factory=dict)
    quote_book_freshness_row_count: int = 0
    quote_book_freshness_bundle_count: int = 0
    quote_book_freshness_row_issue_counts: dict[str, int] = field(default_factory=dict)
    quote_book_freshness_bundle_issue_counts: dict[str, int] = field(default_factory=dict)
    quote_book_freshness_max_age_seconds: float = 0.0
    quote_book_freshness_staleness_threshold_seconds: float = 0.0
    quote_book_freshness_ready: bool = False
    polymarket_outcome_parity_scanned_row_count: int = 0
    polymarket_outcome_parity_scanned_market_count: int = 0
    polymarket_outcome_parity_no_edge_row_count: int = 0
    polymarket_outcome_parity_no_edge_reason_counts: dict[str, int] | None = None
    polymarket_outcome_parity_scan_max_abs_gap_bps: float = 0.0
    polymarket_outcome_parity_scan_total_book_depth_notional: float = 0.0
    polymarket_outcome_parity_scan_source_type_counts: dict[str, int] = field(default_factory=dict)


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


def _coerce_text_tuple(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    values: list[str] = []
    for item in raw:
        value = _coerce_text(item)
        if value:
            values.append(value)
    return tuple(values)


def _coerce_float(raw: Any, default: float = 0.0) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _coerce_manifest_rows(raw: Any) -> tuple[dict[str, Any], ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    rows: list[dict[str, Any]] = []
    for row in raw:
        if isinstance(row, dict):
            rows.append(dict(row))
    return tuple(rows)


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


def _polymarket_outcome_parity_scan_diagnostics(features: list[Any]) -> dict[str, Any]:
    def _has_outcome_index(feature: Any) -> bool:
        raw = getattr(feature, "outcome_index", -1)
        try:
            return int(raw) >= 0
        except (TypeError, ValueError):
            return False

    rows = [
        feature
        for feature in features
        if getattr(feature, "token_id", "")
        and _has_outcome_index(feature)
        and len(tuple(getattr(feature, "clob_token_ids", ()) or ())) >= 2
    ]
    market_ids = {str(getattr(feature, "market_id", "") or "").strip() for feature in rows}
    market_ids.discard("")
    source_counts: Counter[str] = Counter()
    max_abs_gap_bps = 0.0
    total_depth = 0.0
    no_edge_count = 0
    no_edge_reason_counts: Counter[str] = Counter()
    for feature in rows:
        gap = abs(_coerce_float(getattr(feature, "outcome_parity_gap_bps", 0.0), 0.0))
        max_abs_gap_bps = max(max_abs_gap_bps, gap)
        depth = max(0.0, _coerce_float(getattr(feature, "book_depth_notional", 0.0), 0.0))
        total_depth += depth
        if gap < 30.0:
            no_edge_count += 1
            if gap <= 0.0:
                no_edge_reason_counts["zero_executable_parity_gap"] += 1
            else:
                no_edge_reason_counts["below_min_edge_threshold"] += 1
            if not tuple(getattr(feature, "bid_book_levels", ()) or ()):
                no_edge_reason_counts["missing_bid_book_levels"] += 1
            if not tuple(getattr(feature, "ask_book_levels", ()) or ()):
                no_edge_reason_counts["missing_ask_book_levels"] += 1
            if depth <= 0.0:
                no_edge_reason_counts["zero_book_depth"] += 1
        source = _coerce_text(getattr(feature, "source_type", "missing")) or "missing"
        source_counts[source] += 1
    return {
        "polymarket_outcome_parity_scanned_row_count": len(rows),
        "polymarket_outcome_parity_scanned_market_count": len(market_ids),
        "polymarket_outcome_parity_no_edge_row_count": no_edge_count,
        "polymarket_outcome_parity_no_edge_reason_counts": {
            key: no_edge_reason_counts[key] for key in sorted(no_edge_reason_counts)
        },
        "polymarket_outcome_parity_scan_max_abs_gap_bps": round(max_abs_gap_bps, 6),
        "polymarket_outcome_parity_scan_total_book_depth_notional": round(total_depth, 6),
        "polymarket_outcome_parity_scan_source_type_counts": {key: source_counts[key] for key in sorted(source_counts)},
    }


_TRADE_DEPENDENT_FAMILIES = frozenset({"momentum_exhaustion_reversal"})


def _data_mode_block_reason(row: dict[str, Any], *, collection_mode: str) -> str:
    family = str(row.get("family", "")).strip()
    mode = collection_mode.strip().lower()
    if mode == "book_only" and family in _TRADE_DEPENDENT_FAMILIES:
        return "requires_trades_in_book_only"
    return ""


def _apply_data_mode_gates(
    rows: list[dict[str, Any]],
    *,
    collection_mode: str,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, int]]:
    kept: list[dict[str, Any]] = []
    family_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    for row in rows:
        reason = _data_mode_block_reason(row, collection_mode=collection_mode)
        family = str(row.get("family", "")).strip() or "unknown"
        if reason:
            family_counts[family] += 1
            reason_counts[reason] += 1
            continue
        row = dict(row)
        row.setdefault("data_mode_status", "usable")
        row.setdefault("collection_mode", collection_mode.strip())
        kept.append(row)
    return (
        kept,
        {key: family_counts[key] for key in sorted(family_counts)},
        {key: reason_counts[key] for key in sorted(reason_counts)},
    )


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
    last_ingest_bundles: list[dict] = field(default_factory=list)

    def scan(
        self,
        limit: int = 50,
        *,
        discovery_limit: int | None = None,
        book_probe_limit: int | None = None,
        book_probe_chunk_size: int | None = None,
        book_probe_chunk_sleep_seconds: float | None = None,
    ) -> list[dict]:
        ingest_report = None
        ingest_with_report = getattr(self.ingestor, "ingest_with_report", None)
        if _should_use_ingest_with_report(self.ingestor, ingest_with_report):
            if (
                discovery_limit is not None
                or book_probe_limit is not None
                or book_probe_chunk_size is not None
                or book_probe_chunk_sleep_seconds is not None
            ):
                ingest_report = ingest_with_report(
                    limit=limit,
                    discovery_limit=discovery_limit,
                    book_probe_limit=book_probe_limit,
                    book_probe_chunk_size=book_probe_chunk_size,
                    book_probe_chunk_sleep_seconds=book_probe_chunk_sleep_seconds,
                )
            else:
                ingest_report = ingest_with_report(limit=limit)
            bundles = list(getattr(ingest_report, "bundles", []) or [])
        else:
            bundles = self.ingestor.ingest(limit=limit)
        self.last_ingest_bundles = [dict(bundle) for bundle in bundles if isinstance(bundle, dict)]
        features = parse_market_features(bundles)
        features = annotate_feature_semantics(features, self.semantic_pipeline)
        features = annotate_claim_graph(features)
        features = annotate_structural_relations(features)
        hypotheses = generate_hypotheses(features)
        structural_rows = generate_structural_monitor_rows(features)
        semantic_risk_rows = generate_semantic_risk_monitor_rows(features)
        rows = [*hypotheses, *structural_rows, *semantic_risk_rows]
        collection_mode = _coerce_text(getattr(ingest_report, "collection_mode", ""))
        rows, data_mode_blocked_family_counts, data_mode_blocked_reason_counts = _apply_data_mode_gates(
            rows,
            collection_mode=collection_mode,
        )
        source_by_market_id = getattr(ingest_report, "source_by_market_id", {}) if ingest_report is not None else {}
        if not isinstance(source_by_market_id, dict):
            source_by_market_id = {}
        parity_scan_diagnostics = _polymarket_outcome_parity_scan_diagnostics(features)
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
            discovery_book_probe_chunk_size=_coerce_int(
                getattr(ingest_report, "discovery_book_probe_chunk_size", 0)
            ),
            discovery_book_probe_pause_count=_coerce_int(
                getattr(ingest_report, "discovery_book_probe_pause_count", 0)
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
            discovery_gamma_pagination_mode=str(
                getattr(ingest_report, "discovery_gamma_pagination_mode", "offset") or "offset"
            ).strip(),
            discovery_gamma_keyset_missing_cursor_count=_coerce_int(
                getattr(ingest_report, "discovery_gamma_keyset_missing_cursor_count", 0)
            ),
            discovery_gamma_keyset_duplicate_cursor_count=_coerce_int(
                getattr(ingest_report, "discovery_gamma_keyset_duplicate_cursor_count", 0)
            ),
            collection_mode=collection_mode,
            endpoint_call_counts=_coerce_count_mapping(
                getattr(ingest_report, "endpoint_call_counts", {})
            ),
            endpoint_error_counts=_coerce_count_mapping(
                getattr(ingest_report, "endpoint_error_counts", {})
            ),
            endpoint_error_samples=getattr(ingest_report, "endpoint_error_samples", {}) or {},
            schema_miss_counts=_coerce_count_mapping(
                getattr(ingest_report, "schema_miss_counts", {})
            ),
            degraded=_coerce_bool(getattr(ingest_report, "degraded", False)),
            degradation_reasons=_coerce_text_tuple(getattr(ingest_report, "degradation_reasons", ())),
            discovery_sampling_mode=str(getattr(ingest_report, "discovery_sampling_mode", "") or "").strip(),
            discovery_market_limit_role=str(getattr(ingest_report, "discovery_market_limit_role", "") or "").strip(),
            discovery_coverage_candidate_budget_exhausted=_coerce_bool(
                getattr(ingest_report, "discovery_coverage_candidate_budget_exhausted", False)
            ),
            discovery_coverage_discovered_ratio=float(
                getattr(ingest_report, "discovery_coverage_discovered_ratio", 0.0) or 0.0
            ),
            discovery_coverage_prefilter_ratio=float(
                getattr(ingest_report, "discovery_coverage_prefilter_ratio", 0.0) or 0.0
            ),
            discovery_coverage_book_probe_ratio=float(
                getattr(ingest_report, "discovery_coverage_book_probe_ratio", 0.0) or 0.0
            ),
            discovery_coverage_unprobed_prefiltered_count=_coerce_int(
                getattr(ingest_report, "discovery_coverage_unprobed_prefiltered_count", 0)
            ),
            discovery_coverage_gap_reason_counts=_coerce_count_mapping(
                getattr(ingest_report, "discovery_coverage_gap_reason_counts", {})
            ),
            discovery_universe_complete=_coerce_bool(
                getattr(ingest_report, "discovery_universe_complete", False)
            ),
            discovery_universe_stop_reason=_coerce_text(
                getattr(ingest_report, "discovery_universe_stop_reason", "")
            ),
            discovery_universe_blockers=_coerce_text_tuple(
                getattr(ingest_report, "discovery_universe_blockers", ())
            ),
            discovery_manifest_rows=_coerce_manifest_rows(
                getattr(ingest_report, "discovery_manifest_rows", ())
            ),
            probe_manifest_rows=_coerce_manifest_rows(
                getattr(ingest_report, "probe_manifest_rows", ())
            ),
            discovery_manifest_ready=_coerce_bool(
                getattr(ingest_report, "discovery_manifest_ready", False)
            ),
            probe_manifest_ready=_coerce_bool(
                getattr(ingest_report, "probe_manifest_ready", False)
            ),
            scan_family_counts=_count_by_field(rows, "family"),
            scan_source_counts=_source_counts(rows, {str(k): str(v) for k, v in source_by_market_id.items()}),
            data_mode_blocked_count=sum(data_mode_blocked_family_counts.values()),
            data_mode_blocked_family_counts=data_mode_blocked_family_counts,
            data_mode_blocked_reason_counts=data_mode_blocked_reason_counts,
            quote_book_freshness_row_count=_coerce_int(
                getattr(ingest_report, "quote_book_freshness_row_count", 0)
            ),
            quote_book_freshness_bundle_count=_coerce_int(
                getattr(ingest_report, "quote_book_freshness_bundle_count", 0)
            ),
            quote_book_freshness_row_issue_counts=_coerce_count_mapping(
                getattr(ingest_report, "quote_book_freshness_row_issue_counts", {})
            ),
            quote_book_freshness_bundle_issue_counts=_coerce_count_mapping(
                getattr(ingest_report, "quote_book_freshness_bundle_issue_counts", {})
            ),
            quote_book_freshness_max_age_seconds=_coerce_float(
                getattr(ingest_report, "quote_book_freshness_max_age_seconds", 0.0),
                0.0,
            ),
            quote_book_freshness_staleness_threshold_seconds=_coerce_float(
                getattr(ingest_report, "quote_book_freshness_staleness_threshold_seconds", 0.0),
                0.0,
            ),
            quote_book_freshness_ready=_coerce_bool(
                getattr(ingest_report, "quote_book_freshness_ready", False)
            ),
            polymarket_outcome_parity_scanned_row_count=parity_scan_diagnostics[
                "polymarket_outcome_parity_scanned_row_count"
            ],
            polymarket_outcome_parity_scanned_market_count=parity_scan_diagnostics[
                "polymarket_outcome_parity_scanned_market_count"
            ],
            polymarket_outcome_parity_no_edge_row_count=parity_scan_diagnostics[
                "polymarket_outcome_parity_no_edge_row_count"
            ],
            polymarket_outcome_parity_no_edge_reason_counts=parity_scan_diagnostics[
                "polymarket_outcome_parity_no_edge_reason_counts"
            ],
            polymarket_outcome_parity_scan_max_abs_gap_bps=parity_scan_diagnostics[
                "polymarket_outcome_parity_scan_max_abs_gap_bps"
            ],
            polymarket_outcome_parity_scan_total_book_depth_notional=parity_scan_diagnostics[
                "polymarket_outcome_parity_scan_total_book_depth_notional"
            ],
            polymarket_outcome_parity_scan_source_type_counts=parity_scan_diagnostics[
                "polymarket_outcome_parity_scan_source_type_counts"
            ],
        )
        return rows
