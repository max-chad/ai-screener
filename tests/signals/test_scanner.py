from dataclasses import dataclass

from src.ingest.polymarket_ingestor import IngestReport
from src.signals.scanner import InefficiencyScanner


@dataclass(slots=True)
class DummyIngestor:
    bundles: list[dict]

    def ingest(self, limit: int = 50) -> list[dict]:
        return self.bundles[:limit]


class ReportIngestor:
    def __init__(self, report: IngestReport) -> None:
        self.report = report
        self.called_limits: list[int] = []

    def ingest_with_report(self, limit: int = 50) -> IngestReport:
        self.called_limits.append(limit)
        return self.report

    def ingest(self, limit: int = 50) -> list[dict]:
        raise AssertionError("scanner should prefer ingest_with_report when available")


class WideReportIngestor:
    def __init__(self, report: IngestReport) -> None:
        self.report = report
        self.calls: list[dict[str, int | None]] = []

    def ingest_with_report(
        self,
        limit: int = 50,
        *,
        discovery_limit: int | None = None,
        book_probe_limit: int | None = None,
        book_probe_chunk_size: int | None = None,
        book_probe_chunk_sleep_seconds: float | None = None,
    ) -> IngestReport:
        self.calls.append(
            {
                "limit": limit,
                "discovery_limit": discovery_limit,
                "book_probe_limit": book_probe_limit,
                "book_probe_chunk_size": book_probe_chunk_size,
                "book_probe_chunk_sleep_seconds": book_probe_chunk_sleep_seconds,
            }
        )
        return self.report

    def ingest(self, limit: int = 50) -> list[dict]:
        raise AssertionError("scanner should prefer ingest_with_report when available")


class BaseReportIngestor:
    def ingest_with_report(self, limit: int = 50) -> IngestReport:
        raise AssertionError("inherited report path should not bypass an ingest override")

    def ingest(self, limit: int = 50) -> list[dict]:
        raise AssertionError("base ingest should not be called")


class IngestOnlyOverride(BaseReportIngestor):
    def __init__(self, bundles: list[dict]) -> None:
        self.bundles = bundles
        self.called_limits: list[int] = []

    def ingest(self, limit: int = 50) -> list[dict]:
        self.called_limits.append(limit)
        return self.bundles[:limit]


def test_scanner_records_scan_report_from_ingestor_report() -> None:
    bundles = [
        {
            "market": {"id": "m-primary", "outcome_prices": ["0.53", "0.49"], "clob_token_ids": ["tok-primary"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {"id": "m-event", "outcome_prices": ["0.54", "0.48"], "clob_token_ids": ["tok-event"]},
            "midpoint": 0.51,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.51, 900]], "asks": [[0.52, 100]]},
            "trades": [{"side": "buy", "price": 0.51, "size": 50}],
        },
    ]
    ingest_report = IngestReport(
        bundles=bundles,
        discovery_markets_primary_count=1,
        discovery_markets_event_count=2,
        discovery_discovered_total=3,
        discovery_usable_bundle_total=2,
        discovery_drop_reason_counts={"no_usable_book": 1},
        source_by_market_id={"m-primary": "primary", "m-event": "event"},
        discovery_usable_bundle_target=4,
        discovery_candidate_budget=12,
        discovery_candidate_rows_seen=8,
        discovery_duplicate_market_count=1,
        discovery_book_probe_attempts=3,
        discovery_usable_bundle_shortfall=2,
        discovery_budget_exhausted=True,
        discovery_exhaustion_reason_counts={"candidate_budget_exhausted": 1},
        quote_book_freshness_row_count=2,
        quote_book_freshness_bundle_count=2,
        quote_book_freshness_row_issue_counts={"missing_quote_book_timestamp": 1},
        quote_book_freshness_bundle_issue_counts={"missing_quote_book_timestamp": 1},
        quote_book_freshness_max_age_seconds=180.0,
        quote_book_freshness_staleness_threshold_seconds=120.0,
        quote_book_freshness_ready=False,
    )
    ingestor = ReportIngestor(report=ingest_report)

    scanner = InefficiencyScanner(ingestor=ingestor)
    rows = scanner.scan(limit=7)

    assert ingestor.called_limits == [7]
    assert scanner.last_scan_report is not None
    assert scanner.last_scan_report.discovery_markets_primary_count == 1
    assert scanner.last_scan_report.discovery_markets_event_count == 2
    assert scanner.last_scan_report.discovery_discovered_total == 3
    assert scanner.last_scan_report.discovery_usable_bundle_total == 2
    assert scanner.last_scan_report.discovery_drop_reason_counts == {"no_usable_book": 1}
    assert scanner.last_scan_report.discovery_usable_bundle_target == 4
    assert scanner.last_scan_report.discovery_candidate_budget == 12
    assert scanner.last_scan_report.discovery_candidate_rows_seen == 8
    assert scanner.last_scan_report.discovery_duplicate_market_count == 1
    assert scanner.last_scan_report.discovery_book_probe_attempts == 3
    assert scanner.last_scan_report.discovery_usable_bundle_shortfall == 2
    assert scanner.last_scan_report.discovery_budget_exhausted is True
    assert scanner.last_scan_report.discovery_exhaustion_reason_counts == {
        "candidate_budget_exhausted": 1
    }
    assert scanner.last_scan_report.quote_book_freshness_row_count == 2
    assert scanner.last_scan_report.quote_book_freshness_bundle_count == 2
    assert scanner.last_scan_report.quote_book_freshness_row_issue_counts == {"missing_quote_book_timestamp": 1}
    assert scanner.last_scan_report.quote_book_freshness_bundle_issue_counts == {"missing_quote_book_timestamp": 1}
    assert scanner.last_scan_report.quote_book_freshness_max_age_seconds == 180.0
    assert scanner.last_scan_report.quote_book_freshness_staleness_threshold_seconds == 120.0
    assert scanner.last_scan_report.quote_book_freshness_ready is False
    assert scanner.last_scan_report.scan_family_counts == {
        family: sum(1 for row in rows if row["family"] == family)
        for family in sorted({row["family"] for row in rows})
    }
    assert scanner.last_scan_report.scan_source_counts == {
        "event": sum(1 for row in rows if row["market_id"] == "m-event"),
        "primary": sum(1 for row in rows if row["market_id"] == "m-primary"),
    }


def test_scanner_passes_wide_discovery_controls_and_reports_budget_telemetry() -> None:
    bundles = [
        {
            "market": {"id": "m-wide", "outcome_prices": ["0.53", "0.49"], "clob_token_ids": ["tok-wide"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        }
    ]
    ingest_report = IngestReport(
        bundles=bundles,
        discovery_markets_primary_count=8,
        discovery_markets_event_count=2,
        discovery_discovered_total=10,
        discovery_usable_bundle_total=1,
        discovery_drop_reason_counts={"no_clob_token_ids": 3},
        source_by_market_id={"m-wide": "primary"},
        discovery_usable_bundle_target=4,
        discovery_candidate_budget=1000,
        discovery_candidate_rows_seen=10,
        discovery_book_probe_attempts=1,
        discovery_wide_mode_enabled=True,
        discovery_prefilter_passed_count=7,
        discovery_book_probe_budget=1,
        discovery_book_probe_budget_exhausted=True,
        discovery_book_probe_chunk_size=25,
        discovery_book_probe_pause_count=3,
        discovery_gamma_pagination_enabled=True,
        discovery_gamma_page_size=500,
        discovery_gamma_markets_pages_fetched=2,
        discovery_gamma_events_pages_fetched=1,
        discovery_gamma_market_offsets=(0, 500),
        discovery_gamma_event_offsets=(0,),
        collection_mode="book_only",
        endpoint_call_counts={"get_book": 2},
    )
    ingestor = WideReportIngestor(report=ingest_report)

    scanner = InefficiencyScanner(ingestor=ingestor)
    rows = scanner.scan(
        limit=4,
        discovery_limit=1000,
        book_probe_limit=1,
        book_probe_chunk_size=25,
        book_probe_chunk_sleep_seconds=0.05,
    )

    assert rows
    assert ingestor.calls == [
        {
            "limit": 4,
            "discovery_limit": 1000,
            "book_probe_limit": 1,
            "book_probe_chunk_size": 25,
            "book_probe_chunk_sleep_seconds": 0.05,
        }
    ]
    assert scanner.last_scan_report is not None
    assert scanner.last_scan_report.discovery_wide_mode_enabled is True
    assert scanner.last_scan_report.discovery_prefilter_passed_count == 7
    assert scanner.last_scan_report.discovery_book_probe_budget == 1
    assert scanner.last_scan_report.discovery_book_probe_budget_exhausted is True
    assert scanner.last_scan_report.discovery_book_probe_chunk_size == 25
    assert scanner.last_scan_report.discovery_book_probe_pause_count == 3
    assert scanner.last_scan_report.discovery_gamma_pagination_enabled is True
    assert scanner.last_scan_report.discovery_gamma_market_offsets == (0, 500)
    assert scanner.last_scan_report.discovery_gamma_event_offsets == (0,)
    assert scanner.last_scan_report.collection_mode == "book_only"
    assert scanner.last_scan_report.endpoint_call_counts == {"get_book": 2}


def test_scanner_propagates_ingest_degradation_telemetry() -> None:
    ingest_report = IngestReport(
        bundles=[],
        discovery_markets_primary_count=2,
        discovery_markets_event_count=0,
        discovery_discovered_total=2,
        discovery_usable_bundle_total=0,
        discovery_drop_reason_counts={"no_usable_book": 2},
        source_by_market_id={},
        collection_mode="book_only",
        endpoint_call_counts={"get_book": 2},
        endpoint_error_counts={"get_book": 1},
        endpoint_error_samples={"get_book": ({"endpoint": "get_book", "error_type": "TimeoutError", "message": "book timed out [REDACTED]"},)},
        schema_miss_counts={"get_book": 1},
        degraded=True,
        degradation_reasons=("endpoint_error:get_book", "schema_miss:get_book"),
    )

    scanner = InefficiencyScanner(ingestor=WideReportIngestor(report=ingest_report))
    rows = scanner.scan(limit=2)

    assert rows == []
    assert scanner.last_scan_report is not None
    assert scanner.last_scan_report.endpoint_error_counts == {"get_book": 1}
    assert scanner.last_scan_report.endpoint_error_samples == {
        "get_book": ({"endpoint": "get_book", "error_type": "TimeoutError", "message": "book timed out [REDACTED]"},)
    }
    assert scanner.last_scan_report.schema_miss_counts == {"get_book": 1}
    assert scanner.last_scan_report.degraded is True
    assert scanner.last_scan_report.degradation_reasons == ("endpoint_error:get_book", "schema_miss:get_book")



def test_scanner_blocks_trade_dependent_families_in_book_only_mode() -> None:
    bundles = [
        {
            "market": {"id": "m-book-only", "outcome_prices": ["0.53", "0.49"], "clob_token_ids": ["tok-book"]},
            "midpoint": 0.5,
            "spread": 0.02,
            "book": {"bids": [[0.50, 900]], "asks": [[0.52, 100]]},
            "short_term_momentum_bps": 90,
            "trades": [
                {"side": "buy", "price": 0.50, "size": 100},
                {"side": "sell", "price": 0.51, "size": 1},
            ],
        }
    ]
    ingest_report = IngestReport(
        bundles=bundles,
        discovery_markets_primary_count=1,
        discovery_markets_event_count=0,
        discovery_discovered_total=1,
        discovery_usable_bundle_total=1,
        discovery_drop_reason_counts={},
        source_by_market_id={"m-book-only": "primary"},
        collection_mode="book_only",
        endpoint_call_counts={"get_book": 1},
    )

    scanner = InefficiencyScanner(ingestor=WideReportIngestor(report=ingest_report))
    rows = scanner.scan(limit=1)

    families = {row["family"] for row in rows}
    assert "momentum_exhaustion_reversal" not in families
    assert scanner.last_scan_report is not None
    assert scanner.last_scan_report.data_mode_blocked_count == 1
    assert scanner.last_scan_report.data_mode_blocked_family_counts == {"momentum_exhaustion_reversal": 1}
    assert scanner.last_scan_report.data_mode_blocked_reason_counts == {"requires_trades_in_book_only": 1}
    assert all(row["data_mode_status"] == "usable" for row in rows)
    assert all("data_mode_blocked_reason" not in row for row in rows)


def test_scanner_uses_ingest_override_instead_of_inherited_report_path() -> None:
    bundles = [
        {
            "market": {"id": "m-override", "outcome_prices": ["0.53", "0.49"], "clob_token_ids": ["tok-override"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        }
    ]
    ingestor = IngestOnlyOverride(bundles=bundles)

    scanner = InefficiencyScanner(ingestor=ingestor)
    rows = scanner.scan(limit=1)

    assert ingestor.called_limits == [1]
    assert rows
    assert scanner.last_scan_report is not None
    assert scanner.last_scan_report.discovery_usable_bundle_total == 1
    assert scanner.last_scan_report.scan_source_counts == {}



def test_scanner_reports_polymarket_outcome_parity_scan_diagnostics_without_edge() -> None:
    bundles = [
        {
            "market": {
                "id": "m-parity-flat",
                "outcomes": ["Yes", "No"],
                "outcome_prices": ["0.50", "0.50"],
                "clob_token_ids": ["tok-yes", "tok-no"],
            },
            "midpoint": 0.5,
            "spread": 0.01,
            "book": {"bids": [[0.49, 100]], "asks": [[0.51, 100]]},
        }
    ]
    ingest_report = IngestReport(
        bundles=bundles,
        discovery_markets_primary_count=1,
        discovery_markets_event_count=0,
        discovery_discovered_total=1,
        discovery_usable_bundle_total=1,
        discovery_drop_reason_counts={},
        source_by_market_id={"m-parity-flat": "primary"},
    )

    scanner = InefficiencyScanner(ingestor=ReportIngestor(report=ingest_report))
    rows = scanner.scan(limit=1)

    assert all(row["family"] != "outcome_parity_mispricing" for row in rows)
    assert scanner.last_scan_report is not None
    assert scanner.last_scan_report.polymarket_outcome_parity_scanned_row_count == 2
    assert scanner.last_scan_report.polymarket_outcome_parity_scanned_market_count == 1
    assert scanner.last_scan_report.polymarket_outcome_parity_no_edge_row_count == 2
    assert scanner.last_scan_report.polymarket_outcome_parity_scan_max_abs_gap_bps == 0.0
    assert scanner.last_scan_report.polymarket_outcome_parity_scan_total_book_depth_notional == 0.0
    assert scanner.last_scan_report.polymarket_outcome_parity_no_edge_reason_counts == {
        "missing_ask_book_levels": 2,
        "missing_bid_book_levels": 2,
        "zero_book_depth": 2,
        "zero_executable_parity_gap": 2,
    }
    assert scanner.last_scan_report.polymarket_outcome_parity_scan_source_type_counts == {"missing": 2}


def test_scanner_builds_hypotheses_from_bundles() -> None:
    bundles = [
        {
            "market": {"id": "m-scan", "outcome_prices": ["0.53", "0.49"], "clob_token_ids": ["tok-scan"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "cross_market_gap_bps": 120,
            "catalyst_lag_seconds": 15,
            "catalyst_price_move_bps": 25,
            "book": {
                "bids": [[0.50, 900], [0.49, 700]],
                "asks": [[0.51, 100], [0.52, 90]],
            },
            "trades": [
                {"side": "buy", "price": 0.48, "size": 60},
                {"side": "buy", "price": 0.50, "size": 40},
                {"side": "sell", "price": 0.51, "size": 5},
            ],
        }
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)

    families = {h["family"] for h in hypotheses}
    assert "oracle_lag_update_lag" in families
    assert "cross_market_coupling_divergence" in families
    assert "catalyst_to_price_lag_window" in families
    assert "orderbook_imbalance_reversion" in families
    assert "liquidity_vacuum_dislocation" in families or "spread_dislocation_mean_reversion" in families
    assert "momentum_exhaustion_reversal" in families
    assert all(h["token_id"] == "tok-scan" for h in hypotheses)
    inferable = [h for h in hypotheses if h["family"] == "spread_dislocation_mean_reversion"]
    assert inferable
    assert inferable[0]["trade_side"] in {"buy", "sell"}
    assert inferable[0]["reference_price"] > 0
    assert inferable[0]["signal_strength"] > 0


def test_scanner_uses_token_data_fallback_path() -> None:
    bundles = [
        {
            "market": {"id": "m-token", "outcome_prices": ["0.55", "0.47"]},
            "midpoint": 0.0,
            "spread": 0.0,
            "book": {},
            "trades": [],
            "oracle_lag_seconds": 150,
            "cross_market_gap_bps": 95,
            "catalyst_lag_seconds": 20,
            "catalyst_price_move_bps": 20,
            "token_data": {
                "yes": {
                    "midpoint": 0.56,
                    "spread": 0.02,
                    "book": {"bids": [[0.56, 700]], "asks": [[0.57, 50]]},
                    "trades": [
                        {"side": "buy", "price": 0.54, "size": 50},
                        {"side": "buy", "price": 0.56, "size": 60},
                    ],
                }
            },
        }
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)

    families = {h["family"] for h in hypotheses}
    assert "oracle_lag_update_lag" in families
    assert "cross_market_coupling_divergence" in families
    assert "catalyst_to_price_lag_window" in families
    assert "orderbook_imbalance_reversion" in families
    assert all(h["token_id"] == "yes" for h in hypotheses)
    assert all("reference_price" in h for h in hypotheses)



def test_scanner_wires_semantic_shadow_outputs_when_pipeline_provided() -> None:
    bundles = [
        {
            "market": {
                "id": "m-sem",
                "question": "Will CPI exceed 3% in April 2026?",
                "rules_text": "Resolves according to the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-sem"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {
                "bids": [[0.50, 900]],
                "asks": [[0.51, 100]],
            },
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        }
    ]

    class _FakePipeline:
        def canonicalize_claim(self, **_: object):
            from src.semantics.dspy_pipeline import CanonicalClaimResult

            return CanonicalClaimResult(
                canonical_claim_id="claim-cpi-apr-2026",
                subject="us cpi",
                comparator="gt",
                threshold="3%",
                time_scope="2026-04",
                resolution_authority="Official BLS CPI release",
                source_type="official",
                rules_hash="hash-sem",
                confidence=0.82,
                notes=("shadow",),
                provider="dspy",
            )

        def assess_resolution_ambiguity(self, **_: object):
            from src.semantics.dspy_pipeline import ResolutionAmbiguityResult

            return ResolutionAmbiguityResult(
                risk_score=0.21,
                risk_level="low",
                flags=("shadow_safe",),
                blocked=False,
                source_type="official",
                rules_hash="hash-sem",
                notes=("shadow",),
                provider="dspy",
            )

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles), semantic_pipeline=_FakePipeline())
    hypotheses = scanner.scan(limit=10)

    assert hypotheses
    row = hypotheses[0]
    assert row["semantic_claim_id"] == "claim-cpi-apr-2026"
    assert row["semantic_claim_provider"] == "dspy"
    assert row["semantic_claim_confidence"] == 0.82
    assert row["semantic_ambiguity_score"] == 0.21
    assert row["semantic_ambiguity_level"] == "low"
    assert row["semantic_ambiguity_flags"] == ["shadow_safe"]



def test_scanner_wires_claim_graph_metadata_from_semantic_identity() -> None:
    bundles = [
        {
            "market": {
                "id": "m-graph-a",
                "question": "Will CPI exceed 3% in April 2026?",
                "rules_text": "Resolves according to the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-a"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {
                "id": "m-graph-b",
                "question": "Will April 2026 CPI be above 3 percent?",
                "rules_text": "Resolution uses the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.54", "0.48"],
                "clob_token_ids": ["tok-b"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.51,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.51, 900]], "asks": [[0.52, 100]]},
            "trades": [{"side": "buy", "price": 0.51, "size": 50}],
        },
    ]

    class _FakePipeline:
        def canonicalize_claim(self, **_: object):
            from src.semantics.dspy_pipeline import CanonicalClaimResult

            return CanonicalClaimResult(
                canonical_claim_id="claim-cpi-apr-2026",
                subject="us cpi",
                comparator="gt",
                threshold="3%",
                time_scope="2026-04",
                resolution_authority="Official BLS CPI release",
                source_type="official",
                rules_hash="hash-sem",
                confidence=0.82,
                notes=("shadow",),
                provider="dspy",
            )

        def assess_resolution_ambiguity(self, **_: object):
            from src.semantics.dspy_pipeline import ResolutionAmbiguityResult

            return ResolutionAmbiguityResult(
                risk_score=0.21,
                risk_level="low",
                flags=("shadow_safe",),
                blocked=False,
                source_type="official",
                rules_hash="hash-sem",
                notes=("shadow",),
                provider="dspy",
            )

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles), semantic_pipeline=_FakePipeline())
    hypotheses = scanner.scan(limit=10)

    graph_rows = [row for row in hypotheses if row["market_id"] == "m-graph-a"]
    assert graph_rows
    assert graph_rows[0]["claim_cluster_id"] == "semantic:claim-cpi-apr-2026"
    assert graph_rows[0]["claim_graph_peer_count"] == 1
    assert graph_rows[0]["claim_graph_peer_market_ids"] == ["m-graph-b"]
    assert graph_rows[0]["claim_graph_relation_types"] == ["exact_equivalent"]


def test_scanner_emits_monitor_only_structural_rows_for_claim_graph_relations() -> None:
    bundles = [
        {
            "market": {
                "id": "m-graph-a",
                "question": "Will CPI exceed 3% in April 2026?",
                "rules_text": "Resolves according to the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-a"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {
                "id": "m-graph-b",
                "question": "Will April 2026 CPI be above 3 percent?",
                "rules_text": "Resolution uses the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.54", "0.48"],
                "clob_token_ids": ["tok-b"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.51,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.51, 900]], "asks": [[0.52, 100]]},
            "trades": [{"side": "buy", "price": 0.51, "size": 50}],
        },
    ]

    class _FakePipeline:
        def canonicalize_claim(self, **_: object):
            from src.semantics.dspy_pipeline import CanonicalClaimResult

            return CanonicalClaimResult(
                canonical_claim_id="claim-cpi-apr-2026",
                subject="us cpi",
                comparator="gt",
                threshold="3%",
                time_scope="2026-04",
                resolution_authority="Official BLS CPI release",
                source_type="official",
                rules_hash="hash-sem",
                confidence=0.82,
                notes=("shadow",),
                provider="dspy",
            )

        def assess_resolution_ambiguity(self, **_: object):
            from src.semantics.dspy_pipeline import ResolutionAmbiguityResult

            return ResolutionAmbiguityResult(
                risk_score=0.21,
                risk_level="low",
                flags=("shadow_safe",),
                blocked=False,
                source_type="official",
                rules_hash="hash-sem",
                notes=("shadow",),
                provider="dspy",
            )

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles), semantic_pipeline=_FakePipeline())
    hypotheses = scanner.scan(limit=10)

    structural_rows = [row for row in hypotheses if row["family"] == "structural_exact_equivalent_monitor"]
    assert structural_rows
    row = next(row for row in structural_rows if row["market_id"] == "m-graph-a")
    assert row["monitor_only"] is True
    assert row["trade_side"] == ""
    assert row["claim_relation_type"] == "exact_equivalent"
    assert row["claim_relation_peer_count"] == 1
    assert row["claim_relation_peer_market_ids"] == ["m-graph-b"]


def test_scanner_emits_semantic_risk_monitor_rows() -> None:
    bundles = [
        {
            "market": {
                "id": "m-risk",
                "question": "Will CPI exceed 3% in April 2026?",
                "rules_text": "This market resolves YES if April 2026 CPI is below 3% according to the official BLS release. Clarifications may be issued and revised data may be used.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-risk"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        }
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)

    families = {row["family"] for row in hypotheses}
    assert "semantic_resolution_risk_monitor" in families
    assert "semantic_title_rules_divergence_monitor" in families

    resolution_row = next(row for row in hypotheses if row["family"] == "semantic_resolution_risk_monitor")
    divergence_row = next(row for row in hypotheses if row["family"] == "semantic_title_rules_divergence_monitor")

    assert resolution_row["monitor_only"] is True
    assert resolution_row["semantic_risk_type"] == "resolution_risk"
    assert resolution_row["semantic_risk_level"] == "medium"
    assert "clarification_seen" in resolution_row["semantic_risk_flags"]
    assert "revised_data_sensitive" in resolution_row["semantic_risk_flags"]

    assert divergence_row["monitor_only"] is True
    assert divergence_row["semantic_risk_type"] == "title_rules_divergence"
    assert divergence_row["semantic_risk_flags"] == ["comparator_conflict"]


def test_scanner_emits_structural_relation_monitor_rows_for_same_cluster_claims() -> None:
    bundles = [
        {
            "market": {
                "id": "m-cut",
                "question": "Will the Fed cut rates by at least 25 bps by June 2026?",
                "rules_text": "Resolves according to the official FOMC decision.",
                "resolution_source": "Official FOMC decision",
                "end_date": "2026-06-30T23:59:59Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-cut"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {
                "id": "m-hold",
                "question": "Will the Fed hold rates by at least 25 bps by June 2026?",
                "rules_text": "Resolves according to the official FOMC decision.",
                "resolution_source": "Official FOMC decision",
                "end_date": "2026-06-30T23:59:59Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-hold"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {
                "id": "m-cut-50",
                "question": "Will the Fed cut rates by at least 50 bps by June 2026?",
                "rules_text": "Resolves according to the official FOMC decision.",
                "resolution_source": "Official FOMC decision",
                "end_date": "2026-06-30T23:59:59Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-cut-50"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {
                "id": "m-cut-over",
                "question": "Will the Fed cut rates by above 25 bps by June 2026?",
                "rules_text": "Resolves according to the official FOMC decision.",
                "resolution_source": "Official FOMC decision",
                "end_date": "2026-06-30T23:59:59Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-cut-over"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
        {
            "market": {
                "id": "m-cut-july",
                "question": "Will the Fed cut rates by at least 25 bps by July 2026?",
                "rules_text": "Resolves according to the official FOMC decision.",
                "resolution_source": "Official FOMC decision",
                "end_date": "2026-07-31T23:59:59Z",
                "outcome_prices": ["0.53", "0.49"],
                "clob_token_ids": ["tok-cut-july"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.50, 900]], "asks": [[0.51, 100]]},
            "trades": [{"side": "buy", "price": 0.50, "size": 50}],
        },
    ]

    class _FakePipeline:
        def canonicalize_claim(self, **_: object):
            from src.semantics.dspy_pipeline import CanonicalClaimResult

            return CanonicalClaimResult(
                canonical_claim_id="claim-fed-rates-2026",
                subject="fed rates",
                comparator="mixed",
                threshold="",
                time_scope="2026",
                resolution_authority="Official FOMC decision",
                source_type="official",
                rules_hash="hash-fed",
                confidence=0.82,
                notes=("shadow",),
                provider="dspy",
            )

        def assess_resolution_ambiguity(self, **_: object):
            from src.semantics.dspy_pipeline import ResolutionAmbiguityResult

            return ResolutionAmbiguityResult(
                risk_score=0.1,
                risk_level="low",
                flags=("shadow_safe",),
                blocked=False,
                source_type="official",
                rules_hash="hash-fed",
                notes=("shadow",),
                provider="dspy",
            )

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles), semantic_pipeline=_FakePipeline())
    hypotheses = scanner.scan(limit=20)

    families = {row["family"] for row in hypotheses}
    assert "structural_complementary_action_monitor" in families
    assert "structural_threshold_ladder_monitor" in families
    assert "structural_comparator_split_monitor" in families
    assert "structural_timeframe_ladder_monitor" in families



def test_scanner_wires_pair_trade_templates_for_structural_monitor_rows() -> None:
    bundles = [
        {
            "market": {
                "id": "m-rich",
                "question": "Will CPI exceed 3% in April 2026?",
                "rules_text": "Resolves according to the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.63", "0.39"],
                "clob_token_ids": ["tok-rich"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.63,
            "spread": 0.006,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.62, 900]], "asks": [[0.63, 100]]},
            "trades": [{"side": "buy", "price": 0.63, "size": 50}],
        },
        {
            "market": {
                "id": "m-cheap",
                "question": "Will CPI exceed 3% in April 2026?",
                "rules_text": "Resolves according to the official BLS CPI release.",
                "resolution_source": "Official BLS CPI release",
                "end_date": "2026-05-13T12:30:00Z",
                "outcome_prices": ["0.54", "0.48"],
                "clob_token_ids": ["tok-cheap"],
            },
            "snapshot_ts": "2026-04-22T08:11:00Z",
            "midpoint": 0.54,
            "spread": 0.004,
            "oracle_lag_seconds": 180,
            "book": {"bids": [[0.53, 900]], "asks": [[0.54, 100]]},
            "trades": [{"side": "buy", "price": 0.54, "size": 50}],
        },
    ]

    class _FakePipeline:
        def canonicalize_claim(self, **_: object):
            from src.semantics.dspy_pipeline import CanonicalClaimResult

            return CanonicalClaimResult(
                canonical_claim_id="claim-cpi-apr-2026",
                subject="us cpi",
                comparator="gt",
                threshold="3%",
                time_scope="2026-04",
                resolution_authority="Official BLS CPI release",
                source_type="official",
                rules_hash="hash-cpi",
                confidence=0.84,
                notes=("shadow",),
                provider="dspy",
            )

        def assess_resolution_ambiguity(self, **_: object):
            from src.semantics.dspy_pipeline import ResolutionAmbiguityResult

            return ResolutionAmbiguityResult(
                risk_score=0.1,
                risk_level="low",
                flags=("shadow_safe",),
                blocked=False,
                source_type="official",
                rules_hash="hash-cpi",
                notes=("shadow",),
                provider="dspy",
            )

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles), semantic_pipeline=_FakePipeline())
    hypotheses = scanner.scan(limit=10)

    row = next(
        hypothesis
        for hypothesis in hypotheses
        if hypothesis["family"] == "structural_exact_equivalent_monitor" and hypothesis["market_id"] == "m-rich"
    )
    assert row["monitor_only"] is True
    assert row["structural_trade_template"] == "sell_rich_buy_cheap"
    assert row["structural_anchor_market_ids"] == ["m-rich", "m-cheap"]
    assert row["structural_net_edge_bps"] > 0.0
    assert row["structural_pair_id"] == "structural_pair:sell_rich_buy_cheap:m-cheap:m-rich"
    assert row["structural_leg_plan"] == [
        {"market_id": "m-rich", "action": "sell", "role": "primary"},
        {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
    ]
    assert row["structural_pair_notional_hint"] >= 0.0
    assert row["structural_pair_cost_floor_bps"] > 0.0
    assert row["structural_pair_displayed_edge_bps"] > 0.0
    assert row["structural_pair_effective_spread_bps"] > 0.0
    assert row["structural_pair_slippage_reserve_bps"] >= 0.0
    assert row["structural_pair_fee_floor_bps"] > 0.0
    assert row["structural_pair_target_notional"] > 0.0
    assert row["structural_pair_depth_capacity_notional"] > 0.0
    assert row["structural_pair_depth_utilization"] > 0.0
    assert row["structural_pair_executable_edge_bps"] >= 0.0
    assert row["structural_pair_viability_status"] in {"viable", "thin", "blocked"}
    assert isinstance(row["structural_pair_viability_reasons"], list)
    assert row["structural_pair_simulated_edge_bps"] > 0.0
    assert row["structural_pair_fill_confidence"] > 0.0
    assert len(row["structural_leg_fill_assumptions"]) == 2
    assert row["structural_leg_fill_assumptions"][0]["levels_consumed"] > 0
    assert row["structural_leg_fill_assumptions"][0]["filled_notional"] > 0.0
    assert row["structural_leg_fill_assumptions"][1]["levels_consumed"] > 0
    assert row["structural_leg_fill_assumptions"][1]["filled_notional"] > 0.0
