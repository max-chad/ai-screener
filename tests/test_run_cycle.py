from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.agents.discovery_agent import Hypothesis
from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.forecast.scorecards import (
    ForecastFamilyLeaderboardRow,
    ForecastScorecard,
    ForecastScorecardCalibrationShadowExperiment,
    ForecastScorecardEvidenceDiagnostics,
    ForecastScorecardRecencyDiagnostics,
    ForecastScorecardSummary,
)
from src.validation.forecast_eval import ForecastEvalResult, ForecastFoldMetrics
from src.live.polymarket_executor import ExecutionResult
from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeRow
from src.storage import DecisionJournalEntry, JsonlStorage
from src.validation.shadow_pnl import ShadowTradeObservation
from src.validation.shadow_execution_replay import (
    build_shadow_execution_replay,
    build_shadow_execution_replay_artifact,
    shadow_execution_replay_row_to_dict,
)
from src.venues.models import NormalizedOrderBook, NormalizedOutcomeMarket, OutcomeContractKey
from src.reporting.cycle_artifacts import rollup_cycle_artifacts
from src.reporting.shadow_execution_replay_rollup import rollup_shadow_execution_replay_artifacts
from src.reporting.monetization_report import main as monetization_report_main
from src import run_cycle as run_cycle_module
from src.run_cycle import (
    _FAMILY_CONFIDENCE,
    CycleRunnerConfig,
    _build_advisory_forecast_probability_map,
    _build_advisory_forecast_probability_summary,
    _advisory_forecast_probability_evidence,
    _build_candidate_evidence,
    _build_cross_venue_outcome_arbitrage_summary,
    _build_forecast_gate_relaxation_summary,
    _build_hyperliquid_probability_comparison_summary,
    _build_hyperliquid_probability_summary,
    _build_prediction_market_alpha_map_summary,
    _build_hypotheses,
    _build_phase4_ev_operator_closeout_summary,
    _build_monetization_candidate_distribution_summary,
    _build_forecast_policy_shadow_pnl_cycle_summary,
    _build_monetization_scorecard_summary,
    _build_observe_sample_quality_scorecard,
    _build_polymarket_candidate_probe_quality_manifest,
    _build_rejection_diagnostics_summary,
    _build_shadow_execution_replay_summary,
    _build_shadow_pnl_summary,
    _acquire_observe_cycle_lock,
    _build_artifact_lineage_summary,
    _write_json_artifact_atomic,
    _shadow_execution_replay_observations_by_artifact_cycle,
    _build_relaxed_paper_discovery_summary,
    _build_relaxed_paper_shadow_observations,
    _candidate_evidence_key,
    _candidate_evidence_strings,
    _safe_float,
    apply_cli_overrides,
    load_config_from_env,
    run_single_cycle,
)
from src.signals.constraint_graph import build_polymarket_constraint_graph_artifact
from src.signals.scanner import ScanReport


def test_shadow_distribution_expected_value_requires_quote_freshness() -> None:
    diagnostic = run_cycle_module._shadow_distribution_expected_value_diagnostics(
        SimpleNamespace(
            fees_bps=1.0,
            executable_notional=100.0,
            fee_notional=0.0,
            adverse_selection_bps=0.0,
            net_entry_edge_bps=10.0,
        ),
        trade_side="buy",
        reference_price=0.40,
        probability=0.55,
        spread_cost_probability_bps=1.0,
        capacity_notional=100.0,
    )

    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["economics_evidence_complete"] is False
    assert diagnostic["economic_input_blockers"] == ["missing_quote_freshness"]
    assert diagnostic["quote_freshness_ready"] is False
    assert diagnostic["net_ev_bps"] is None
    assert diagnostic["positive_after_cost"] is None


def test_artifact_writer_uses_atomic_replace_and_reports_lineage(tmp_path) -> None:
    artifact_path = tmp_path / "observe-sample-quality-cycle-7.json"

    lineage = _write_json_artifact_atomic(artifact_path, {"cycle_id": 7, "status": "ok"})

    assert artifact_path.exists()
    assert json.loads(artifact_path.read_text(encoding="utf-8")) == {"cycle_id": 7, "status": "ok"}
    assert lineage["artifact_path"] == "observe-sample-quality-cycle-7.json"
    assert lineage["artifact_sha256"]
    assert lineage["artifact_bytes"] == artifact_path.stat().st_size
    assert lineage["artifact_write_method"] == "atomic_replace"
    assert not list(tmp_path.glob("*.tmp"))

    summary = _build_artifact_lineage_summary(tmp_path, cycle_id=7)
    assert summary["artifact_lineage_ready"] is True
    assert summary["artifact_lineage_row_count"] == 1
    assert summary["artifact_lineage_rows"][0]["artifact_path"] == "observe-sample-quality-cycle-7.json"
    assert summary["artifact_lineage_rows"][0]["artifact_sha256"] == lineage["artifact_sha256"]
    assert summary["artifact_lineage_rows"][0]["artifact_provenance"] == "observed_file_hash"
    assert summary["artifact_lineage_rows"][0]["artifact_hash_current_cycle"] is True
    assert summary["artifact_lineage_rows"][0]["artifact_atomic_write_verified"] is False
    assert summary["artifact_writer_manifest_verified"] is True
    assert summary["artifact_lineage_is_provenance_only"] is True
    assert summary["artifact_lineage_current_cycle_only"] is True
    assert summary["artifact_lineage_current_summary_excluded"] is True


def test_artifact_lineage_since_ts_excludes_stale_same_cycle_files(tmp_path) -> None:
    stale_path = tmp_path / "observe-sample-quality-cycle-8.json"
    stale_path.write_text(json.dumps({"cycle_id": 8, "stale": True}), encoding="utf-8")
    stale_epoch = 946684800
    os.utime(stale_path, (stale_epoch, stale_epoch))

    fresh = _write_json_artifact_atomic(tmp_path / "cross-venue-ev-cycle-8.json", {"cycle_id": 8, "fresh": True})
    summary = _build_artifact_lineage_summary(tmp_path, cycle_id=8, since_ts=stale_epoch + 1)

    assert summary["artifact_lineage_row_count"] == 1
    assert summary["artifact_lineage_rows"][0]["artifact_path"] == fresh["artifact_path"]


def test_observe_cycle_lock_fails_closed_when_another_writer_is_active(tmp_path) -> None:
    with _acquire_observe_cycle_lock(tmp_path, cycle_id=11):
        with pytest.raises(RuntimeError, match="observe_cycle_writer_lock_active"):
            with _acquire_observe_cycle_lock(tmp_path, cycle_id=12):
                pass

    assert not (tmp_path / ".observe-cycle.lock").exists()


def test_observe_cycle_lock_recovers_dead_stale_writer(tmp_path) -> None:
    lock_path = tmp_path / ".observe-cycle.lock"
    lock_path.write_text(
        json.dumps(
            {
                "lock_schema": "observe_cycle_writer_lock_v1",
                "cycle_id": 9,
                "pid": 999999999,
                "created_at": "2000-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    with _acquire_observe_cycle_lock(tmp_path, cycle_id=10):
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        assert payload["cycle_id"] == 10

    assert not lock_path.exists()


def test_observe_cycle_lock_recovers_malformed_stale_lock(tmp_path) -> None:
    lock_path = tmp_path / ".observe-cycle.lock"
    lock_path.write_text("{not-json", encoding="utf-8")
    stale_epoch = 946684800
    os.utime(lock_path, (stale_epoch, stale_epoch))

    with _acquire_observe_cycle_lock(tmp_path, cycle_id=13):
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        assert payload["cycle_id"] == 13

    assert not lock_path.exists()


def test_observe_cycle_lock_recovers_dead_recent_writer(tmp_path) -> None:
    lock_path = tmp_path / ".observe-cycle.lock"
    lock_path.write_text(
        json.dumps(
            {
                "lock_schema": "observe_cycle_writer_lock_v1",
                "cycle_id": 14,
                "pid": 999999999,
                "created_at": dt.datetime.now(tz=dt.timezone.utc).isoformat(),
            }
        ),
        encoding="utf-8",
    )

    with _acquire_observe_cycle_lock(tmp_path, cycle_id=15):
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        assert payload["cycle_id"] == 15

    assert not lock_path.exists()


def test_observe_cycle_lock_keeps_active_pid_when_start_ticks_unavailable(tmp_path, monkeypatch) -> None:
    lock_path = tmp_path / ".observe-cycle.lock"
    lock_path.write_text(
        json.dumps(
            {
                "lock_schema": "observe_cycle_writer_lock_v1",
                "cycle_id": 16,
                "pid": os.getpid(),
                "created_at": dt.datetime.now(tz=dt.timezone.utc).isoformat(),
                "process_start_ticks": 123,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(run_cycle_module, "_process_start_ticks", lambda pid: None)

    with pytest.raises(RuntimeError, match="observe_cycle_writer_lock_active"):
        with _acquire_observe_cycle_lock(tmp_path, cycle_id=17):
            pass

    assert lock_path.exists()


def test_observe_cycle_lock_recovers_aged_active_pid_when_start_ticks_unavailable(tmp_path, monkeypatch) -> None:
    lock_path = tmp_path / ".observe-cycle.lock"
    old_created_at = (dt.datetime.now(tz=dt.timezone.utc) - dt.timedelta(hours=7)).isoformat()
    lock_path.write_text(
        json.dumps(
            {
                "lock_schema": "observe_cycle_writer_lock_v1",
                "cycle_id": 19,
                "pid": os.getpid(),
                "created_at": old_created_at,
                "process_start_ticks": 123,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(run_cycle_module, "_process_start_ticks", lambda pid: None)

    with _acquire_observe_cycle_lock(tmp_path, cycle_id=20):
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        assert payload["cycle_id"] == 20

    assert not lock_path.exists()


def test_observe_cycle_lock_cleans_up_when_payload_write_fails(tmp_path, monkeypatch) -> None:
    def fail_write(fd: int, data: bytes) -> int:
        raise OSError("write failed")

    monkeypatch.setattr(run_cycle_module.os, "write", fail_write)

    with pytest.raises(OSError, match="write failed"):
        with _acquire_observe_cycle_lock(tmp_path, cycle_id=18):
            pass

    assert not (tmp_path / ".observe-cycle.lock").exists()



def test_load_config_defaults_pre_submit_intents_to_runtime_state_dir(monkeypatch, tmp_path) -> None:
    storage_dir = tmp_path / "storage"
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(storage_dir))
    monkeypatch.delenv("AI_SCREENER_ARTIFACTS_DIR", raising=False)
    monkeypatch.delenv("AI_SCREENER_RUNTIME_STATE_DIR", raising=False)
    monkeypatch.delenv("AI_SCREENER_PRE_SUBMIT_INTENT_PATH", raising=False)

    config = load_config_from_env()

    assert config.artifacts_dir == storage_dir / "artifacts"
    assert config.runtime_state_dir == storage_dir / "runtime"
    assert config.pre_submit_intent_path == str(storage_dir / "runtime" / "pre_submit_intents.jsonl")


def test_load_config_pre_submit_path_honors_runtime_state_dir_override(monkeypatch, tmp_path) -> None:
    storage_dir = tmp_path / "storage"
    runtime_dir = tmp_path / "runtime-state"
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("AI_SCREENER_RUNTIME_STATE_DIR", str(runtime_dir))
    monkeypatch.delenv("AI_SCREENER_PRE_SUBMIT_INTENT_PATH", raising=False)

    config = load_config_from_env()

    assert config.runtime_state_dir == runtime_dir
    assert config.pre_submit_intent_path == str(runtime_dir / "pre_submit_intents.jsonl")
    assert config.allow_pre_submit_intent_path_override is False


def test_load_config_allows_explicit_pre_submit_path_override_flag(monkeypatch, tmp_path) -> None:
    storage_dir = tmp_path / "storage"
    external_ledger = tmp_path / "external" / "pre_submit_intents.jsonl"
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(storage_dir))
    monkeypatch.setenv("AI_SCREENER_PRE_SUBMIT_INTENT_PATH", str(external_ledger))
    monkeypatch.setenv("AI_SCREENER_ALLOW_PRE_SUBMIT_INTENT_PATH_OVERRIDE", "true")

    config = load_config_from_env()

    assert config.runtime_state_dir == storage_dir / "runtime"
    assert config.pre_submit_intent_path == str(external_ledger)
    assert config.allow_pre_submit_intent_path_override is True


def test_load_config_rejects_invalid_safety_boolean_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_KILL_SWITCH", "definitely-not-a-bool")

    with pytest.raises(ValueError, match="boolean env value"):
        load_config_from_env()


def test_load_config_from_env_parses_cross_venue_fee_provenance(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("AI_SCREENER_CROSS_VENUE_TAKER_FEE_BPS", "25")
    monkeypatch.setenv("AI_SCREENER_CROSS_VENUE_FEE_STATE", "market_fee")
    monkeypatch.setenv(
        "AI_SCREENER_CROSS_VENUE_FEE_SOURCE_URL_OR_ARTIFACT",
        "artifacts/fees/polymarket-market-fees.json",
    )
    monkeypatch.setenv("AI_SCREENER_CROSS_VENUE_FEE_LAST_VERIFIED_AT", "2026-05-14T00:00:00Z")

    config = load_config_from_env()

    assert config.cross_venue_taker_fee_bps == 25.0
    assert config.cross_venue_fee_state == "market_fee"
    assert config.cross_venue_fee_source_url_or_artifact == "artifacts/fees/polymarket-market-fees.json"
    assert config.cross_venue_fee_last_verified_at == "2026-05-14T00:00:00Z"


def test_cross_venue_outcome_arbitrage_summary_uses_verified_market_fee_config(monkeypatch, tmp_path) -> None:
    def market(venue: str, side: str, bid: float, ask: float) -> NormalizedOutcomeMarket:
        asset_id = f"{venue}-{side}"
        book = NormalizedOrderBook.from_levels(
            venue=venue,
            asset_id=asset_id,
            bids=[{"price": str(bid), "size": "100"}],
            asks=[{"price": str(ask), "size": "100"}],
            snapshot_ts_ms=1_773_133_100_000,
        )
        key = OutcomeContractKey(
            venue=venue,
            venue_market_id=f"{venue}-market",
            venue_token_id=asset_id,
            normalized_event_id=f"{venue}:HYPE:20260310-1100:34.5",
            side=side,
            underlying="HYPE",
            expiry_ts_utc=1_773_133_200,
            target_price=34.5,
            settlement_source="official_exchange_settlement",
            contract_class="priceBinary",
            asset_id=asset_id,
        )
        return NormalizedOutcomeMarket.from_contract_key(
            contract_key=key,
            book=book,
            rules_text="Resolves against the official exchange mark at expiry.",
            rules_source="official_rules",
        )

    normalized_rows = [market("polymarket", "yes", 0.47, 0.48), market("hyperliquid", "side_0", 0.52, 0.53)]
    monkeypatch.setattr(run_cycle_module, "normalize_venue_evidence_rows", lambda **_: normalized_rows)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cross_venue_taker_fee_bps=25.0,
        cross_venue_fee_state="market_fee",
        cross_venue_fee_source_url_or_artifact="artifacts/fees/polymarket-market-fees.json",
        cross_venue_fee_last_verified_at="2026-05-14T00:00:00Z",
    )
    config.artifacts_dir.mkdir(parents=True)

    result = _build_cross_venue_outcome_arbitrage_summary(
        config,
        cycle_id=42,
        polymarket_bundles=[],
        hyperliquid_report=None,
    )

    summary = result["summary"]
    assert summary["cross_venue_outcome_arbitrage_opportunity_count"] == 1
    assert summary["cross_venue_outcome_arbitrage_fee_state"] == "market_fee"
    assert summary["cross_venue_outcome_arbitrage_fee_source"] == "artifacts/fees/polymarket-market-fees.json"
    assert summary["cross_venue_outcome_arbitrage_fee_provenance_ready"] is True
    assert summary["cross_venue_outcome_arbitrage_fee_provenance_blocked_count"] == 0
    [row] = result["artifact_payload"]["rows"]
    assert row["paper_trade_allowed"] is True
    assert row["fee_provenance_ready"] is True
    assert row["fee_mechanics"]["fee_last_verified_at"] == "2026-05-14T00:00:00Z"


def test_candidate_evidence_helpers_are_deterministic_and_escape_key_material() -> None:
    assert _candidate_evidence_strings({"zeta", "alpha", "alpha"}) == ["alpha", "zeta"]

    key = _candidate_evidence_key(
        family="spread|family",
        market_id="m=unsafe|id",
        token_id="tok/yes",
        trade_side="buy",
        hypothesis_id="h?1",
    )

    assert key == (
        "v1|family=spread%7Cfamily|market_id=m%3Dunsafe%7Cid|"
        "token_id=tok%2Fyes|trade_side=buy|hypothesis_id=h%3F1"
    )


def test_candidate_evidence_preserves_condition_id_for_probability_features() -> None:
    record = SimpleNamespace(
        proposed=(
            SimpleNamespace(
                hypothesis_id="h-condition",
                metadata={
                    "market_id": "market-condition",
                    "token_id": "token-condition",
                    "condition_id": "cond-condition",
                    "family": "momentum_exhaustion_reversal",
                    "trade_side": "buy",
                    "source_type": "shadow_trade_observation",
                },
            ),
        ),
        decision_traces=(
            SimpleNamespace(
                hypothesis_id="h-condition",
                market_id="market-condition",
                governance_decision="monitor",
                validation_decision="monitor",
            ),
        ),
    )

    [row] = _build_candidate_evidence(record)

    assert row["condition_id"] == "cond-condition"
    assert row["advisory_only"] is True
    assert row["not_for_runtime_policy"] is True


def test_family_confidence_includes_subset_superset_monitors() -> None:
    assert _FAMILY_CONFIDENCE["structural_subset_monitor"] == 0.72
    assert _FAMILY_CONFIDENCE["structural_superset_monitor"] == 0.64


def _shadow_obs(
    *,
    family: str,
    candidate_key: str,
    net_pnl: float | None,
    entry_edge_bps: float,
    markout_5m_bps: float | None = None,
    cycle_id: int = 1,
    trade_side: str = "buy",
    entry_price: float = 0.50,
    spread_slippage_bps: float = 20.0,
    forecast_probability: float = 0.0,
    event_type: str = "shadow_observation_snapshot",
    condition_id: str = "",
    requested_notional: float = 2.0,
    executable_notional: float = 1.25,
    capacity_notional: float = 0.0,
    spread_bps: float = 0.0,
    bid_depth_notional: float = 0.0,
    ask_depth_notional: float = 0.0,
    book_depth_notional: float = 0.0,
) -> ShadowTradeObservation:
    return ShadowTradeObservation(
        cycle_id=cycle_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        token_id=f"token-{candidate_key}",
        family=family,
        trade_side=trade_side,
        observation_status="observed",
        entry_price=entry_price,
        simulated_fill_price=entry_price + 0.01 if trade_side == "buy" else entry_price - 0.01,
        requested_notional=requested_notional,
        executable_notional=executable_notional,
        fee_notional=0.0,
        spread_slippage_bps=spread_slippage_bps,
        executable_edge_bps=entry_edge_bps + 20.0,
        net_entry_edge_bps=entry_edge_bps,
        blocked_reasons=(),
        run_id="test-run",
        event_type=event_type,
        condition_id=condition_id,
        spread_bps=spread_bps,
        bid_depth_notional=bid_depth_notional,
        ask_depth_notional=ask_depth_notional,
        book_depth_notional=book_depth_notional,
        capacity_notional=capacity_notional,
        forecast_probability=forecast_probability,
        book_ts="100",
        entry_ts=101.0,
        ask_book_levels="[[0.5, 100.0]]",
        bid_book_levels="[[0.5, 100.0]]",
        fees_bps=0.0,
        markout_5m_bps=markout_5m_bps,
        markout_status_by_horizon={"5m": "observed"} if markout_5m_bps is not None else {},
        resolution_status="resolved" if net_pnl is not None else "",
        resolution_price=0.56 if net_pnl is not None and net_pnl >= 0 else 0.44,
        resolved_win_loss="win" if net_pnl is not None and net_pnl >= 0 else "loss" if net_pnl is not None else "",
        gross_resolution_pnl=net_pnl,
        net_resolution_pnl=net_pnl,
    )


def test_shadow_execution_replay_artifact_includes_enriched_prior_markouts(tmp_path) -> None:
    current = _shadow_obs(family="fam", candidate_key="current", net_pnl=None, entry_edge_bps=0.0, cycle_id=11)
    enriched_prior = replace(
        _shadow_obs(
            family="fam",
            candidate_key="prior",
            net_pnl=None,
            entry_edge_bps=0.0,
            cycle_id=10,
            spread_slippage_bps=5.0,
        ),
        markout_30m_bps=-5.0,
        markout_2h_bps=-7.5,
        markout_status_by_horizon=(
            ("5m", "stale"),
            ("30m", "observed"),
            ("2h", "observed"),
            ("24h", "pending"),
        ),
    )

    replay_sources_by_cycle = _shadow_execution_replay_observations_by_artifact_cycle(
        current_cycle_id=11,
        current_observations=[current],
        prior_observations=[enriched_prior],
        enriched_prior_observations=[enriched_prior],
    )
    replay_sources = replay_sources_by_cycle[10]
    replay_rows = build_shadow_execution_replay(replay_sources)
    replay_payloads = [shadow_execution_replay_row_to_dict(row) for row in replay_rows]

    assert replay_sources_by_cycle[11] == [current]
    assert replay_sources == [enriched_prior]
    prior_payload = replay_payloads[0]
    assert prior_payload["candidate_key"] == "prior"
    assert prior_payload["observed_markout_bps_by_horizon"] == {"30m": -5.0, "2h": -7.5}
    assert prior_payload["net_markout_after_entry_cost_bps_by_horizon"] == {"30m": -10.0, "2h": -12.5}
    assert prior_payload["markout_status_by_horizon"] == {
        "5m": "stale",
        "30m": "observed",
        "2h": "observed",
        "24h": "pending",
    }
    assert prior_payload["observed_markout_horizon_count"] == 2

    artifact = build_shadow_execution_replay_artifact(10, replay_rows)
    (tmp_path / "shadow-execution-replay-cycle-10.json").write_text(json.dumps(artifact), encoding="utf-8")
    rollup = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()
    [family] = rollup["family_rollups"]
    assert family["observed_markout_count_by_horizon"] == {"30m": 1, "2h": 1}
    assert family["mean_net_markout_after_entry_cost_bps_by_horizon"] == {"30m": -10.0, "2h": -12.5}


def test_forecast_policy_shadow_pnl_cycle_summary_is_advisory_and_fail_closed_for_missing_metadata() -> None:
    observations = [
        _shadow_obs(family="alpha", candidate_key="current", net_pnl=1.0, entry_edge_bps=25.0, markout_5m_bps=20.0),
        _shadow_obs(family="alpha", candidate_key="missing", net_pnl=2.0, entry_edge_bps=30.0, markout_5m_bps=30.0),
    ]
    evidence = [
        {
            "candidate_key": "current",
            "base_validation_score": 0.9,
            "semantic_penalty": 0.0,
            "forecast_shadow_tier": "robust",
            "shadow_promotion_eligible": True,
            "promotion_block_reasons": [],
            "governance_reasons": [],
            "validation_overlay_reasons": [],
        }
    ]

    summary = _build_forecast_policy_shadow_pnl_cycle_summary(
        observations,
        evidence,
        promote_threshold=0.8,
        min_resolved_or_markout_samples=1,
    )

    assert summary["forecast_policy_pnl_counterfactual_advisory_only"] is True
    assert summary["forecast_policy_pnl_counterfactual_not_for_runtime_policy"] is True
    assert summary["forecast_policy_pnl_counterfactual_policy_metadata_count"] == 2
    assert summary["forecast_policy_pnl_counterfactual_missing_policy_metadata_count"] == 0
    assert summary["current_policy_shadow_pnl"]["status"] == "available"
    assert summary["current_policy_shadow_pnl"]["total_net_resolution_pnl"] == 3.0
    assert summary["hybrid_forecast_shadow_pnl"]["total_net_resolution_pnl"] == 1.0
    assert summary["market_prior_only_shadow_pnl"]["status"] == "no_selection"


def test_forecast_policy_shadow_pnl_cycle_summary_recovers_forecast_only_relaxed_rows() -> None:
    observations = [
        _shadow_obs(
            family="alpha",
            candidate_key="relaxed-paper-v1|forecast-only",
            net_pnl=4.0,
            entry_edge_bps=50.0,
            markout_5m_bps=90.0,
            event_type="relaxed_paper_discovery_selected",
        )
    ]
    evidence = [
        {
            "candidate_key": "forecast-only",
            "base_validation_score": 0.95,
            "semantic_penalty": 0.0,
            "forecast_shadow_tier": "robust",
            "shadow_promotion_eligible": True,
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
            "governance_reasons": [],
            "validation_overlay_reasons": [],
        }
    ]

    summary = _build_forecast_policy_shadow_pnl_cycle_summary(
        observations,
        evidence,
        promote_threshold=0.8,
        min_resolved_or_markout_samples=1,
    )

    assert summary["forecast_policy_pnl_counterfactual_policy_metadata_count"] == 1
    assert summary["forecast_policy_pnl_counterfactual_missing_policy_metadata_count"] == 0
    assert summary["current_policy_shadow_pnl"]["status"] == "no_selection"
    assert summary["no_forecast_gate_shadow_pnl"]["total_net_resolution_pnl"] == 4.0
    assert summary["family_only_forecast_gate_shadow_pnl"]["total_net_resolution_pnl"] == 4.0
    assert summary["hybrid_forecast_shadow_pnl"]["total_net_resolution_pnl"] == 4.0


def test_forecast_policy_shadow_pnl_cycle_summary_does_not_recover_non_forecast_blocked_rows() -> None:
    observations = [
        _shadow_obs(
            family="alpha",
            candidate_key="relaxed-paper-v1|blocked",
            net_pnl=5.0,
            entry_edge_bps=40.0,
            markout_5m_bps=80.0,
            event_type="relaxed_paper_discovery_selected",
        )
    ]
    evidence = [
        {
            "candidate_key": "blocked",
            "base_validation_score": 0.95,
            "semantic_penalty": 0.0,
            "forecast_shadow_tier": "robust",
            "shadow_promotion_eligible": True,
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
            "governance_reasons": ["regime_halt"],
            "validation_overlay_reasons": [],
        }
    ]

    summary = _build_forecast_policy_shadow_pnl_cycle_summary(
        observations,
        evidence,
        promote_threshold=0.8,
        min_resolved_or_markout_samples=1,
    )

    assert summary["forecast_policy_pnl_counterfactual_advisory_only"] is True
    assert summary["forecast_policy_pnl_counterfactual_policy_metadata_count"] == 0
    assert summary["forecast_policy_pnl_counterfactual_missing_policy_metadata_count"] == 1
    assert summary["current_policy_shadow_pnl"]["status"] == "not_computed"
    assert summary["no_forecast_gate_shadow_pnl"]["status"] == "not_computed"
    assert summary["hybrid_forecast_shadow_pnl"]["status"] == "not_computed"


def test_monetization_scorecard_labels_segments_without_runtime_policy_effect() -> None:
    observations = [
        _shadow_obs(family="good", candidate_key=f"good-{idx}", net_pnl=0.11, entry_edge_bps=35.0, markout_5m_bps=60.0)
        for idx in range(4)
    ] + [
        _shadow_obs(family="bad", candidate_key=f"bad-{idx}", net_pnl=-0.05, entry_edge_bps=-12.0, markout_5m_bps=-40.0)
        for idx in range(3)
    ] + [
        _shadow_obs(family="thin", candidate_key="thin-1", net_pnl=None, entry_edge_bps=8.0, markout_5m_bps=15.0)
    ]

    summary = _build_monetization_scorecard_summary(
        observations,
        min_shadow_trade_candidates=2,
        min_resolved_or_markout_samples=2,
        intended_live_order_size=1.0,
        max_drawdown_risk_cap=10.0,
        live_readiness_blockers=("kill_switch_enabled",),
    )

    assert summary["monetization_scorecard_version"] == 1
    assert summary["monetization_advisory_only"] is True
    assert summary["monetization_not_for_runtime_policy"] is True
    assert summary["monetization_shadow_observation_count"] == 8
    assert summary["monetization_trade_candidate_count"] == 8
    assert summary["monetization_segment_count"] == 3
    assert summary["monetization_candidate_live_canary_segments"] == []
    assert summary["monetization_positive_watch_segments"] == ["family:good"]
    assert summary["monetization_negative_edge_segments"] == ["family:bad"]
    assert summary["monetization_insufficient_evidence_segments"] == ["family:thin"]
    [good] = [row for row in summary["monetization_candidate_segments"] if row["segment_id"] == "family:good"]
    assert good["profitability_label"] == "positive_watch"
    assert good["recommended_action"] == "advisory_positive_watch"
    assert good["advisory_only"] is True
    assert good["not_for_runtime_policy"] is True
    assert good["live_readiness_blockers"] == ["kill_switch_enabled"]
    assert "live_readiness_clear" in good["gate_failures"]


def test_polymarket_candidate_probe_quality_manifest_keeps_lifecycle_and_no_edge_semantics() -> None:
    summary = _build_polymarket_candidate_probe_quality_manifest(
        cycle_id=91,
        scan_volume_summary={
            "discovery_candidate_budget": 500000,
            "discovery_candidate_rows_seen": 117678,
            "discovery_discovered_total": 82774,
            "discovery_prefilter_passed_count": 29577,
            "discovery_book_probe_attempts": 3803,
            "discovery_usable_bundle_total": 2500,
            "discovery_drop_reason_counts": {"low_quality_batch_quote": 26940, "no_batch_quote": 26219},
            "discovery_manifest_ready": True,
            "probe_manifest_ready": True,
            "discovery_manifest_status_counts": {"passed": 82736, "skipped": 38},
            "probe_manifest_status_counts": {"failed": 1303, "skipped": 53159, "unprobed": 25774, "usable": 2500},
            "discovery_coverage_unprobed_prefiltered_count": 25774,
            "discovery_coverage_gap_reason_counts": {"usable_target_reached_before_prefilter_exhausted": 1},
            "discovery_universe_complete": False,
            "discovery_universe_blockers": ("usable_target_reached_before_prefilter_exhausted",),
            "discovery_market_limit_role": "usable_bundle_target_not_universe_cap",
        },
    )

    assert summary["polymarket_candidate_probe_quality_manifest_version"] == 1
    assert summary["polymarket_candidate_probe_quality_advisory_only"] is True
    assert summary["polymarket_candidate_probe_quality_not_for_runtime_policy"] is True
    assert summary["polymarket_candidate_probe_quality_ready"] is True
    assert summary["polymarket_candidate_probe_quality_low_quality_batch_quotes_executable_evidence"] is False
    assert summary["polymarket_candidate_probe_quality_no_edge_interpretation_allowed"] is False
    assert summary["polymarket_candidate_probe_quality_market_limit_is_universe_cap"] is False
    assert summary["polymarket_candidate_probe_quality_lifecycle_counts"] == {
        "universe_candidate_budget": 500000,
        "universe_candidate_rows_seen": 117678,
        "deduped_discovered_markets": 82774,
        "prefilter_passed_candidates": 29577,
        "quote_shortlist_candidates": 29577,
        "book_probe_attempts": 3803,
        "executable_evidence_bundles": 2500,
    }
    assert summary["polymarket_candidate_probe_quality_low_quality_batch_quote_count"] == 26940
    assert summary["polymarket_candidate_probe_quality_no_batch_quote_count"] == 26219
    assert summary["polymarket_candidate_probe_quality_probe_manifest_status_counts"] == {
        "failed": 1303,
        "skipped": 53159,
        "unprobed": 25774,
        "usable": 2500,
    }
    assert summary["polymarket_candidate_probe_quality_blockers"] == [
        "coverage_gap:usable_target_reached_before_prefilter_exhausted",
        "universe:usable_target_reached_before_prefilter_exhausted",
    ]


def test_polymarket_candidate_probe_quality_manifest_blocks_no_edge_semantics_without_lifecycle_evidence() -> None:
    summary = _build_polymarket_candidate_probe_quality_manifest(
        cycle_id=92,
        scan_volume_summary={
            "discovery_manifest_ready": True,
            "probe_manifest_ready": True,
            "discovery_universe_complete": True,
            "discovery_coverage_gap_reason_counts": {},
            "discovery_universe_blockers": (),
        },
    )

    assert summary["polymarket_candidate_probe_quality_ready"] is False
    assert summary["polymarket_candidate_probe_quality_no_edge_interpretation_allowed"] is False
    assert summary["polymarket_candidate_probe_quality_blockers"] == [
        "no_book_probe_attempts",
        "no_candidate_rows_seen",
        "no_prefilter_passed_candidates",
        "no_quote_shortlist_candidates",
    ]


def test_observe_sample_quality_scorecard_is_advisory_and_fail_closed_on_gaps() -> None:
    summary = _build_observe_sample_quality_scorecard(
        cycle_id=77,
        scan_volume_summary={
            "discovery_usable_bundle_total": 500,
            "discovery_book_probe_attempts": 500,
            "discovery_book_probe_budget": 1000,
            "endpoint_error_counts": {},
            "degradation_reasons": [],
            "quote_book_freshness_row_count": 1,
            "quote_book_freshness_bundle_count": 1,
            "quote_book_freshness_row_issue_counts": {},
            "quote_book_freshness_bundle_issue_counts": {},
            "quote_book_freshness_max_age_seconds": 1.2,
            "quote_book_freshness_staleness_threshold_seconds": 120.0,
            "quote_book_freshness_ready": True,
        },
        shadow_execution_replay_summary={"shadow_execution_replay_artifact_row_count": 100},
        hyperliquid_observe_summary={"hyperliquid_observe_row_count": 2, "hyperliquid_observe_degraded": False},
        cross_venue_ev_summary={"cross_venue_ev_row_count": 2000, "cross_venue_ev_available_count": 2000},
    )

    assert summary["observe_sample_quality_advisory_only"] is True
    assert summary["observe_sample_quality_not_for_runtime_policy"] is True
    assert summary["observe_sample_quality_runtime_policy_changed"] is False
    assert summary["observe_sample_quality_live_execution_authorized"] is False
    assert summary["observe_sample_quality_status"] == "observe_sample_quality_ready_for_analysis"
    assert summary["observe_sample_quality_blocker_counts"] == {}
    assert summary["observe_sample_quality_polymarket_usable_bundle_rate"] == 1.0
    assert summary["observe_sample_quality_cross_venue_ev_rows"] == 2000
    assert summary["observe_sample_quality_quote_book_freshness_row_count"] == 1
    assert summary["observe_sample_quality_quote_book_freshness_bundle_count"] == 1
    assert summary["observe_sample_quality_quote_book_freshness_row_issue_counts"] == {}
    assert summary["observe_sample_quality_quote_book_freshness_bundle_issue_counts"] == {}
    assert summary["observe_sample_quality_quote_book_freshness_max_age_seconds"] == 1.2
    assert summary["observe_sample_quality_quote_book_freshness_staleness_threshold_seconds"] == 120.0
    assert summary["observe_sample_quality_quote_book_freshness_ready"] is True
    assert summary["observe_profitability_calibration_advisory_only"] is True
    assert summary["observe_profitability_calibration_not_for_runtime_policy"] is True
    assert summary["observe_profitability_calibration_status"] == "calibration_sample_ready"
    assert summary["observe_profitability_calibration_live_execution_authorized"] is False
    assert summary["observe_profitability_calibration_blocker_counts"] == {}

    degraded = _build_observe_sample_quality_scorecard(
        cycle_id=78,
        scan_volume_summary={
            "discovery_usable_bundle_total": 0,
            "discovery_book_probe_attempts": 10,
            "discovery_book_probe_budget": 10,
            "endpoint_error_counts": {"get_book": 2},
            "degradation_reasons": ["endpoint_errors"],
            "quote_book_freshness_row_count": 0,
            "quote_book_freshness_bundle_count": 0,
            "quote_book_freshness_row_issue_counts": {},
            "quote_book_freshness_bundle_issue_counts": {},
            "quote_book_freshness_max_age_seconds": 0.0,
            "quote_book_freshness_staleness_threshold_seconds": 120.0,
            "quote_book_freshness_ready": False,
        },
        shadow_execution_replay_summary={"shadow_execution_replay_artifact_row_count": 0},
        hyperliquid_observe_summary={"hyperliquid_observe_row_count": 0, "hyperliquid_observe_degraded": True},
        cross_venue_ev_summary={"cross_venue_ev_row_count": 0, "cross_venue_ev_available_count": 0},
    )

    assert degraded["observe_sample_quality_status"] == "observe_sample_quality_blocked_or_insufficient"
    assert degraded["observe_sample_quality_cross_venue_coverage_reason_counts"] == {"no_hyperliquid_rows": 1}
    assert degraded["observe_sample_quality_blocker_counts"] == {
        "cross_venue_ev_missing": 1,
        "hyperliquid_degraded_or_missing": 1,
        "polymarket_endpoint_errors": 1,
        "polymarket_no_usable_bundles": 1,
        "shadow_replay_missing": 1,
    }
    assert degraded["observe_profitability_calibration_status"] == "calibration_sample_blocked_or_insufficient"
    assert degraded["observe_profitability_calibration_blocker_counts"] == {
        "cross_venue_ev_missing": 1,
        "hyperliquid_degraded_or_missing": 1,
        "insufficient_cross_venue_ev_rows": 1,
        "insufficient_polymarket_usable_bundles": 1,
        "insufficient_shadow_replay_rows": 1,
        "polymarket_endpoint_errors": 1,
        "polymarket_no_usable_bundles": 1,
        "shadow_replay_missing": 1,
    }
    zero_ev_available = _build_observe_sample_quality_scorecard(
        cycle_id=79,
        scan_volume_summary={"discovery_usable_bundle_total": 5, "discovery_book_probe_attempts": 5},
        shadow_execution_replay_summary={"shadow_execution_replay_artifact_row_count": 1},
        hyperliquid_observe_summary={"hyperliquid_observe_row_count": 2, "hyperliquid_observe_degraded": False},
        cross_venue_ev_summary={
            "cross_venue_ev_row_count": 10,
            "cross_venue_ev_available_count": 0,
            "coverage_reason_counts": {
                "missing_fee": 3,
                "negative_after_cost_edge": 7,
            },
        },
    )
    assert zero_ev_available["observe_sample_quality_status"] == "observe_sample_quality_blocked_or_insufficient"
    assert zero_ev_available["observe_sample_quality_blocker_counts"] == {"cross_venue_ev_unavailable": 1}
    assert zero_ev_available["observe_sample_quality_cross_venue_coverage_reason_counts"] == {
        "missing_fee": 3,
        "negative_after_cost_edge": 7,
    }
    assert zero_ev_available["observe_profitability_calibration_status"] == "calibration_sample_blocked_or_insufficient"
    assert zero_ev_available["observe_profitability_calibration_blocker_counts"] == {
        "cross_venue_ev_unavailable": 1,
        "insufficient_cross_venue_ev_rows": 1,
        "insufficient_polymarket_usable_bundles": 1,
        "insufficient_shadow_replay_rows": 1,
    }
    stale = _build_observe_sample_quality_scorecard(
        cycle_id=80,
        scan_volume_summary={
            "discovery_usable_bundle_total": 500,
            "discovery_book_probe_attempts": 500,
            "discovery_book_probe_budget": 1000,
            "endpoint_error_counts": {},
            "degradation_reasons": [],
            "cross_venue_ev_row_count": 2000,
            "cross_venue_ev_available_count": 2000,
            "hyperliquid_observe_row_count": 2,
            "hyperliquid_observe_degraded": False,
            "quote_book_freshness_row_count": 2,
            "quote_book_freshness_bundle_count": 2,
            "quote_book_freshness_row_issue_counts": {"stale_quote_book_timestamp": 1},
            "quote_book_freshness_bundle_issue_counts": {"stale_quote_book_timestamp": 1},
            "quote_book_freshness_max_age_seconds": 130.0,
            "quote_book_freshness_staleness_threshold_seconds": 120.0,
            "quote_book_freshness_ready": False,
            "shadow_execution_replay_artifact_row_count": 200,
        },
        shadow_execution_replay_summary={"shadow_execution_replay_artifact_row_count": 200},
        hyperliquid_observe_summary={
            "hyperliquid_observe_row_count": 2,
            "hyperliquid_observe_degraded": False,
        },
        cross_venue_ev_summary={"cross_venue_ev_row_count": 2000, "cross_venue_ev_available_count": 2000},
    )

    assert stale["observe_sample_quality_status"] == "observe_sample_quality_blocked_or_insufficient"
    assert stale["observe_sample_quality_blocker_counts"] == {
        "polymarket_quote_book_bundle_stale_quote_book_timestamp": 1,
        "polymarket_quote_book_stale_quote_book_timestamp": 1,
        "quote_book_freshness_not_ready": 1,
    }
    assert stale["observe_profitability_calibration_status"] == "calibration_sample_blocked_or_insufficient"
    assert stale["observe_profitability_calibration_blocker_counts"] == {
        "polymarket_quote_book_bundle_stale_quote_book_timestamp": 1,
        "polymarket_quote_book_stale_quote_book_timestamp": 1,
        "quote_book_freshness_not_ready": 1,
    }
    assert stale["observe_sample_quality_quote_book_freshness_row_issue_counts"] == {
        "stale_quote_book_timestamp": 1,
    }
    assert stale["observe_sample_quality_quote_book_freshness_bundle_issue_counts"] == {
        "stale_quote_book_timestamp": 1,
    }
    assert stale["observe_sample_quality_quote_book_freshness_max_age_seconds"] == 130.0
    assert stale["observe_sample_quality_quote_book_freshness_staleness_threshold_seconds"] == 120.0
    assert stale["observe_sample_quality_quote_book_freshness_ready"] is False


def test_monetization_candidate_distribution_persists_primary_focus_shadow_rows() -> None:
    observations = [
        _shadow_obs(
            family="momentum_exhaustion_reversal",
            candidate_key="mom-buy",
            net_pnl=None,
            entry_edge_bps=42.0,
            markout_5m_bps=55.0,
            cycle_id=10,
            trade_side="buy",
            entry_price=0.43,
            spread_slippage_bps=12.0,
            forecast_probability=0.62,
            condition_id="cond-mom-buy",
            requested_notional=5.0,
            executable_notional=5.0,
            capacity_notional=40.0,
            spread_bps=18.0,
            ask_depth_notional=42.0,
            book_depth_notional=80.0,
        ),
        _shadow_obs(
            family="momentum_exhaustion_reversal",
            candidate_key="mom-sell",
            net_pnl=None,
            entry_edge_bps=-8.0,
            cycle_id=10,
            trade_side="sell",
            entry_price=0.82,
            spread_slippage_bps=140.0,
            event_type="relaxed_paper_discovery_selected",
            condition_id="cond-mom-sell",
        ),
    ]

    summary = _build_monetization_candidate_distribution_summary(observations)

    assert summary["monetization_candidate_distribution_version"] == 1
    assert summary["monetization_candidate_distribution_advisory_only"] is True
    assert summary["monetization_candidate_distribution_not_for_runtime_policy"] is True
    assert summary["monetization_candidate_distribution_granularity"] == "shadow_observation_distribution_only"
    assert summary["monetization_candidate_distribution_count"] == 2
    assert summary["monetization_candidate_distribution_family_counts"] == {"momentum_exhaustion_reversal": 2}
    assert summary["monetization_candidate_distribution_identifier_coverage"] == {
        "candidate_count": 2,
        "token_id_available_count": 2,
        "token_id_missing_count": 0,
        "condition_id_available_count": 2,
        "condition_id_missing_count": 0,
        "readiness_label": "token_and_condition_ready",
    }

    rows = summary["monetization_candidate_distribution_rows"]
    assert [row["segment_id"] for row in rows] == [
        "family:momentum_exhaustion_reversal",
        "family:momentum_exhaustion_reversal",
    ]
    assert rows[0]["family"] == "momentum_exhaustion_reversal"
    assert rows[0]["market_id"] == "market-mom-buy"
    assert rows[0]["token_id"] == "token-mom-buy"
    assert rows[0]["condition_id"] == "cond-mom-buy"
    assert rows[0]["trade_side"] == "buy"
    assert rows[0]["source_type"] == "shadow_trade_observation"
    assert rows[0]["reference_price"] == 0.43
    assert rows[0]["expected_value_input_diagnostics"]["probability_available"] is True
    assert rows[0]["expected_value_diagnostics"]["positive_after_cost"] is None
    assert rows[0]["expected_value_diagnostics"]["probability_ev_available"] is False
    assert rows[0]["expected_value_diagnostics"]["economics_evidence_complete"] is False
    assert rows[0]["expected_value_diagnostics"]["economic_input_blockers"] == [
        "missing_adverse_selection_evidence",
    ]
    assert rows[0]["expected_value_diagnostics"]["spread_cost_probability_bps"] == 12.0
    assert rows[0]["expected_value_diagnostics"]["total_probability_cost_bps"] is None
    assert rows[0]["expected_value_diagnostics"]["break_even_probability"] is None
    assert rows[0]["expected_value_diagnostics"]["probability_margin_bps"] is None
    assert rows[0]["expected_value_diagnostics"]["not_for_runtime_policy"] is True
    assert rows[0]["requested_notional"] == 5.0
    assert rows[0]["executable_notional"] == 5.0
    assert rows[0]["executable_fill_ratio"] == 1.0
    assert rows[0]["capacity_notional"] == 40.0
    assert rows[0]["depth_utilization"] == 0.125
    assert rows[0]["spread_bps"] == 18.0
    assert rows[0]["ask_depth_notional"] == 42.0
    assert rows[0]["book_depth_notional"] == 80.0
    assert rows[0]["book_timestamp_utc"] == "100"
    assert rows[0]["quote_age_seconds"] == 1.0
    assert rows[0]["max_quote_age_seconds"] == 300.0
    assert rows[0]["max_safe_order_size"] == 5.0
    assert rows[0]["capacity_notional_p10"] == 5.0
    assert rows[0]["capacity_divergence_bps"] == 0.0
    assert rows[0]["expected_limit_price"] == 0.43
    assert rows[0]["shadow_expected_fill_price"] == 0.43
    assert rows[0]["paper_simulated_fill_price"] == 0.43
    assert rows[0]["live_observed_fill_price"] is None
    assert rows[0]["spread_at_decision_bps"] == 18.0
    assert rows[0]["spread_at_submit_bps"] == 18.0
    assert rows[0]["slippage_delta_bps"] == 0.0
    assert rows[0]["adverse_selection_delta_bps"] == 0.0
    assert rows[0]["cancel_replace_status"] == "not_applicable_paper_only"
    assert rows[0]["post_trade_markout_price"] == 0.43
    assert rows[0]["live_vs_shadow_mode"] == "paper_only_pre_live"
    assert rows[0]["fill_capacity_advisory_only"] is True
    assert rows[0]["fill_capacity_not_for_runtime_policy"] is True
    assert rows[0]["shadow_outcome_ev_diagnostics"] == {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": "observed_markout_proxy_available",
        "observed_horizons": ["5m"],
        "entry_cost_bps": 12.0,
        "markout_bps_by_horizon": {"5m": 55.0},
        "net_markout_after_entry_cost_bps_by_horizon": {"5m": 43.0},
        "positive_after_entry_cost_by_horizon": {"5m": True},
        "best_observed_horizon": "5m",
        "best_net_markout_after_entry_cost_bps": 43.0,
        "best_positive_after_entry_cost": True,
    }
    assert rows[0]["advisory_only"] is True
    assert rows[0]["not_for_runtime_policy"] is True
    assert rows[1]["condition_id"] == "cond-mom-sell"
    assert rows[1]["source_type"] == "relaxed_paper_shadow_observation"
    assert rows[1]["expected_value_input_diagnostics"]["probability_available"] is False
    assert rows[1]["shadow_outcome_ev_diagnostics"]["status"] == "missing_observed_markout"
    assert rows[1]["shadow_outcome_ev_diagnostics"]["not_for_runtime_policy"] is True


def test_monetization_candidate_distribution_ignores_degenerate_probability_placeholders() -> None:
    summary = _build_monetization_candidate_distribution_summary(
        [
            _shadow_obs(
                family="momentum_exhaustion_reversal",
                candidate_key="placeholder-one",
                net_pnl=None,
                entry_edge_bps=42.0,
                cycle_id=11,
                trade_side="buy",
                entry_price=0.43,
                spread_slippage_bps=12.0,
                forecast_probability=1.0,
                condition_id="cond-placeholder-one",
                requested_notional=5.0,
                executable_notional=5.0,
                capacity_notional=40.0,
                spread_bps=18.0,
                ask_depth_notional=42.0,
            )
        ]
    )

    [row] = summary["monetization_candidate_distribution_rows"]
    assert row["expected_value_input_diagnostics"]["probability_available"] is False
    assert row["expected_value_input_diagnostics"]["probability_source"] == "missing"
    assert row["expected_value_diagnostics"]["probability_ev_available"] is False
    assert row["expected_value_diagnostics"]["probability"] is None
    assert row["expected_value_diagnostics"]["status"] == "missing_probability"


def test_rejection_diagnostics_rolls_up_reasons_and_counterfactuals() -> None:
    candidate_evidence = [
        {
            "candidate_key": "candidate-1",
            "hypothesis_id": "h1",
            "family": "orderbook_imbalance_reversion",
            "decision": "reject",
            "governance_decision": "reject",
            "validation_decision": "reject",
            "validation_reason": "score below monitor threshold; drift_throttle=0.35",
            "governance_reasons": ["robustness_failed", "regime_halt"],
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
            "validation_overlay_reasons": ["forecast_shadow_mixed_penalty"],
            "drift_reasons": ["edge_drift_high", "vol_drift_high"],
            "live_reasons": ["not_promoted_for_live"],
            "regime_state": "halt",
            "base_validation_score": 0.86,
            "semantic_penalty": 0.02,
            "validation_score": 0.62,
            "adjusted_validation_score": 0.217,
            "forecast_probability_advisory": {"available": False, "source": "missing"},
        },
        {
            "candidate_key": "candidate-2",
            "hypothesis_id": "h2",
            "family": "liquidity_vacuum_dislocation",
            "decision": "reject",
            "governance_decision": "reject",
            "validation_decision": "monitor",
            "validation_reason": "monitor_only capped to monitor; drift_throttle=0.35",
            "governance_reasons": ["regime_halt"],
            "promotion_block_reasons": [],
            "validation_overlay_reasons": [],
            "drift_reasons": ["vol_drift_high"],
            "live_reasons": ["not_promoted_for_live"],
            "regime_state": "halt",
            "base_validation_score": 0.73,
            "semantic_penalty": 0.0,
            "validation_score": 0.54,
            "adjusted_validation_score": 0.189,
            "forecast_probability_advisory": {"available": False, "source": "missing"},
        },
    ]

    summary = _build_rejection_diagnostics_summary(
        candidate_evidence,
        regime_reasons=("extreme_volatility", "extreme_spread", "shallow_depth"),
        monitor_threshold=0.5,
        promote_threshold=0.76,
    )

    assert summary["rejection_diagnostics_version"] == 1
    assert summary["rejection_diagnostics_compare_only"] is True
    assert summary["rejection_diagnostics_not_for_runtime_policy"] is True
    assert summary["rejection_diagnostics_candidate_count"] == 2
    assert summary["rejection_diagnostics_rejected_count"] == 2
    assert summary["rejection_diagnostics_decision_counts"] == {"reject": 2}
    assert summary["rejection_diagnostics_validation_decision_counts"] == {"monitor": 1, "reject": 1}
    assert summary["rejection_diagnostics_governance_reason_counts"] == {
        "regime_halt": 2,
        "robustness_failed": 1,
    }
    assert summary["rejection_diagnostics_regime_state_counts"] == {"halt": 2}
    assert summary["rejection_diagnostics_regime_hard_reason_counts"] == {
        "extreme_spread": 2,
        "extreme_volatility": 2,
    }
    assert summary["rejection_diagnostics_regime_soft_reason_counts"] == {"shallow_depth": 2}
    assert summary["rejection_diagnostics_promotion_block_reason_counts"] == {
        "forecast_global_shadow_not_accepted": 1,
    }
    assert summary["rejection_diagnostics_drift_reason_counts"] == {
        "vol_drift_high": 2,
        "edge_drift_high": 1,
    }
    assert summary["rejection_diagnostics_counterfactual_without_drift_monitor_count"] == 2
    assert summary["rejection_diagnostics_counterfactual_without_drift_promote_count"] == 0
    assert summary["rejection_diagnostics_counterfactual_without_regime_halt_monitor_count"] == 2
    assert summary["rejection_diagnostics_monitor_before_governance_reject_count"] == 1
    assert summary["rejection_diagnostics_score_positive_forecast_blocked_count"] == 1
    assert summary["rejection_diagnostics_missing_forecast_probability_count"] == 2
    assert summary["rejection_diagnostics_top_family_reason_counts"][:3] == [
        {
            "family": "orderbook_imbalance_reversion",
            "reason": "regime_halt",
            "source": "governance_reasons",
            "count": 1,
        },
        {
            "family": "liquidity_vacuum_dislocation",
            "reason": "regime_halt",
            "source": "governance_reasons",
            "count": 1,
        },
        {
            "family": "orderbook_imbalance_reversion",
            "reason": "forecast_global_shadow_not_accepted",
            "source": "promotion_block_reasons",
            "count": 1,
        },
    ]


def _decision_entry_for_relaxed_paper(
    *,
    hypothesis_id: str,
    family: str,
    market_id: str,
    token_id: str,
    trade_side: str = "buy",
    decision: str = "reject",
    reference_price: float = 0.52,
    best_bid: float = 0.51,
    best_ask: float = 0.53,
) -> DecisionJournalEntry:
    return DecisionJournalEntry(
        cycle_id=77,
        hypothesis_id=hypothesis_id,
        market_id=market_id,
        decision=decision,
        decision_reason="forecast/live gated",
        validation_score=0.55,
        adjusted_score=0.35,
        regime_state="halt",
        live_allowed=False,
        live_reason="not_promoted_for_live,kill_switch_enabled",
        family=family,
        token_id=token_id,
        trade_side=trade_side,
        reference_price=reference_price,
        best_bid=best_bid,
        best_ask=best_ask,
        decision_ts=1_800_000_000.0,
    )


def test_relaxed_paper_discovery_logs_live_blocked_score_candidates_for_learning() -> None:
    candidate_key = _candidate_evidence_key(
        family="spread_dislocation_mean_reversion",
        market_id="m-relaxed",
        token_id="tok-relaxed",
        trade_side="buy",
        hypothesis_id="h-relaxed",
    )
    journal_entries = [
        _decision_entry_for_relaxed_paper(
            hypothesis_id="h-relaxed",
            family="spread_dislocation_mean_reversion",
            market_id="m-relaxed",
            token_id="tok-relaxed",
            decision="reject",
        )
    ]
    candidate_evidence = [
        {
            "candidate_key": candidate_key,
            "hypothesis_id": "h-relaxed",
            "family": "spread_dislocation_mean_reversion",
            "base_validation_score": 0.83,
            "semantic_penalty": 0.02,
            "validation_score": 0.31,
            "adjusted_validation_score": 0.19,
            "decision": "reject",
            "regime_state": "halt",
            "promotion_block_reasons": [
                "forecast_global_shadow_not_accepted",
                "regime_halt",
                "robustness_failed",
            ],
            "validation_overlay_reasons": ["semantic_risk_penalty"],
            "governance_reasons": [],
            "live_allowed": False,
            "live_reasons": ["not_promoted_for_live", "kill_switch_enabled"],
        }
    ]

    summary = _build_relaxed_paper_discovery_summary(
        candidate_evidence,
        journal_entries,
        enabled=True,
        score_threshold=0.60,
        max_observations=10,
    )

    assert summary["relaxed_paper_discovery_enabled"] is True
    assert summary["relaxed_paper_discovery_paper_only"] is True
    assert summary["relaxed_paper_discovery_not_for_live"] is True
    assert summary["relaxed_paper_discovery_score_threshold_candidate_count"] == 1
    assert summary["relaxed_paper_discovery_selected_candidate_count"] == 1
    assert summary["relaxed_paper_discovery_incremental_observation_count"] == 1
    assert summary["relaxed_paper_discovery_blocked_by_live_gate_count"] == 1
    assert summary["relaxed_paper_discovery_blocked_by_live_gate_reason_counts"] == {
        "forecast_global_shadow_not_accepted": 1,
        "kill_switch_enabled": 1,
        "not_promoted_for_live": 1,
        "regime_halt": 1,
        "robustness_failed": 1,
        "semantic_risk_penalty": 1,
    }
    assert summary["relaxed_paper_discovery_incremental_candidate_keys"] == [candidate_key]
    assert summary["relaxed_paper_discovery_top_candidates"] == [
        {
            "candidate_key": candidate_key,
            "hypothesis_id": "h-relaxed",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-relaxed",
            "token_id": "tok-relaxed",
            "trade_side": "buy",
            "strict_policy_decision": "reject",
            "relaxed_paper_discovery_tier": "score_only_even_if_live_blocked",
            "paper_only": True,
            "not_for_live": True,
            "blocked_by_live_gates": True,
            "blocked_by_live_gate_reasons": [
                "forecast_global_shadow_not_accepted",
                "kill_switch_enabled",
                "not_promoted_for_live",
                "regime_halt",
                "robustness_failed",
                "semantic_risk_penalty",
            ],
            "relaxed_validation_score": 0.81,
            "base_validation_score": 0.83,
            "semantic_penalty": 0.02,
            "validation_score": 0.31,
            "adjusted_validation_score": 0.19,
            "reference_price": 0.52,
            "executable_price": 0.53,
            "promotion_block_reasons": [
                "forecast_global_shadow_not_accepted",
                "regime_halt",
                "robustness_failed",
            ],
            "validation_overlay_reasons": ["semantic_risk_penalty"],
            "governance_reasons": [],
            "live_reasons": ["kill_switch_enabled", "not_promoted_for_live"],
        }
    ]


def test_relaxed_paper_shadow_observations_are_tagged_not_for_live() -> None:
    journal_entry = _decision_entry_for_relaxed_paper(
        hypothesis_id="h-relaxed",
        family="spread_dislocation_mean_reversion",
        market_id="m-relaxed",
        token_id="tok-relaxed",
        decision="reject",
        reference_price=0.52,
        best_ask=0.53,
    )
    candidate_key = _candidate_evidence_key(
        family="spread_dislocation_mean_reversion",
        market_id="m-relaxed",
        token_id="tok-relaxed",
        trade_side="buy",
        hypothesis_id="h-relaxed",
    )

    observations = _build_relaxed_paper_shadow_observations(
        [candidate_key],
        [journal_entry],
        default_requested_notional=1.0,
    )

    assert len(observations) == 1
    observation = observations[0]
    assert observation.observation_status == "observed"
    assert observation.case_id.startswith("relaxed-paper-v1|")
    assert observation.candidate_key.startswith("relaxed-paper-v1|")
    assert observation.candidate_key.endswith(candidate_key)
    assert observation.event_type == "relaxed_paper_discovery_selected"
    assert observation.entry_price == 0.53


def test_relaxed_paper_discovery_is_disabled_by_default() -> None:
    summary = _build_relaxed_paper_discovery_summary(
        [],
        [],
        enabled=False,
        score_threshold=0.60,
        max_observations=10,
    )

    assert summary["relaxed_paper_discovery_enabled"] is False
    assert summary["relaxed_paper_discovery_selected_candidate_count"] == 0
    assert summary["relaxed_paper_discovery_incremental_observation_count"] == 0


def test_forecast_gate_relaxation_summary_is_compare_only_and_counts_relaxed_ladders() -> None:
    scorecards = ForecastScorecardSummary(
        scorecards=(),
        skipped_slices=(),
        family_consistency=(),
        family_leaderboard=(
            ForecastFamilyLeaderboardRow(
                family="fam_a",
                leaderboard_tier="warning",
                robust_across_horizons=False,
                accepted_horizon_share=0.5,
                recent_support_horizon_share=1.0,
                future_journal_support_horizon_share=1.0,
                warning_signal_count=1,
                warning_reasons=("not_robust",),
                mean_brier_improvement=0.04,
                mean_hybrid_net_pnl_bps=8.0,
            ),
        ),
        accepted_segment_keys=("fam_a@1",),
        rejected_segment_keys=("fam_c@1",),
        forecast_alpha_positive_segments=("fam_a@1", "fam_b@2"),
        forecast_harmful_segments=("fam_c@1",),
        forecast_insufficient_recent_segments=("fam_d@1",),
    )
    candidate_evidence = [
        {
            "family": "fam_a",
            "adjusted_validation_score": 0.82,
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
        },
        {
            "family": "fam_b",
            "adjusted_validation_score": 0.78,
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
        },
        {"family": "fam_c", "adjusted_validation_score": 0.91, "promotion_block_reasons": []},
        {"family": "fam_low", "adjusted_validation_score": 0.2, "promotion_block_reasons": []},
    ]

    summary = _build_forecast_gate_relaxation_summary(
        candidate_evidence,
        scorecards,
        promote_threshold=0.75,
    )

    assert summary["forecast_gate_relaxation_compare_only"] is True
    assert summary["forecast_gate_relaxation_not_for_runtime_policy"] is True
    assert summary["forecast_gate_relaxation_strict_advisory_segment_count"] == 0
    assert summary["forecast_gate_relaxation_scorecard_accepted_segment_count"] == 1
    assert summary["forecast_gate_relaxation_alpha_positive_segment_count"] == 2
    assert summary["forecast_gate_relaxation_harmful_segment_count"] == 1
    assert summary["forecast_gate_relaxation_score_positive_candidate_count"] == 3
    assert summary["forecast_gate_relaxation_forecast_blocked_score_positive_count"] == 2
    assert summary["forecast_gate_relaxation_ladder"] == [
        {"tier": "strict_advisory_segments", "score_positive_candidate_count": 0},
        {"tier": "scorecard_accepted_segments_no_family_robustness", "score_positive_candidate_count": 1},
        {"tier": "alpha_positive_segments", "score_positive_candidate_count": 2},
        {"tier": "no_forecast_gate_score_only", "score_positive_candidate_count": 3},
    ]
    assert summary["forecast_gate_relaxation_top_blocked_families"] == [
        {"family": "fam_a", "score_positive_forecast_blocked_count": 1},
        {"family": "fam_b", "score_positive_forecast_blocked_count": 1},
    ]


def test_build_hypotheses_propagates_token_id_from_scan_rows() -> None:
    rows = [
        {
            "id": "h1",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-safe",
            "token_id": "tok-yes",
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["token_id"] == "tok-yes"


def test_build_hypotheses_propagates_directional_metadata_from_scan_rows() -> None:
    rows = [
        {
            "id": "h1",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-safe",
            "token_id": "tok-yes",
            "trade_side": "sell",
            "reference_price": 0.61,
            "signal_strength": 0.73,
            "liquidity_score": 0.55,
            "volume": 4321,
            "rules_hash": "abc123",
            "market_snapshot_ts": "2026-04-22T08:10:00Z",
            "rules_snapshot_ts": "2026-04-22T08:11:00Z",
            "source_type": "official",
            "clarification_seen": True,
            "revised_data_sensitive": False,
            "late_resolution_source_exposure": True,
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["trade_side"] == "sell"
    assert built[0].metadata["reference_price"] == "0.61"
    assert built[0].metadata["signal_strength"] == "0.73"
    assert built[0].metadata["liquidity_score"] == "0.55"
    assert built[0].metadata["volume"] == "4321"
    assert built[0].metadata["rules_hash"] == "abc123"
    assert built[0].metadata["market_snapshot_ts"] == "2026-04-22T08:10:00Z"
    assert built[0].metadata["rules_snapshot_ts"] == "2026-04-22T08:11:00Z"
    assert built[0].metadata["source_type"] == "official"
    assert built[0].metadata["clarification_seen"] == "true"
    assert built[0].metadata["revised_data_sensitive"] == "false"
    assert built[0].metadata["late_resolution_source_exposure"] == "true"


def test_build_hypotheses_does_not_promote_invalid_clob_book_level_prices() -> None:
    invalid_bid_levels = [
        {"price": True, "size": "5"},
        {"price": False, "size": "5"},
        {"price": "not-a-price", "size": "5"},
        {"price": "nan", "size": "5"},
        {"price": "inf", "size": "5"},
        {"price": "0", "size": "5"},
        {"price": "-0.01", "size": "5"},
        {"price": "1.20", "size": "5"},
        [True, "5"],
        ["1.20", "5"],
    ]
    rows = [
        {
            "id": f"h-invalid-book-{idx}",
            "family": "spread_dislocation_mean_reversion",
            "market_id": f"m-invalid-book-{idx}",
            "token_id": f"tok-invalid-book-{idx}",
            "bid_book_levels": [level],
            "ask_book_levels": [{"price": "0.64", "size": "7"}],
            "rule": [],
        }
        for idx, level in enumerate(invalid_bid_levels)
    ]

    built = _build_hypotheses(rows)

    assert len(built) == len(invalid_bid_levels)
    for hypothesis in built:
        assert hypothesis.metadata["best_bid"] == "0.0"
        assert hypothesis.metadata["best_ask"] == "0.64"


def test_build_hypotheses_does_not_promote_invalid_clob_book_level_sizes() -> None:
    rows = [
        {
            "id": "h-invalid-bid-size",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-invalid-bid-size",
            "token_id": "tok-invalid-bid-size",
            "bid_book_levels": [{"price": "0.62", "size": "0"}],
            "ask_book_levels": [{"price": "0.64", "size": "7"}],
            "rule": [],
        },
        {
            "id": "h-invalid-ask-size",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-invalid-ask-size",
            "token_id": "tok-invalid-ask-size",
            "bid_book_levels": [{"price": "0.62", "size": "7"}],
            "ask_book_levels": [{"price": "0.64"}],
            "rule": [],
        },
        {
            "id": "h-bool-size",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-bool-size",
            "token_id": "tok-bool-size",
            "bid_book_levels": [[0.62, True]],
            "ask_book_levels": [[0.64, 7]],
            "rule": [],
        },
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 3
    assert built[0].metadata["best_bid"] == "0.0"
    assert built[0].metadata["best_ask"] == "0.64"
    assert built[1].metadata["best_bid"] == "0.62"
    assert built[1].metadata["best_ask"] == "0.0"
    assert built[2].metadata["best_bid"] == "0.0"
    assert built[2].metadata["best_ask"] == "0.64"


def test_build_hypotheses_blocks_explicit_best_prices_when_any_book_level_size_is_invalid() -> None:
    rows = [
        {
            "id": "h-explicit-invalid-non-top-size",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-explicit-invalid-non-top-size",
            "token_id": "tok-explicit-invalid-non-top-size",
            "best_bid": "0.62",
            "best_ask": "0.64",
            "bid_book_levels": [[0.62, 7], [0.61, 0]],
            "ask_book_levels": [[0.64, 7]],
            "rule": [],
        },
        {
            "id": "h-explicit-invalid-ask-non-top-size",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-explicit-invalid-ask-non-top-size",
            "token_id": "tok-explicit-invalid-ask-non-top-size",
            "best_bid": "0.62",
            "best_ask": "0.64",
            "bid_book_levels": [[0.62, 7]],
            "ask_book_levels": [[0.64, 7], [0.65, False]],
            "rule": [],
        },
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 2
    assert built[0].metadata["best_bid"] == "0.0"
    assert built[0].metadata["best_ask"] == "0.64"
    assert built[1].metadata["best_bid"] == "0.62"
    assert built[1].metadata["best_ask"] == "0.0"


def test_build_candidate_evidence_attaches_compare_only_expected_value_diagnostics() -> None:
    hypothesis = Hypothesis(
        hypothesis_id="h-ev",
        title="EV candidate",
        rationale="exercise EV diagnostics",
        confidence=0.91,
        metadata={
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-ev",
            "token_id": "tok-ev",
            "trade_side": "buy",
            "reference_price": "0.45",
            "model_probability": "0.52",
            "taker_base_fee": "8",
            "spread_bps": "4",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
            "source_type": "markets",
        },
    )
    non_probability_hypothesis = Hypothesis(
        hypothesis_id="h-nonprob",
        title="No explicit probability candidate",
        rationale="exercise EV input diagnostics",
        confidence=0.99,
        metadata={
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-nonprob",
            "token_id": "tok-nonprob",
            "trade_side": "buy",
            "reference_price": "0.41",
            "probability": "0.88",
            "signal_strength": "0.93",
            "confidence": "0.97",
            "source_type": "markets",
        },
    )
    trace = SimpleNamespace(
        hypothesis_id="h-ev",
        market_id="m-ev",
        governance_decision="promote",
        validation_decision="accept",
        validation_reason="score_met_promote_threshold",
        governance_reasons=("score_met_promote_threshold",),
        promotion_block_reasons=(),
        validation_overlay_reasons=(),
        shadow_promotion_eligible=True,
        shadow_evidence_required=False,
        forecast_shadow_tier="accepted",
        base_validation_score=0.9,
        validation_score=0.9,
        adjusted_validation_score=0.9,
        semantic_penalty=0.0,
        forecast_penalty=0.0,
        confidence_multiplier=1.0,
        drift_score=0.0,
        drift_reasons=(),
        regime_state="normal",
        live_allowed=False,
        live_reasons=(),
    )
    non_probability_trace = SimpleNamespace(
        hypothesis_id="h-nonprob",
        market_id="m-nonprob",
        governance_decision="monitor",
        validation_decision="monitor",
        validation_reason="score_met_monitor_threshold",
        governance_reasons=("score_met_monitor_threshold",),
        promotion_block_reasons=(),
        validation_overlay_reasons=(),
        shadow_promotion_eligible=True,
        shadow_evidence_required=False,
        forecast_shadow_tier="accepted",
        base_validation_score=0.7,
        validation_score=0.7,
        adjusted_validation_score=0.7,
        semantic_penalty=0.0,
        forecast_penalty=0.0,
        confidence_multiplier=1.0,
        drift_score=0.0,
        drift_reasons=(),
        regime_state="normal",
        live_allowed=False,
        live_reasons=(),
    )
    record = SimpleNamespace(
        proposed=[hypothesis, non_probability_hypothesis],
        decision_traces=[trace, non_probability_trace],
    )

    evidence = _build_candidate_evidence(record)

    assert len(evidence) == 2
    rows = {str(row["hypothesis_id"]): row for row in evidence}
    row = rows["h-ev"]
    assert row["decision"] == "promote"
    assert row["expected_value_diagnostics"]["advisory_only"] is True
    assert row["expected_value_diagnostics"]["probability_ev_available"] is True
    assert row["expected_value_diagnostics"]["price_source"] == "reference_price"
    assert row["expected_value_diagnostics"]["probability_source"] == "model_probability"
    assert row["expected_value_diagnostics"]["fee_bps"] == 4.4
    assert row["expected_value_diagnostics"]["fee_cost_bps"] == 1.98
    assert row["expected_value_diagnostics"]["spread_cost_bps"] == 2.0
    assert row["expected_value_diagnostics"]["spread_cost_probability_bps"] == 0.9
    assert row["expected_value_diagnostics"]["execution_cost_bps"] == 2.88
    assert row["expected_value_diagnostics"]["net_ev_bps"] == 697.12
    assert row["expected_value_diagnostics"]["positive_after_cost"] is True
    assert row["expected_value_input_diagnostics"]["version"] == 1
    assert row["expected_value_input_diagnostics"]["advisory_only"] is True
    assert row["expected_value_input_diagnostics"]["compare_only"] is True
    assert row["expected_value_input_diagnostics"]["probability_fields_present"] == [
        "model_probability",
    ]
    assert row["expected_value_input_diagnostics"]["probability_fields_missing"] == [
        "advisory_forecast_probability",
        "hybrid_probability",
        "forecast_probability",
        "predicted_probability",
    ]
    assert row["expected_value_input_diagnostics"]["price_fields_present"] == [
        "reference_price",
    ]
    assert row["expected_value_input_diagnostics"]["price_fields_missing"] == ["price"]
    assert row["expected_value_input_diagnostics"]["side_fields_present"] == [
        "trade_side",
    ]
    assert row["expected_value_input_diagnostics"]["side_fields_missing"] == [
        "side",
        "action",
    ]
    assert row["expected_value_input_diagnostics"]["probability_available"] is True
    assert row["expected_value_input_diagnostics"]["price_available"] is True
    assert row["expected_value_input_diagnostics"]["side_available"] is True
    assert row["expected_value_input_diagnostics"]["probability_recovery_candidate"] == "none"
    assert (
        row["expected_value_input_diagnostics"]["recovery_candidate_reason"]
        == "non_probability_fields_not_used"
    )

    non_probability_row = rows["h-nonprob"]
    input_diagnostics = non_probability_row["expected_value_input_diagnostics"]
    assert non_probability_row["expected_value_diagnostics"]["probability_ev_available"] is False
    assert "missing_probability" in non_probability_row["expected_value_diagnostics"]["unavailable_reasons"]
    assert input_diagnostics["probability_fields_present"] == []
    assert input_diagnostics["probability_fields_missing"] == [
        "advisory_forecast_probability",
        "hybrid_probability",
        "forecast_probability",
        "model_probability",
        "predicted_probability",
    ]
    assert input_diagnostics["probability_available"] is False
    assert input_diagnostics["price_available"] is True
    assert input_diagnostics["side_available"] is True
    assert input_diagnostics["probability_recovery_candidate"] == "none"
    assert input_diagnostics["recovery_candidate_reason"] == "non_probability_fields_not_used"


def test_build_candidate_evidence_applies_advisory_forecast_probability_compare_only() -> None:
    hypothesis = Hypothesis(
        hypothesis_id="h-advisory",
        title="Advisory probability candidate",
        rationale="exercise advisory forecast probability diagnostics",
        confidence=0.77,
        metadata={
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-advisory",
            "token_id": "tok-advisory",
            "trade_side": "buy",
            "reference_price": "0.42",
            "taker_base_fee": "8",
            "spread_bps": "2",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
            "source_type": "markets",
        },
    )
    trace = SimpleNamespace(
        hypothesis_id="h-advisory",
        market_id="m-advisory",
        governance_decision="monitor",
        validation_decision="monitor",
        validation_reason="score_met_monitor_threshold",
        governance_reasons=("score_met_monitor_threshold",),
        promotion_block_reasons=(),
        validation_overlay_reasons=(),
        shadow_promotion_eligible=True,
        shadow_evidence_required=False,
        forecast_shadow_tier="accepted",
        base_validation_score=0.7,
        validation_score=0.7,
        adjusted_validation_score=0.7,
        semantic_penalty=0.0,
        forecast_penalty=0.0,
        confidence_multiplier=1.0,
        drift_score=0.0,
        drift_reasons=(),
        regime_state="normal",
        live_allowed=False,
        live_reasons=(),
    )
    record = SimpleNamespace(proposed=[hypothesis], decision_traces=[trace])

    evidence = _build_candidate_evidence(
        record,
        advisory_forecast_probability_by_id={
            "h-advisory": {
                "forecast_probability": "0.55",
                "advisory_forecast_probability": "0.55",
                "advisory_forecast_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "advisory_forecast_probability_horizon": "1",
                "advisory_forecast_probability_samples": "6",
                "advisory_forecast_probability_advisory_only": "true",
                "advisory_forecast_probability_compare_only": "true",
                "advisory_forecast_probability_not_for_runtime_policy": "true",
            }
        },
    )

    assert hypothesis.metadata.get("forecast_probability", "") == ""
    assert len(evidence) == 1
    row = evidence[0]
    assert row["expected_value_diagnostics"]["probability_ev_available"] is True
    assert row["expected_value_diagnostics"]["probability_source"] == "advisory_forecast_probability"
    assert row["expected_value_diagnostics"]["positive_after_cost"] is True
    assert row["expected_value_input_diagnostics"]["probability_available"] is True
    assert row["expected_value_input_diagnostics"]["probability_fields_present"] == [
        "advisory_forecast_probability",
        "forecast_probability",
    ]
    assert row["forecast_probability_advisory"] == {
        "version": 1,
        "available": True,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "source": "accepted_forecast_scorecard_hybrid_model",
        "unavailable_reason": "",
        "probability": 0.55,
        "horizon": "1",
        "samples": 6,
        "market_prior": None,
        "residual": None,
        "family_bias": None,
        "global_bias": None,
    }



def test_advisory_forecast_probability_summary_explains_zero_availability() -> None:
    family = "spread_dislocation_mean_reversion"
    scorecard = ForecastScorecard(
        family=family,
        horizon=1,
        rows=24,
        evaluation=ForecastEvalResult(
            folds=(
                ForecastFoldMetrics(
                    train_size=12,
                    test_size=7,
                    baseline_brier=0.21,
                    hybrid_brier=0.22,
                    baseline_log_loss=0.62,
                    hybrid_log_loss=0.66,
                    baseline_calibration_error=0.12,
                    hybrid_calibration_error=0.19,
                    baseline_net_pnl_bps=0.0,
                    hybrid_net_pnl_bps=-2.0,
                    brier_improvement=-0.01,
                    log_loss_improvement=-0.04,
                    calibration_bucket_count=4,
                ),
            ),
            mean_baseline_brier=0.21,
            mean_hybrid_brier=0.22,
            mean_baseline_log_loss=0.62,
            mean_hybrid_log_loss=0.66,
            mean_baseline_calibration_error=0.12,
            mean_hybrid_calibration_error=0.19,
            mean_baseline_net_pnl_bps=0.0,
            mean_hybrid_net_pnl_bps=-2.0,
            accepted=False,
            mean_brier_improvement=-0.01,
            mean_log_loss_improvement=-0.04,
            calibration_bucket_count=4,
        ),
        market_counts={"m1": 24},
        recency=ForecastScorecardRecencyDiagnostics(
            recent_rows=24,
            legacy_rows=0,
            recent_row_share=1.0,
            sufficient_recent_rows=True,
        ),
        evidence=ForecastScorecardEvidenceDiagnostics(
            label_source_counts={"future_journal": 24},
            primary_label_source="future_journal",
            primary_label_source_share=1.0,
            future_journal_rows=24,
            future_journal_share=1.0,
            sufficient_future_journal_support=True,
        ),
    )
    summary = _build_advisory_forecast_probability_summary(
        [
            {
                "family": family,
                "forecast_probability_advisory": _advisory_forecast_probability_evidence(
                    {
                        "advisory_forecast_probability_unavailable_reason": "",
                        "forecast_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
                        "advisory_forecast_probability_advisory_only": "true",
                        "advisory_forecast_probability_compare_only": "true",
                        "advisory_forecast_probability_not_for_runtime_policy": "true",
                        "shadow_calibrated_forecast_probability_candidate": "true",
                        "shadow_calibrated_forecast_probability_source": "market_prior_only_bias",
                        "shadow_calibrated_forecast_probability_segment": f"{family}@1",
                        "shadow_calibrated_forecast_probability_gap_reduction": "0.057",
                        "shadow_calibrated_forecast_probability_shadow_accepted": "true",
                        "shadow_calibrated_forecast_probability_advisory_only": "true",
                        "shadow_calibrated_forecast_probability_compare_only": "true",
                        "shadow_calibrated_forecast_probability_not_for_runtime_policy": "true",
                    }
                ),
            },
            {
                "family": "other_family",
                "forecast_probability_advisory": _advisory_forecast_probability_evidence(
                    {
                        "advisory_forecast_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
                        "advisory_forecast_probability_advisory_only": "true",
                        "advisory_forecast_probability_compare_only": "true",
                        "advisory_forecast_probability_not_for_runtime_policy": "true",
                    }
                ),
            },
        ],
        forecast_scorecard_summary=ForecastScorecardSummary(
            scorecards=(scorecard,),
            skipped_slices=(),
            family_consistency=(),
            family_leaderboard=(),
            accepted_segment_keys=(),
            rejected_segment_keys=(f"{family}@1",),
        ),
    )

    assert summary["advisory_forecast_probability_available_count"] == 0
    assert summary["advisory_forecast_probability_unavailable_reason_counts"] == {
        "no_accepted_forecast_scorecard_segments": 2,
    }
    assert summary["advisory_forecast_probability_accepted_segments"] == []
    assert summary["advisory_forecast_probability_rejected_segments"] == [f"{family}@1"]
    assert summary["advisory_forecast_probability_scorecard_sample_counts"] == [
        {
            "family": family,
            "horizon": 1,
            "segment": f"{family}@1",
            "rows": 24,
            "forecast_metric_sample_count": 7,
            "accepted": False,
        }
    ]
    assert summary["advisory_forecast_probability_missing_by_family"] == {
        family: 1,
        "other_family": 1,
    }
    assert summary["shadow_calibrated_forecast_probability_candidate_count"] == 1
    assert summary["shadow_calibrated_forecast_probability_shadow_accepted_count"] == 1
    assert summary["shadow_calibrated_forecast_probability_source_counts"] == {"market_prior_only_bias": 1}
    assert summary["shadow_calibrated_forecast_probability_segment_counts"] == {f"{family}@1": 1}
    assert summary["shadow_calibrated_forecast_probability_gap_reduction_total"] == 0.057
    assert summary["shadow_calibrated_forecast_probability_not_for_runtime_policy"] is True
    assert summary["advisory_forecast_probability_not_for_runtime_policy"] is True

def test_advisory_forecast_probability_map_requires_accepted_forecast_evidence() -> None:
    family = "spread_dislocation_mean_reversion"
    hypothesis = Hypothesis(
        hypothesis_id="h-forecast",
        title="Forecast candidate",
        rationale="current candidate with no explicit probability",
        confidence=0.82,
        metadata={
            "family": family,
            "market_id": "m-forecast",
            "token_id": "tok-forecast",
            "trade_side": "buy",
            "reference_price": "0.45",
            "taker_base_fee": "8",
            "signal_strength": "0.80",
            "liquidity_score": "0.70",
            "spread_bps": "2",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
        },
    )
    samples = tuple(
        ForecastTrainingSample(
            timestamp=idx,
            realized_probability=0.68,
            horizon=1,
            label_source="future_journal",
            feature_vector=ForecastFeatureVector(
                hypothesis_id=f"hist-{idx}",
                market_id=f"hist-market-{idx}",
                family=family,
                market_prior=0.45,
                feature_values={
                    "signal_edge": 0.18,
                    "confidence_edge": 0.12,
                    "liquidity_edge": 0.10,
                    "spread_penalty": 0.01,
                },
            ),
        )
        for idx in range(6)
    )
    accepted_summary = ForecastScorecardSummary(
        scorecards=(
            ForecastScorecard(
                family=family,
                horizon=1,
                rows=24,
                evaluation=ForecastEvalResult(
                    folds=(
                        ForecastFoldMetrics(
                            train_size=12,
                            test_size=7,
                            baseline_brier=0.21,
                            hybrid_brier=0.18,
                            baseline_log_loss=0.62,
                            hybrid_log_loss=0.56,
                            baseline_calibration_error=0.12,
                            hybrid_calibration_error=0.09,
                            baseline_net_pnl_bps=0.0,
                            hybrid_net_pnl_bps=12.0,
                            brier_improvement=0.03,
                            log_loss_improvement=0.06,
                            calibration_bucket_count=4,
                        ),
                        ForecastFoldMetrics(
                            train_size=19,
                            test_size=5,
                            baseline_brier=0.21,
                            hybrid_brier=0.18,
                            baseline_log_loss=0.62,
                            hybrid_log_loss=0.56,
                            baseline_calibration_error=0.12,
                            hybrid_calibration_error=0.09,
                            baseline_net_pnl_bps=0.0,
                            hybrid_net_pnl_bps=12.0,
                            brier_improvement=0.03,
                            log_loss_improvement=0.06,
                            calibration_bucket_count=4,
                        ),
                    ),
                    mean_baseline_brier=0.21,
                    mean_hybrid_brier=0.18,
                    mean_baseline_log_loss=0.62,
                    mean_hybrid_log_loss=0.56,
                    mean_baseline_calibration_error=0.12,
                    mean_hybrid_calibration_error=0.09,
                    mean_baseline_net_pnl_bps=0.0,
                    mean_hybrid_net_pnl_bps=12.0,
                    accepted=True,
                    mean_brier_improvement=0.03,
                    mean_log_loss_improvement=0.06,
                    calibration_bucket_count=4,
                ),
                market_counts={},
                recency=ForecastScorecardRecencyDiagnostics(
                    recent_rows=24,
                    legacy_rows=0,
                    recent_row_share=1.0,
                    sufficient_recent_rows=True,
                ),
                evidence=ForecastScorecardEvidenceDiagnostics(
                    label_source_counts={"future_journal": 24},
                    primary_label_source="future_journal",
                    primary_label_source_share=1.0,
                    future_journal_rows=24,
                    future_journal_share=1.0,
                    sufficient_future_journal_support=True,
                ),
            ),
        ),
        skipped_slices=(),
        family_consistency=(),
        family_leaderboard=(
            ForecastFamilyLeaderboardRow(
                family=family,
                leaderboard_tier="robust",
                robust_across_horizons=True,
                accepted_horizon_share=1.0,
                recent_support_horizon_share=1.0,
                future_journal_support_horizon_share=1.0,
                warning_signal_count=0,
                warning_reasons=(),
                mean_brier_improvement=0.01,
                mean_hybrid_net_pnl_bps=12.0,
            ),
        ),
        accepted_segment_keys=(f"{family}@1",),
        rejected_segment_keys=(),
    )
    rejected_summary = ForecastScorecardSummary(
        scorecards=(),
        skipped_slices=(),
        family_consistency=(),
        family_leaderboard=(
            ForecastFamilyLeaderboardRow(
                family=family,
                leaderboard_tier="warning",
                robust_across_horizons=False,
                accepted_horizon_share=0.0,
                recent_support_horizon_share=1.0,
                future_journal_support_horizon_share=1.0,
                warning_signal_count=1,
                warning_reasons=("not_robust",),
                mean_brier_improvement=0.01,
                mean_hybrid_net_pnl_bps=12.0,
            ),
        ),
        accepted_segment_keys=(),
        rejected_segment_keys=(f"{family}@1",),
    )

    advisory_map = _build_advisory_forecast_probability_map(
        (hypothesis,),
        historical_forecast_samples=samples,
        forecast_scorecard_summary=accepted_summary,
    )
    assert set(advisory_map) == {"h-forecast"}
    payload = advisory_map["h-forecast"]
    assert payload["advisory_forecast_probability_source"] == "accepted_forecast_scorecard_hybrid_model"
    assert payload["forecast_model_version"] == "advisory_forecast_probability_v1"
    assert payload["forecast_gate_reason"] == "accepted_forecast_scorecard_hybrid_model"
    assert payload["forecast_accepted"] == "true"
    assert payload["advisory_forecast_probability_advisory_only"] == "true"
    assert payload["advisory_forecast_probability_compare_only"] == "true"
    assert payload["advisory_forecast_probability_not_for_runtime_policy"] == "true"
    assert payload["advisory_forecast_probability_horizon"] == "1"
    assert payload["advisory_forecast_probability_samples"] == "6"
    assert payload["forecast_brier_score"] == "0.18"
    assert payload["forecast_baseline_brier_score"] == "0.21"
    assert payload["forecast_log_loss"] == "0.56"
    assert payload["forecast_baseline_log_loss"] == "0.62"
    assert payload["calibration_bucket_count"] == "4"
    assert payload["forecast_metric_sample_count"] == "12"
    assert payload["forecast_metrics_advisory_only"] == "true"
    assert payload["forecast_metrics_not_for_runtime_policy"] == "true"
    assert payload["forecast_evaluation_mode"] == "walk_forward_oos"
    assert payload["leakage_check_passed"] == "true"
    assert 0.0 <= float(payload["forecast_probability"]) <= 1.0

    rejected_map = _build_advisory_forecast_probability_map(
        (hypothesis,),
        historical_forecast_samples=samples,
        forecast_scorecard_summary=rejected_summary,
    )
    assert rejected_map == {
        "h-forecast": {
            "forecast_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
            "advisory_forecast_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
            "forecast_gate_reason": "no_accepted_forecast_scorecard_segments",
            "forecast_accepted": "false",
            "advisory_forecast_probability_advisory_only": "true",
            "advisory_forecast_probability_compare_only": "true",
            "advisory_forecast_probability_not_for_runtime_policy": "true",
        }
    }
    no_segments_summary = ForecastScorecardSummary(
        scorecards=(),
        skipped_slices=(),
        family_consistency=(),
        family_leaderboard=(),
        accepted_segment_keys=(),
        rejected_segment_keys=(),
    )
    no_segments_map = _build_advisory_forecast_probability_map(
        (hypothesis,),
        historical_forecast_samples=samples,
        forecast_scorecard_summary=no_segments_summary,
    )
    assert no_segments_map["h-forecast"]["forecast_probability_unavailable_reason"] == "no_forecast_scorecard_segments"
    assert no_segments_map["h-forecast"]["forecast_gate_reason"] == "no_forecast_scorecard_segments"

    shadow_summary = ForecastScorecardSummary(
        scorecards=(
            ForecastScorecard(
                family=family,
                horizon=1,
                rows=24,
                evaluation=ForecastEvalResult(
                    folds=(),
                    mean_baseline_brier=0.21,
                    mean_hybrid_brier=0.23,
                    mean_baseline_log_loss=0.62,
                    mean_hybrid_log_loss=0.66,
                    mean_baseline_calibration_error=0.12,
                    mean_hybrid_calibration_error=0.18,
                    mean_baseline_net_pnl_bps=0.0,
                    mean_hybrid_net_pnl_bps=-3.0,
                    accepted=False,
                    mean_brier_improvement=-0.02,
                    mean_log_loss_improvement=-0.04,
                    calibration_bucket_count=4,
                ),
                market_counts={"m1": 24},
                recency=ForecastScorecardRecencyDiagnostics(
                    recent_rows=24,
                    legacy_rows=0,
                    recent_row_share=1.0,
                    sufficient_recent_rows=True,
                ),
                evidence=ForecastScorecardEvidenceDiagnostics(
                    label_source_counts={"future_journal": 24},
                    primary_label_source="future_journal",
                    primary_label_source_share=1.0,
                    future_journal_rows=24,
                    future_journal_share=1.0,
                    sufficient_future_journal_support=True,
                ),
                calibration_shadow_experiment=ForecastScorecardCalibrationShadowExperiment(
                    family=family,
                    horizon=1,
                    candidate_label="market_prior_only_bias",
                    current_brier_improvement_gap=0.02,
                    shadow_brier_improvement_gap=0.001,
                    current_log_loss_improvement_gap=0.04,
                    shadow_log_loss_improvement_gap=0.002,
                    current_net_pnl_delta_gap_bps=3.0,
                    shadow_net_pnl_delta_gap_bps=0.0,
                    shadow_brier_improvement=-0.001,
                    shadow_log_loss_improvement=-0.002,
                    shadow_net_pnl_delta_bps=0.0,
                    shadow_accepted=True,
                ),
            ),
        ),
        skipped_slices=(),
        family_consistency=(),
        family_leaderboard=(),
        accepted_segment_keys=(),
        rejected_segment_keys=(f"{family}@1",),
    )
    shadow_map = _build_advisory_forecast_probability_map(
        (hypothesis,),
        historical_forecast_samples=samples,
        forecast_scorecard_summary=shadow_summary,
    )
    shadow_payload = shadow_map["h-forecast"]
    assert shadow_payload["forecast_accepted"] == "false"
    assert shadow_payload["forecast_probability_unavailable_reason"] == "no_accepted_forecast_scorecard_segments"
    assert "forecast_probability" not in shadow_payload
    assert shadow_payload["shadow_calibrated_forecast_probability_candidate"] == "true"
    assert shadow_payload["shadow_calibrated_forecast_probability_source"] == "market_prior_only_bias"
    assert shadow_payload["shadow_calibrated_forecast_probability_segment"] == f"{family}@1"
    assert shadow_payload["shadow_calibrated_forecast_probability_gap_reduction"] == "0.057"
    assert shadow_payload["shadow_calibrated_forecast_probability_advisory_only"] == "true"
    assert shadow_payload["shadow_calibrated_forecast_probability_compare_only"] == "true"
    assert shadow_payload["shadow_calibrated_forecast_probability_not_for_runtime_policy"] == "true"
    shadow_evidence = _build_candidate_evidence(
        SimpleNamespace(
            proposed=[hypothesis],
            decision_traces=[
                SimpleNamespace(
                    hypothesis_id="h-forecast",
                    market_id="m-forecast",
                    governance_decision="monitor",
                    validation_decision="monitor",
                )
            ],
        ),
        advisory_forecast_probability_by_id=shadow_map,
    )[0]["forecast_probability_advisory"]
    assert shadow_evidence["available"] is False
    assert shadow_evidence["probability"] is None
    assert shadow_evidence["shadow_calibrated_candidate"] == {
        "available": True,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "source": "market_prior_only_bias",
        "segment": f"{family}@1",
        "gap_reduction": 0.057,
        "shadow_accepted": True,
    }

    explicit_probability_hypothesis = Hypothesis(
        hypothesis_id="h-explicit",
        title="Already explicit",
        rationale="do not overwrite upstream probability",
        confidence=0.82,
        metadata={**hypothesis.metadata, "model_probability": "0.51"},
    )
    assert (
        _build_advisory_forecast_probability_map(
            (explicit_probability_hypothesis,),
            historical_forecast_samples=samples,
            forecast_scorecard_summary=accepted_summary,
        )
        == {}
    )

    placeholder_zero_probability_hypothesis = Hypothesis(
        hypothesis_id="h-placeholder-zero",
        title="Placeholder zero probability",
        rationale="zero-valued scanner defaults must not block trusted advisory forecast probability evidence",
        confidence=0.82,
        metadata={
            **hypothesis.metadata,
            "model_probability": "0.0",
            "predicted_probability": "0.0",
            "forecast_probability": "0.0",
            "hybrid_probability": "0.0",
        },
    )
    zero_placeholder_map = _build_advisory_forecast_probability_map(
        (placeholder_zero_probability_hypothesis,),
        historical_forecast_samples=samples,
        forecast_scorecard_summary=accepted_summary,
    )
    assert set(zero_placeholder_map) == {"h-placeholder-zero"}
    zero_placeholder_evidence = _build_candidate_evidence(
        SimpleNamespace(
            proposed=[placeholder_zero_probability_hypothesis],
            decision_traces=[
                SimpleNamespace(
                    hypothesis_id="h-placeholder-zero",
                    market_id="m-forecast",
                    governance_decision="monitor",
                    validation_decision="monitor",
                )
            ],
        ),
        advisory_forecast_probability_by_id=zero_placeholder_map,
    )[0]
    assert zero_placeholder_evidence["expected_value_diagnostics"]["probability_ev_available"] is True
    assert zero_placeholder_evidence["expected_value_diagnostics"]["probability_source"] == "advisory_forecast_probability"
    assert zero_placeholder_evidence["expected_value_input_diagnostics"]["probability_source"] == "advisory_forecast_probability"
    assert zero_placeholder_evidence["forecast_probability_advisory"]["source"] == "accepted_forecast_scorecard_hybrid_model"
    assert zero_placeholder_evidence["forecast_probability_advisory"]["advisory_only"] is True
    assert zero_placeholder_evidence["forecast_probability_advisory"]["compare_only"] is True
    assert zero_placeholder_evidence["forecast_probability_advisory"]["not_for_runtime_policy"] is True


def test_build_hypotheses_propagates_claim_graph_metadata_from_scan_rows() -> None:
    rows = [
        {
            "id": "h-graph",
            "family": "oracle_lag_update_lag",
            "market_id": "m-graph",
            "token_id": "tok-graph",
            "claim_cluster_id": "semantic:claim-cpi-apr-2026",
            "claim_graph_peer_count": 1,
            "claim_graph_peer_market_ids": ["m-peer"],
            "claim_graph_relation_types": ["exact_equivalent"],
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["claim_cluster_id"] == "semantic:claim-cpi-apr-2026"
    assert built[0].metadata["claim_graph_peer_count"] == "1"
    assert built[0].metadata["claim_graph_peer_market_ids"] == "m-peer"
    assert built[0].metadata["claim_graph_relation_types"] == "exact_equivalent"


def test_build_hypotheses_propagates_structural_monitor_metadata_from_scan_rows() -> None:
    rows = [
        {
            "id": "structural-exact:m-graph",
            "family": "structural_exact_equivalent_monitor",
            "market_id": "m-graph",
            "token_id": "tok-graph",
            "monitor_only": True,
            "claim_relation_type": "exact_equivalent",
            "claim_relation_peer_count": 1,
            "claim_relation_peer_market_ids": ["m-peer"],
            "structural_pair_displayed_edge_bps": 900.0,
            "structural_pair_effective_spread_bps": 10.5,
            "structural_pair_slippage_reserve_bps": 7.6,
            "structural_pair_fee_floor_bps": 12.0,
            "structural_pair_target_notional": 25.0,
            "structural_pair_executable_notional": 19.5,
            "structural_pair_unfilled_notional": 5.5,
            "structural_pair_fill_ratio": 0.78,
            "structural_pair_partial_fill_status": "clipped",
            "structural_pair_capacity_bottleneck_market_ids": ["m-peer"],
            "structural_pair_depth_capacity_notional": 80.0,
            "structural_pair_depth_utilization": 0.312,
            "structural_pair_recommended_notional": 19.5,
            "structural_pair_recommended_edge_bps": 203.4,
            "structural_pair_composition_mode": "generalized_bundle",
            "structural_pair_composition_leg_count": 3,
            "structural_pair_composition_market_ids": ["m-graph", "m-peer", "m-third"],
            "structural_pair_search_leg_count": 4,
            "structural_pair_search_market_ids": ["m-fourth", "m-graph", "m-peer", "m-third"],
            "structural_pair_excluded_market_ids": ["m-fourth"],
            "structural_pair_selection_reason": "admissible_sub_basket",
            "structural_pair_admissible_combination_count": 3,
            "structural_pair_comparison_mode": "selected_subset_vs_full_bundle",
            "structural_pair_comparison_reference_market_ids": ["m-fourth", "m-graph", "m-peer", "m-third"],
            "structural_pair_comparison_reference_leg_count": 4,
            "structural_pair_comparison_reference_partial_fill_status": "clipped",
            "structural_pair_comparison_reference_viability_status": "thin",
            "structural_pair_comparison_reference_score": 0.244,
            "structural_pair_comparison_reference_recommended_notional": 6.0,
            "structural_pair_comparison_reference_recommended_edge_bps": 980.0,
            "structural_pair_comparison_score_delta": 0.118,
            "structural_pair_comparison_recommended_notional_delta": 13.5,
            "structural_pair_comparison_recommended_edge_bps_delta": -776.6,
            "structural_pair_comparison_degraded_market_ids": ["m-fourth"],
            "structural_pair_comparison_reasons": ["selected_subset_preserves_notional", "full_bundle_partial_fill_worse"],
            "structural_pair_comparison_reference_stress_leg_market_ids": ["m-fourth"],
            "structural_pair_comparison_reference_stress_driver_reasons": ["capacity_clipped"],
            "structural_pair_depth_asymmetry_ratio": 2.4,
            "structural_pair_resize_driver": "asymmetric_bundle_buffer",
            "structural_pair_resize_driver_market_ids": ["m-peer"],
            "structural_pair_stress_leg_market_ids": ["m-peer"],
            "structural_pair_stress_driver_reasons": ["resize_asymmetric_bundle_buffer", "depth_asymmetry"],
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["monitor_only"] == "true"
    assert built[0].metadata["claim_relation_type"] == "exact_equivalent"
    assert built[0].metadata["claim_relation_peer_count"] == "1"
    assert built[0].metadata["claim_relation_peer_market_ids"] == "m-peer"
    assert built[0].metadata["structural_pair_displayed_edge_bps"] == "900.0"
    assert built[0].metadata["structural_pair_effective_spread_bps"] == "10.5"
    assert built[0].metadata["structural_pair_slippage_reserve_bps"] == "7.6"
    assert built[0].metadata["structural_pair_fee_floor_bps"] == "12.0"
    assert built[0].metadata["structural_pair_target_notional"] == "25.0"
    assert built[0].metadata["structural_pair_executable_notional"] == "19.5"
    assert built[0].metadata["structural_pair_unfilled_notional"] == "5.5"
    assert built[0].metadata["structural_pair_fill_ratio"] == "0.78"
    assert built[0].metadata["structural_pair_partial_fill_status"] == "clipped"
    assert built[0].metadata["structural_pair_capacity_bottleneck_market_ids"] == "m-peer"
    assert built[0].metadata["structural_pair_depth_capacity_notional"] == "80.0"
    assert built[0].metadata["structural_pair_depth_utilization"] == "0.312"
    assert built[0].metadata["structural_pair_recommended_notional"] == "19.5"
    assert built[0].metadata["structural_pair_recommended_edge_bps"] == "203.4"
    assert built[0].metadata["structural_pair_composition_mode"] == "generalized_bundle"
    assert built[0].metadata["structural_pair_composition_leg_count"] == "3"
    assert built[0].metadata["structural_pair_composition_market_ids"] == "m-graph,m-peer,m-third"
    assert built[0].metadata["structural_pair_search_leg_count"] == "4"
    assert built[0].metadata["structural_pair_search_market_ids"] == "m-fourth,m-graph,m-peer,m-third"
    assert built[0].metadata["structural_pair_excluded_market_ids"] == "m-fourth"
    assert built[0].metadata["structural_pair_selection_reason"] == "admissible_sub_basket"
    assert built[0].metadata["structural_pair_admissible_combination_count"] == "3"
    assert built[0].metadata["structural_pair_comparison_mode"] == "selected_subset_vs_full_bundle"
    assert built[0].metadata["structural_pair_comparison_reference_market_ids"] == "m-fourth,m-graph,m-peer,m-third"
    assert built[0].metadata["structural_pair_comparison_reference_leg_count"] == "4"
    assert built[0].metadata["structural_pair_comparison_reference_partial_fill_status"] == "clipped"
    assert built[0].metadata["structural_pair_comparison_reference_viability_status"] == "thin"
    assert built[0].metadata["structural_pair_comparison_reference_score"] == "0.244"
    assert built[0].metadata["structural_pair_comparison_reference_recommended_notional"] == "6.0"
    assert built[0].metadata["structural_pair_comparison_reference_recommended_edge_bps"] == "980.0"
    assert built[0].metadata["structural_pair_comparison_score_delta"] == "0.118"
    assert built[0].metadata["structural_pair_comparison_recommended_notional_delta"] == "13.5"
    assert built[0].metadata["structural_pair_comparison_recommended_edge_bps_delta"] == "-776.6"
    assert built[0].metadata["structural_pair_comparison_degraded_market_ids"] == "m-fourth"
    assert built[0].metadata["structural_pair_comparison_reasons"] == "selected_subset_preserves_notional,full_bundle_partial_fill_worse"
    assert built[0].metadata["structural_pair_comparison_reference_stress_leg_market_ids"] == "m-fourth"
    assert built[0].metadata["structural_pair_comparison_reference_stress_driver_reasons"] == "capacity_clipped"
    assert built[0].metadata["structural_pair_depth_asymmetry_ratio"] == "2.4"
    assert built[0].metadata["structural_pair_resize_driver"] == "asymmetric_bundle_buffer"
    assert built[0].metadata["structural_pair_resize_driver_market_ids"] == "m-peer"
    assert built[0].metadata["structural_pair_stress_leg_market_ids"] == "m-peer"
    assert built[0].metadata["structural_pair_stress_driver_reasons"] == "resize_asymmetric_bundle_buffer,depth_asymmetry"


def test_build_hypotheses_propagates_semantic_risk_monitor_metadata_from_scan_rows() -> None:
    rows = [
        {
            "id": "semantic_resolution_risk_monitor:m-risk",
            "family": "semantic_resolution_risk_monitor",
            "market_id": "m-risk",
            "token_id": "tok-risk",
            "monitor_only": True,
            "semantic_risk_type": "resolution_risk",
            "semantic_risk_score": 0.55,
            "semantic_risk_level": "high",
            "semantic_risk_flags": ["clarification_seen", "revised_data_sensitive"],
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["monitor_only"] == "true"
    assert built[0].metadata["semantic_risk_type"] == "resolution_risk"
    assert built[0].metadata["semantic_risk_score"] == "0.55"
    assert built[0].metadata["semantic_risk_level"] == "high"
    assert built[0].metadata["semantic_risk_flags"] == "clarification_seen,revised_data_sensitive"


def test_build_hypotheses_propagates_semantic_shadow_metadata_from_scan_rows() -> None:
    rows = [
        {
            "id": "h-sem",
            "family": "oracle_lag_update_lag",
            "market_id": "m-sem",
            "token_id": "tok-sem",
            "semantic_claim_id": "claim-cpi-apr-2026",
            "semantic_claim_subject": "us cpi",
            "semantic_claim_comparator": "gt",
            "semantic_claim_threshold": "3%",
            "semantic_claim_time_scope": "2026-04",
            "semantic_claim_resolution_authority": "Official BLS CPI release",
            "semantic_claim_confidence": 0.82,
            "semantic_claim_provider": "dspy",
            "semantic_ambiguity_score": 0.21,
            "semantic_ambiguity_level": "low",
            "semantic_ambiguity_flags": ["shadow_safe"],
            "semantic_ambiguity_blocked": False,
            "semantic_ambiguity_provider": "dspy",
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["semantic_claim_id"] == "claim-cpi-apr-2026"
    assert built[0].metadata["semantic_claim_provider"] == "dspy"
    assert built[0].metadata["semantic_ambiguity_score"] == "0.21"
    assert built[0].metadata["semantic_ambiguity_level"] == "low"
    assert built[0].metadata["semantic_ambiguity_flags"] == "shadow_safe"
    assert built[0].metadata["semantic_ambiguity_provider"] == "dspy"


def test_run_single_cycle_respects_existing_observe_writer_lock(tmp_path, monkeypatch) -> None:
    def _unexpected_scan(self, limit: int = 50) -> list[dict]:
        raise AssertionError("scan should not run while writer lock is active")

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _unexpected_scan)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=43,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-safe",),
    )

    with _acquire_observe_cycle_lock(config.artifacts_dir, cycle_id=42):
        with pytest.raises(RuntimeError, match="observe_cycle_writer_lock_active"):
            run_single_cycle(config)

    assert not (config.artifacts_dir / ".observe-cycle.lock").exists()


def test_run_single_cycle_writes_artifact_and_journal(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "spread-mr:m-safe",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-safe",
                "rules_hash": "abc123",
                "rules_snapshot_ts": "2026-04-22T08:11:00Z",
                "source_type": "official",
                "clarification_seen": True,
                "revised_data_sensitive": False,
                "late_resolution_source_exposure": True,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=42,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-safe",),
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 42
    assert summary["proposed"] >= 1
    assert summary["decisions"] == summary["decision_traces"]
    assert summary["journal_entries"] == summary["decisions"]
    assert summary["execution_mode"] == "paper"
    assert summary["executions_reconciled"] == 0
    assert summary["executions_unreconciled"] == 0
    assert summary["executions_kill_switched"] == 0
    assert summary["guard_submit_error_streak"] == 0
    assert summary["guard_reconcile_error_streak"] == 0
    assert "execution_reason_counts" in summary
    assert "live_block_reason_counts" in summary
    assert summary["discovery_markets_primary_count"] == 0
    assert summary["discovery_markets_event_count"] == 0
    assert summary["discovery_discovered_total"] == 0
    assert summary["discovery_usable_bundle_total"] == 0
    assert summary["discovery_drop_reason_counts"] == {}
    assert summary["discovery_usable_bundle_target"] == 0
    assert summary["discovery_candidate_budget"] == 0
    assert summary["discovery_candidate_rows_seen"] == 0
    assert summary["discovery_duplicate_market_count"] == 0
    assert summary["discovery_book_probe_attempts"] == 0
    assert summary["discovery_usable_bundle_shortfall"] == 0
    assert summary["discovery_budget_exhausted"] is False
    assert summary["discovery_exhaustion_reason_counts"] == {}
    assert summary["scan_family_counts"] == {"spread_dislocation_mean_reversion": 1}
    assert summary["polymarket_outcome_parity_artifact_path"] == "polymarket-outcome-parity-cycle-42.json"
    assert summary["polymarket_outcome_parity_advisory_only"] is True
    assert summary["polymarket_outcome_parity_not_for_runtime_policy"] is True
    assert summary["polymarket_outcome_parity_generates_signals"] is False
    assert summary["polymarket_outcome_parity_row_count"] == 0
    assert summary["polymarket_outcome_parity_max_abs_gap_bps"] == 0.0
    assert summary["scan_source_counts"] == {}
    assert summary["shadow_counterfactual_current_promotes"] == summary["promoted"]
    assert summary["shadow_counterfactual_no_global_gate_promotes"] == summary["promoted"]
    assert summary["shadow_counterfactual_recovered_promotions"] == 0
    assert summary["shadow_counterfactual_recovered_family_counts"] == {}
    assert summary["shadow_counterfactual_still_blocked_reason_counts"] == {}

    artifact_path = config.artifacts_dir / "cycle-42.json"
    assert artifact_path.exists()
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["artifact_lineage_ready"] is True
    assert payload["artifact_lineage_writer_lock_enabled"] is True
    assert payload["artifact_lineage_atomic_writer_available"] is True
    assert payload["artifact_lineage_current_cycle_only"] is True
    assert payload["artifact_lineage_current_summary_excluded"] is True
    assert payload["artifact_lineage_row_count"] >= 1
    assert any(row["artifact_path"] == "observe-sample-quality-cycle-42.json" for row in payload["artifact_lineage_rows"])
    assert payload["cycle_id"] == 42
    assert "regime_state" in payload
    assert payload["scan_family_counts"] == {"spread_dislocation_mean_reversion": 1}
    assert payload["polymarket_outcome_parity_artifact_path"] == "polymarket-outcome-parity-cycle-42.json"
    parity_payload = json.loads(
        (config.artifacts_dir / "polymarket-outcome-parity-cycle-42.json").read_text(encoding="utf-8")
    )
    assert parity_payload == {
        "schema": "polymarket_outcome_parity_v1",
        "cycle_id": 42,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "paper_trade_authorized": False,
        "live_execution_authorized": False,
        "row_count": 0,
        "market_count": 0,
        "underround_count": 0,
        "overround_count": 0,
        "max_abs_gap_bps": 0.0,
        "max_underround_gap_bps": 0.0,
        "max_overround_gap_bps": 0.0,
        "total_book_depth_notional": 0.0,
        "max_book_depth_notional": 0.0,
        "source_type_counts": {},
        "evidence_quality_ready_count": 0,
        "evidence_quality_blocked_count": 0,
        "evidence_issue_counts": {},
        "evidence_quality_ready": False,
        "rows": [],
    }
    assert payload["scan_source_counts"] == {}
    assert payload["shadow_counterfactual_current_promotes"] == summary["shadow_counterfactual_current_promotes"]
    assert payload["shadow_counterfactual_no_global_gate_promotes"] == summary["shadow_counterfactual_no_global_gate_promotes"]
    assert payload["shadow_counterfactual_recovered_promotions"] == 0
    assert payload["shadow_counterfactual_recovered_family_counts"] == {}
    assert payload["shadow_counterfactual_still_blocked_reason_counts"] == {}
    assert payload["candidate_evidence_version"] == 1
    assert payload["candidate_evidence_available"] is True
    assert payload["candidate_evidence_count"] == payload["decision_traces"] == 1
    assert payload["candidate_evidence_truncated"] is False
    assert len(payload["candidate_evidence"]) == 1
    assert payload["rejection_diagnostics_version"] == 1
    assert payload["rejection_diagnostics_compare_only"] is True
    assert payload["rejection_diagnostics_not_for_runtime_policy"] is True
    assert payload["rejection_diagnostics_candidate_count"] == payload["candidate_evidence_count"]
    assert payload["rejection_diagnostics_rejected_count"] == payload["rejected"]
    assert isinstance(payload["rejection_diagnostics_governance_reason_counts"], dict)
    assert isinstance(payload["rejection_diagnostics_top_family_reason_counts"], list)
    candidate = payload["candidate_evidence"][0]
    assert candidate["hypothesis_id"] == "spread-mr:m-safe"
    assert candidate["candidate_key_stable"] is True
    assert candidate["market_id"] == "m-safe"
    assert candidate["family"] == "spread_dislocation_mean_reversion"
    assert candidate["source_type"] == "official"
    assert candidate["decision"] == candidate["governance_decision"]
    assert candidate["validation_reason"]
    assert isinstance(candidate["candidate_key"], str) and "market_id=m-safe" in candidate["candidate_key"]
    assert isinstance(candidate["promotion_block_reasons"], list)
    assert isinstance(candidate["validation_overlay_reasons"], list)
    assert isinstance(candidate["degradation_reasons"], list)

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=42)
    assert len(journal_rows) == 1
    assert journal_rows[0].rules_hash == "abc123"
    assert journal_rows[0].rules_snapshot_ts == "2026-04-22T08:11:00Z"
    assert journal_rows[0].source_type == "official"
    assert journal_rows[0].clarification_seen is True
    assert journal_rows[0].revised_data_sensitive is False
    assert journal_rows[0].late_resolution_source_exposure is True
    assert payload["phase4_ev_status"] == "phase4_compare_only_no_trusted_ev_evidence"
    assert payload["phase4_ev_operator_closeout_status"] == "phase4_ev_operator_closeout_blocked"
    assert payload["phase4_ev_operator_closeout_advisory_only"] is True
    assert payload["phase4_ev_operator_closeout_not_for_runtime_policy"] is True
    assert payload["phase4_ev_operator_closeout_runtime_policy_changed"] is False
    assert payload["phase4_ev_operator_closeout_live_execution_authorized"] is False
    assert payload["phase4_ev_operator_closeout_clob_submission_authorized"] is False
    assert payload["phase4_ev_operator_closeout_clob_cancellation_authorized"] is False
    assert payload["phase4_ev_operator_closeout_next_action"] == (
        "repair_expected_value_evidence_before_policy_discussion"
    )
    assert payload["observe_sample_quality_advisory_only"] is True
    assert payload["observe_sample_quality_not_for_runtime_policy"] is True
    assert payload["observe_sample_quality_runtime_policy_changed"] is False
    assert payload["observe_sample_quality_live_execution_authorized"] is False
    assert payload["observe_sample_quality_artifact_path"] == "observe-sample-quality-cycle-42.json"
    observe_quality_payload = json.loads(
        (config.artifacts_dir / "observe-sample-quality-cycle-42.json").read_text(encoding="utf-8")
    )
    assert observe_quality_payload["observe_sample_quality_cycle_id"] == 42
    assert observe_quality_payload["observe_sample_quality_advisory_only"] is True

    rollup = rollup_cycle_artifacts(config.artifacts_dir)
    phase4_rollup = rollup.phase4_ev_artifact_rollup_summary
    assert phase4_rollup["production_like_cycle_count"] == 1
    assert phase4_rollup["status_counts"] == {"phase4_compare_only_no_trusted_ev_evidence": 1}
    assert phase4_rollup["status"] == "phase4_compare_only_no_trusted_ev_evidence"



def test_run_cycle_generated_phase4_closeout_is_stable_in_report_cli_snapshots(
    tmp_path, monkeypatch, capsys
) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "spread-mr:m-report-snapshot",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-report-snapshot",
                "rules_hash": "abc123",
                "rules_snapshot_ts": "2026-04-22T08:11:00Z",
                "source_type": "official",
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=86,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-report-snapshot",),
    )

    run_single_cycle(config)

    assert monetization_report_main([str(config.artifacts_dir), "--latest-n", "1", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    promotion = payload["phase4_ev_promotion_summary"]
    consistency = promotion["operator_closeout_consistency_summary"]
    generated_snapshot = promotion["generated_artifact_snapshot_summary"]

    assert consistency["status"] == "phase4_ev_operator_closeout_consistent"
    assert generated_snapshot == {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": "phase4_ev_generated_artifact_snapshot_consistent",
        "next_action": "continue_phase4_generated_artifact_snapshot_regression",
        "generated_cycle_count": 1,
        "consistent_generated_cycle_count": 1,
        "inconsistent_generated_cycle_count": 0,
        "latest_cycle_id": 86,
        "latest_phase4_ev_status": "phase4_compare_only_no_trusted_ev_evidence",
        "latest_operator_closeout_status": "phase4_ev_operator_closeout_blocked",
        "issue_counts": {},
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
    }
    assert payload["phase4_ev_generated_artifact_snapshot_summary"] == generated_snapshot

    assert monetization_report_main([str(config.artifacts_dir), "--latest-n", "1", "--format", "markdown"]) == 0
    markdown = capsys.readouterr().out
    assert "- generated_artifact_snapshot: status=phase4_ev_generated_artifact_snapshot_consistent" in markdown
    assert "generated=1 consistent=1 inconsistent=0" in markdown
    assert "latest=86 phase4=phase4_compare_only_no_trusted_ev_evidence" in markdown
    assert "operator=phase4_ev_operator_closeout_blocked" in markdown
    assert "promotion_authorized=true" not in markdown.lower()
    assert "live_execution_authorized=true" not in markdown.lower()


def test_phase4_ev_operator_closeout_summary_maps_statuses_without_authorization() -> None:
    cases = {
        "phase4_compare_only_no_trusted_ev_evidence": "phase4_ev_operator_closeout_blocked",
        "phase4_compare_only_evidence_blocked": "phase4_ev_operator_closeout_blocked",
        "phase4_compare_only_policy_ev_mismatch_detected": "phase4_ev_operator_closeout_review_required",
        "phase4_compare_only_policy_ev_aligned_for_review": "phase4_ev_operator_closeout_human_review_only",
        "unexpected_status": "phase4_ev_operator_closeout_blocked",
    }
    for source_status, closeout_status in cases.items():
        summary = _build_phase4_ev_operator_closeout_summary(
            {
                "phase4_ev_status": source_status,
                "phase4_ev_next_action": "continue_human_review_no_runtime_policy_change",
            }
        )
        assert summary["phase4_ev_operator_closeout_source_status"] == source_status
        assert summary["phase4_ev_operator_closeout_status"] == closeout_status
        assert summary["phase4_ev_operator_closeout_advisory_only"] is True
        assert summary["phase4_ev_operator_closeout_not_for_runtime_policy"] is True
        assert summary["phase4_ev_operator_closeout_runtime_policy_changed"] is False
        assert summary["phase4_ev_operator_closeout_live_execution_authorized"] is False
        assert summary["phase4_ev_operator_closeout_clob_submission_authorized"] is False
        assert summary["phase4_ev_operator_closeout_clob_cancellation_authorized"] is False

    missing = _build_phase4_ev_operator_closeout_summary({})
    assert missing["phase4_ev_operator_closeout_status"] == "phase4_ev_operator_closeout_blocked"
    assert missing["phase4_ev_operator_closeout_source_status"] == "missing"
    assert missing["phase4_ev_operator_closeout_next_action"] == (
        "repair_missing_phase4_ev_status_before_policy_discussion"
    )


def test_run_single_cycle_uses_bounded_decision_journal_history(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "spread-mr:m-safe",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-safe",
                "rule": [],
            }
        ]

    calls: list[tuple[int | None, int | None]] = []
    original_list_decision_journal = JsonlStorage.list_decision_journal

    def _guarded_list_decision_journal(
        self,
        cycle_id: int | None = None,
        *,
        max_rows: int | None = None,
    ):
        calls.append((cycle_id, max_rows))
        if cycle_id is None and max_rows is None:
            raise AssertionError("run_single_cycle must not materialize the full decision journal")
        return original_list_decision_journal(self, cycle_id=cycle_id, max_rows=max_rows)

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr(JsonlStorage, "list_decision_journal", _guarded_list_decision_journal)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=43,
        enable_live=False,
        kill_switch=True,
        decision_journal_history_limit=3,
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 43
    assert (None, 3) in calls
    assert any(cycle_id == 43 for cycle_id, _ in calls)


def test_run_single_cycle_relaxed_paper_discovery_persists_live_blocked_rejects(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-relaxed",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-relaxed",
                "token_id": "tok-relaxed",
                "trade_side": "buy",
                "reference_price": 0.52,
                "best_bid": 0.51,
                "best_ask": 0.53,
                "mid_price": 0.52,
                "signal_strength": 1.0,
                "semantic_risk_score": 0.8,
                "semantic_risk_level": "high",
                "semantic_risk_flags": ["rule_ambiguity"],
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=44,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        promote_threshold=0.99,
        monitor_threshold=0.99,
        relaxed_paper_discovery_enabled=True,
        relaxed_paper_discovery_score_threshold=0.60,
        relaxed_paper_discovery_max_observations=5,
    )

    summary = run_single_cycle(config)

    assert summary["relaxed_paper_discovery_enabled"] is True
    assert summary["relaxed_paper_discovery_paper_only"] is True
    assert summary["relaxed_paper_discovery_not_for_live"] is True
    assert summary["relaxed_paper_discovery_score_threshold_candidate_count"] == 1
    assert summary["relaxed_paper_discovery_selected_candidate_count"] == 1
    assert summary["relaxed_paper_discovery_incremental_observation_count"] == 1
    assert summary["relaxed_paper_shadow_pnl_observation_count"] == 1
    assert summary["relaxed_paper_shadow_pnl_trade_candidate_count"] == 1
    assert summary["shadow_pnl_observation_count"] == 0
    assert summary["live_submit_attempts_in_cycle"] == 0
    assert summary["executions_submitted"] == 0

    stored = JsonlStorage(root_dir=config.storage_dir).list_shadow_trade_observations(cycle_id=44)
    assert len(stored) == 1
    assert stored[0].candidate_key.startswith("relaxed-paper-v1|")
    assert stored[0].event_type == "relaxed_paper_discovery_selected"
    assert stored[0].entry_price == 0.53

    artifact_payload = json.loads((config.artifacts_dir / "cycle-44.json").read_text(encoding="utf-8"))
    assert artifact_payload["relaxed_paper_discovery_selected_candidate_count"] == 1
    assert artifact_payload["relaxed_paper_shadow_pnl_observation_count"] == 1
    assert artifact_payload["monetization_scorecard_version"] == 1
    assert artifact_payload["monetization_advisory_only"] is True
    assert artifact_payload["monetization_not_for_runtime_policy"] is True
    assert artifact_payload["monetization_shadow_observation_count"] == 1
    assert artifact_payload["monetization_segment_count"] == 1
    assert artifact_payload["monetization_candidate_live_canary_segments"] == []
    assert artifact_payload["monetization_candidate_segments"][0]["segment_id"] == "family:spread_dislocation_mean_reversion"
    assert artifact_payload["monetization_candidate_segments"][0]["profitability_label"] == "insufficient_evidence"



def test_run_single_cycle_emits_scan_volume_report_fields(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_scan_report = ScanReport(
            discovery_markets_primary_count=1,
            discovery_markets_event_count=2,
            discovery_discovered_total=3,
            discovery_usable_bundle_total=2,
            discovery_drop_reason_counts={"no_usable_book": 1},
            discovery_usable_bundle_target=5,
            discovery_candidate_budget=15,
            discovery_candidate_rows_seen=9,
            discovery_duplicate_market_count=1,
            discovery_book_probe_attempts=4,
            discovery_usable_bundle_shortfall=3,
            discovery_budget_exhausted=True,
            discovery_exhaustion_reason_counts={"candidate_budget_exhausted": 1},
            collection_mode="full",
            endpoint_call_counts={
                "get_book": 4,
                "get_clob_market_info": 2,
                "get_midpoint": 4,
                "get_price": 4,
                "get_spread": 4,
                "get_trades": 2,
            },
            endpoint_error_counts={"get_book": 1},
            endpoint_error_samples={"get_book": ({"endpoint": "get_book", "error_type": "TimeoutError", "message": "book timed out [REDACTED]"},)},
            schema_miss_counts={"get_clob_market_info": 1},
            degraded=True,
            degradation_reasons=("endpoint_error:get_book", "schema_miss:get_clob_market_info"),
            discovery_sampling_mode="coverage_aware_budgeted",
            discovery_market_limit_role="usable_bundle_target_not_universe_cap",
            discovery_coverage_candidate_budget_exhausted=True,
            discovery_coverage_discovered_ratio=0.2,
            discovery_coverage_prefilter_ratio=0.75,
            discovery_coverage_book_probe_ratio=0.5,
            discovery_coverage_unprobed_prefiltered_count=4,
            discovery_coverage_gap_reason_counts={"candidate_budget_reached": 1},
            discovery_universe_complete=False,
            discovery_universe_stop_reason="usable_target_reached_before_prefilter_exhausted",
            discovery_universe_blockers=("candidate_budget_reached", "usable_target_reached_before_prefilter_exhausted"),
            discovery_manifest_rows=(
                {"market_id": "m-primary", "generated_at": "2026-05-07T00:00:00+00:00", "prefilter_status": "passed", "manifest_candidate_key": "m-primary"},
                {"market_id": "m-event", "generated_at": "2026-05-07T00:00:00+00:00", "prefilter_status": "skipped", "prefilter_block_reason": "no_usable_book", "manifest_candidate_key": "m-event"},
            ),
            probe_manifest_rows=(
                {"market_id": "m-primary", "generated_at": "2026-05-07T00:00:00+00:00", "probe_status": "usable", "manifest_candidate_key": "m-primary"},
                {"market_id": "m-event", "generated_at": "2026-05-07T00:00:00+00:00", "probe_status": "failed", "probe_block_reason": "no_usable_book", "manifest_candidate_key": "m-event"},
            ),
            discovery_manifest_ready=True,
            probe_manifest_ready=True,
            scan_family_counts={"spread_dislocation_mean_reversion": 2},
            scan_source_counts={"primary": 1, "event": 1},
            quote_book_freshness_row_count=2,
            quote_book_freshness_bundle_count=2,
            quote_book_freshness_row_issue_counts={"stale_quote_book_timestamp": 1},
            quote_book_freshness_bundle_issue_counts={"stale_quote_book_timestamp": 1},
            quote_book_freshness_max_age_seconds=130.0,
            quote_book_freshness_staleness_threshold_seconds=120.0,
            quote_book_freshness_ready=False,
        )
        return [
            {
                "id": "spread-mr:m-primary",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-primary",
                "token_id": "tok-primary",
                "rule": [],
            },
            {
                "id": "spread-mr:m-event",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-event",
                "token_id": "tok-event",
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=43,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["discovery_markets_primary_count"] == 1
    assert summary["discovery_markets_event_count"] == 2
    assert summary["discovery_discovered_total"] == 3
    assert summary["discovery_usable_bundle_total"] == 2
    assert summary["discovery_drop_reason_counts"] == {"no_usable_book": 1}
    assert summary["discovery_usable_bundle_target"] == 5
    assert summary["discovery_candidate_budget"] == 15
    assert summary["discovery_candidate_rows_seen"] == 9
    assert summary["discovery_duplicate_market_count"] == 1
    assert summary["discovery_book_probe_attempts"] == 4
    assert summary["discovery_usable_bundle_shortfall"] == 3
    assert summary["discovery_budget_exhausted"] is True
    assert summary["discovery_exhaustion_reason_counts"] == {"candidate_budget_exhausted": 1}
    assert summary["collection_mode"] == "full"
    assert summary["endpoint_call_counts"] == {
        "get_book": 4,
        "get_clob_market_info": 2,
        "get_midpoint": 4,
        "get_price": 4,
        "get_spread": 4,
        "get_trades": 2,
    }
    assert summary["endpoint_error_counts"] == {"get_book": 1}
    assert summary["endpoint_error_samples"] == {
        "get_book": ({"endpoint": "get_book", "error_type": "TimeoutError", "message": "book timed out [REDACTED]"},)
    }
    assert summary["schema_miss_counts"] == {"get_clob_market_info": 1}
    assert summary["degraded"] is True
    assert summary["degradation_reasons"] == ["endpoint_error:get_book", "schema_miss:get_clob_market_info"]
    assert summary["discovery_sampling_mode"] == "coverage_aware_budgeted"
    assert summary["discovery_market_limit_role"] == "usable_bundle_target_not_universe_cap"
    assert summary["discovery_coverage_candidate_budget_exhausted"] is True
    assert summary["discovery_coverage_discovered_ratio"] == 0.2
    assert summary["discovery_coverage_prefilter_ratio"] == 0.75
    assert summary["discovery_coverage_book_probe_ratio"] == 0.5
    assert summary["discovery_coverage_unprobed_prefiltered_count"] == 4
    assert summary["discovery_coverage_gap_reason_counts"] == {"candidate_budget_reached": 1}
    assert summary["discovery_universe_complete"] is False
    assert summary["discovery_universe_stop_reason"] == "usable_target_reached_before_prefilter_exhausted"
    assert summary["discovery_universe_blockers"] == [
        "candidate_budget_reached",
        "usable_target_reached_before_prefilter_exhausted",
    ]
    assert summary["discovery_manifest_ready"] is True
    assert summary["probe_manifest_ready"] is True
    assert summary["discovery_manifest_status_counts"] == {"passed": 1, "skipped": 1}
    assert summary["probe_manifest_status_counts"] == {"failed": 1, "usable": 1}
    assert summary["discovery_manifest_row_count"] == 2
    assert summary["probe_manifest_row_count"] == 2
    assert summary["discovery_manifest_truncated_count"] == 0
    assert summary["probe_manifest_truncated_count"] == 0
    assert summary["quote_book_freshness_row_count"] == 2
    assert summary["quote_book_freshness_bundle_count"] == 2
    assert summary["quote_book_freshness_row_issue_counts"] == {"stale_quote_book_timestamp": 1}
    assert summary["quote_book_freshness_bundle_issue_counts"] == {"stale_quote_book_timestamp": 1}
    assert summary["quote_book_freshness_max_age_seconds"] == 130.0
    assert summary["quote_book_freshness_staleness_threshold_seconds"] == 120.0
    assert summary["quote_book_freshness_ready"] is False
    assert [row["market_id"] for row in summary["discovery_manifest_rows_sample"]] == ["m-primary", "m-event"]
    assert [row["market_id"] for row in summary["probe_manifest_rows_sample"]] == ["m-primary", "m-event"]
    assert summary["scan_family_counts"] == {"spread_dislocation_mean_reversion": 2}
    assert summary["scan_source_counts"] == {"event": 1, "primary": 1}
    assert summary["polymarket_candidate_probe_quality_manifest_version"] == 1
    assert summary["polymarket_candidate_probe_quality_artifact_path"] == "polymarket-probe-quality-cycle-43.json"
    assert summary["polymarket_candidate_probe_quality_low_quality_batch_quotes_executable_evidence"] is False
    assert summary["polymarket_candidate_probe_quality_no_edge_interpretation_allowed"] is False
    assert summary["polymarket_candidate_probe_quality_lifecycle_counts"] == {
        "universe_candidate_budget": 15,
        "universe_candidate_rows_seen": 9,
        "deduped_discovered_markets": 3,
        "prefilter_passed_candidates": 0,
        "quote_shortlist_candidates": 8,
        "book_probe_attempts": 4,
        "executable_evidence_bundles": 2,
    }
    assert "no_prefilter_passed_candidates" in summary["polymarket_candidate_probe_quality_blockers"]

    artifact_path = config.artifacts_dir / "cycle-43.json"
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["discovery_markets_primary_count"] == 1
    assert payload["discovery_usable_bundle_target"] == 5
    assert payload["discovery_candidate_budget"] == 15
    assert payload["discovery_budget_exhausted"] is True
    assert payload["discovery_exhaustion_reason_counts"] == {"candidate_budget_exhausted": 1}
    assert payload["collection_mode"] == "full"
    assert payload["endpoint_call_counts"] == {
        "get_book": 4,
        "get_clob_market_info": 2,
        "get_midpoint": 4,
        "get_price": 4,
        "get_spread": 4,
        "get_trades": 2,
    }
    assert payload["endpoint_error_counts"] == {"get_book": 1}
    assert payload["endpoint_error_samples"] == {
        "get_book": [{"endpoint": "get_book", "error_type": "TimeoutError", "message": "book timed out [REDACTED]"}]
    }
    assert payload["schema_miss_counts"] == {"get_clob_market_info": 1}
    assert payload["degraded"] is True
    assert payload["degradation_reasons"] == ["endpoint_error:get_book", "schema_miss:get_clob_market_info"]
    assert payload["discovery_sampling_mode"] == "coverage_aware_budgeted"
    assert payload["discovery_market_limit_role"] == "usable_bundle_target_not_universe_cap"
    assert payload["discovery_coverage_candidate_budget_exhausted"] is True
    assert payload["discovery_coverage_gap_reason_counts"] == {"candidate_budget_reached": 1}
    assert payload["quote_book_freshness_row_count"] == 2
    assert payload["quote_book_freshness_bundle_count"] == 2
    assert payload["quote_book_freshness_row_issue_counts"] == {"stale_quote_book_timestamp": 1}
    assert payload["quote_book_freshness_bundle_issue_counts"] == {"stale_quote_book_timestamp": 1}
    assert payload["quote_book_freshness_max_age_seconds"] == 130.0
    assert payload["quote_book_freshness_staleness_threshold_seconds"] == 120.0
    assert payload["quote_book_freshness_ready"] is False
    assert payload["discovery_universe_complete"] is False
    assert payload["discovery_universe_stop_reason"] == "usable_target_reached_before_prefilter_exhausted"
    assert payload["discovery_universe_blockers"] == [
        "candidate_budget_reached",
        "usable_target_reached_before_prefilter_exhausted",
    ]
    assert payload["discovery_manifest_ready"] is True
    assert payload["probe_manifest_ready"] is True
    assert payload["discovery_manifest_status_counts"] == {"passed": 1, "skipped": 1}
    assert payload["probe_manifest_status_counts"] == {"failed": 1, "usable": 1}
    assert payload["discovery_manifest_row_count"] == 2
    assert payload["probe_manifest_row_count"] == 2
    assert payload["discovery_manifest_truncated_count"] == 0
    assert payload["probe_manifest_truncated_count"] == 0
    assert [row["market_id"] for row in payload["discovery_manifest_rows_sample"]] == ["m-primary", "m-event"]
    assert [row["market_id"] for row in payload["probe_manifest_rows_sample"]] == ["m-primary", "m-event"]
    assert payload["scan_source_counts"] == {"event": 1, "primary": 1}
    assert payload["polymarket_candidate_probe_quality_artifact_path"] == "polymarket-probe-quality-cycle-43.json"
    assert payload["polymarket_candidate_probe_quality_lifecycle_counts"]["executable_evidence_bundles"] == 2
    quality_payload = json.loads((config.artifacts_dir / "polymarket-probe-quality-cycle-43.json").read_text(encoding="utf-8"))
    assert quality_payload["polymarket_candidate_probe_quality_manifest_version"] == 1
    assert quality_payload["polymarket_candidate_probe_quality_low_quality_batch_quotes_executable_evidence"] is False
    assert quality_payload["polymarket_candidate_probe_quality_lifecycle_counts"]["book_probe_attempts"] == 4
    assert any(
        row["artifact_path"] == "polymarket-probe-quality-cycle-43.json"
        for row in payload["artifact_lineage_rows"]
    )


def test_run_single_cycle_passes_wide_discovery_controls_to_scanner(tmp_path, monkeypatch) -> None:
    received: dict[str, int | None] = {}

    def _fake_scan(
        self,
        limit: int = 50,
        *,
        discovery_limit: int | None = None,
        book_probe_limit: int | None = None,
        book_probe_chunk_size: int | None = None,
        book_probe_chunk_sleep_seconds: float | None = None,
    ) -> list[dict]:
        received.update(
            {
                "limit": limit,
                "discovery_limit": discovery_limit,
                "book_probe_limit": book_probe_limit,
                "book_probe_chunk_size": book_probe_chunk_size,
                "book_probe_chunk_sleep_seconds": book_probe_chunk_sleep_seconds,
            }
        )
        self.last_scan_report = ScanReport(
            discovery_markets_primary_count=800,
            discovery_markets_event_count=200,
            discovery_discovered_total=1000,
            discovery_usable_bundle_total=1,
            discovery_usable_bundle_target=50,
            discovery_candidate_budget=1000,
            discovery_candidate_rows_seen=1000,
            discovery_book_probe_attempts=25,
            discovery_wide_mode_enabled=True,
            discovery_prefilter_passed_count=320,
            discovery_book_probe_budget=25,
            discovery_book_probe_budget_exhausted=True,
            discovery_book_probe_chunk_size=25,
            discovery_book_probe_pause_count=0,
            discovery_gamma_pagination_enabled=True,
            discovery_gamma_page_size=500,
            discovery_gamma_markets_pages_fetched=2,
            discovery_gamma_events_pages_fetched=1,
            discovery_gamma_market_offsets=(0, 500),
            discovery_gamma_event_offsets=(0,),
            discovery_gamma_pagination_mode="keyset",
            discovery_gamma_keyset_missing_cursor_count=1,
            discovery_gamma_keyset_duplicate_cursor_count=2,
            collection_mode="book_only",
            endpoint_call_counts={"get_book": 50},
            data_mode_blocked_count=3,
            data_mode_blocked_family_counts={"momentum_exhaustion_reversal": 2, "orderbook_imbalance_reversion": 1},
            data_mode_blocked_reason_counts={"requires_trades_in_book_only": 2, "requires_market_info_in_book_only": 1},
        )
        return []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=50,
        discovery_limit=1000,
        book_probe_limit=25,
        book_probe_chunk_size=25,
        book_probe_chunk_sleep_seconds=0.05,
        cycle_id=44,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert received == {
        "limit": 50,
        "discovery_limit": 1000,
        "book_probe_limit": 25,
        "book_probe_chunk_size": 25,
        "book_probe_chunk_sleep_seconds": 0.05,
    }
    assert summary["discovery_wide_mode_enabled"] is True
    assert summary["discovery_prefilter_passed_count"] == 320
    assert summary["discovery_book_probe_budget"] == 25
    assert summary["discovery_book_probe_budget_exhausted"] is True
    assert summary["discovery_book_probe_chunk_size"] == 25
    assert summary["discovery_book_probe_pause_count"] == 0
    assert summary["discovery_gamma_market_offsets"] == [0, 500]
    assert summary["discovery_gamma_pagination_mode"] == "keyset"
    assert summary["discovery_gamma_keyset_missing_cursor_count"] == 1
    assert summary["discovery_gamma_keyset_duplicate_cursor_count"] == 2
    assert summary["collection_mode"] == "book_only"
    assert summary["data_mode_blocked_count"] == 3
    assert summary["data_mode_blocked_family_counts"] == {
        "momentum_exhaustion_reversal": 2,
        "orderbook_imbalance_reversion": 1,
    }
    assert summary["data_mode_blocked_reason_counts"] == {
        "requires_market_info_in_book_only": 1,
        "requires_trades_in_book_only": 2,
    }
    assert summary["endpoint_call_counts"] == {"get_book": 50}
    artifact_path = config.artifacts_dir / "cycle-44.json"
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["discovery_wide_mode_enabled"] is True
    assert payload["discovery_book_probe_budget"] == 25
    assert payload["discovery_book_probe_chunk_size"] == 25
    assert payload["discovery_book_probe_pause_count"] == 0
    assert payload["discovery_gamma_pagination_mode"] == "keyset"
    assert payload["discovery_gamma_keyset_missing_cursor_count"] == 1
    assert payload["discovery_gamma_keyset_duplicate_cursor_count"] == 2
    assert payload["collection_mode"] == "book_only"
    assert payload["data_mode_blocked_count"] == 3
    assert payload["data_mode_blocked_family_counts"] == {
        "momentum_exhaustion_reversal": 2,
        "orderbook_imbalance_reversion": 1,
    }
    assert payload["data_mode_blocked_reason_counts"] == {
        "requires_market_info_in_book_only": 1,
        "requires_trades_in_book_only": 2,
    }
    assert payload["endpoint_call_counts"] == {"get_book": 50}


def test_run_single_cycle_keeps_legacy_scanner_signature_when_wide_controls_disabled(tmp_path, monkeypatch) -> None:
    received: dict[str, int] = {}

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        received["limit"] = limit
        self.last_scan_report = ScanReport(discovery_usable_bundle_total=0)
        return []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=45,
        enable_live=False,
        kill_switch=True,
    )

    run_single_cycle(config)

    assert received == {"limit": 5}


def test_run_single_cycle_emits_offline_forecast_eval_summary(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=index,
                hypothesis_id=f"h-pos-{index}",
                market_id="m-pos",
                decision="promote",
                decision_reason="ok",
                validation_score=0.84,
                adjusted_score=0.82,
                regime_state="ok",
                live_allowed=True,
                family="positive_family",
                token_id="tok-pos",
                trade_side="buy",
                reference_price=0.58 + index * 0.07,
                liquidity_score=0.72,
                volume=12000.0,
                decision_ts=float(index),
                semantic_claim_confidence=0.82,
                semantic_risk_score=0.08,
                structural_opportunity_score=0.74,
                structural_pair_executable_edge_bps=120.0,
                structural_pair_fill_ratio=0.88,
            )
            for index in range(1, 6)
        ]
        + [
            DecisionJournalEntry(
                cycle_id=10 + index,
                hypothesis_id=f"h-neg-{index}",
                market_id="m-neg",
                decision="promote",
                decision_reason="ok",
                validation_score=0.18,
                adjusted_score=0.16,
                regime_state="ok",
                live_allowed=True,
                family="negative_family",
                token_id="tok-neg",
                trade_side="sell",
                reference_price=0.42 - index * 0.06,
                liquidity_score=0.68,
                volume=9000.0,
                decision_ts=float(10 + index),
                semantic_claim_confidence=0.12,
                semantic_risk_score=0.72,
                structural_opportunity_score=0.18,
                structural_pair_executable_edge_bps=-110.0,
                structural_pair_fill_ratio=0.44,
            )
            for index in range(1, 6)
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "current-pos",
                "family": "positive_family",
                "market_id": "m-pos",
                "token_id": "tok-pos",
                "trade_side": "buy",
                "reference_price": 0.99,
                "signal_strength": 0.86,
                "liquidity_score": 0.72,
                "volume": 12000.0,
                "semantic_claim_confidence": 0.82,
                "semantic_risk_score": 0.08,
                "structural_opportunity_score": 0.74,
                "structural_pair_executable_edge_bps": 120.0,
                "structural_pair_fill_ratio": 0.88,
                "rule": [],
            },
            {
                "id": "current-neg",
                "family": "negative_family",
                "market_id": "m-neg",
                "token_id": "tok-neg",
                "trade_side": "sell",
                "reference_price": 0.01,
                "signal_strength": 0.14,
                "liquidity_score": 0.68,
                "volume": 9000.0,
                "semantic_claim_confidence": 0.12,
                "semantic_risk_score": 0.72,
                "structural_opportunity_score": 0.18,
                "structural_pair_executable_edge_bps": -110.0,
                "structural_pair_fill_ratio": 0.44,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=99,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-pos", "m-neg"),
        feedback_min_samples=1,
    )

    summary = run_single_cycle(config)

    assert summary["forecast_dataset_rows"] == 18
    assert summary["forecast_dataset_family_counts"] == {"negative_family": 9, "positive_family": 9}
    assert summary["forecast_dataset_horizon_counts"] == {"1": 8, "2": 6, "3": 4}
    assert summary["forecast_dataset_label_source_counts"] == {"future_journal": 18}
    assert summary["forecast_dataset_input_summary"]["journal_entry_count"] == 10
    assert summary["forecast_dataset_input_summary"]["price_eligible_entry_count"] == 10
    assert summary["forecast_dataset_input_summary"]["potential_future_label_count"] == 18
    assert summary["forecast_dataset_input_summary"]["warning_codes"] == ()
    assert summary["forecast_coverage_family_horizon_counts"] == {
        "negative_family": {"1": 4, "2": 3, "3": 2},
        "positive_family": {"1": 4, "2": 3, "3": 2},
    }
    assert summary["forecast_coverage_sparse_slices"] == [
        {"family": "negative_family", "horizon": "3", "rows": 2},
        {"family": "positive_family", "horizon": "3", "rows": 2},
    ]
    assert summary["forecast_coverage_warning_codes"] == ["sparse_family_horizon_slice"]
    assert {(card["family"], card["horizon"], card["rows"]) for card in summary["forecast_scorecards"]} == {
        ("negative_family", "1", 4),
        ("negative_family", "2", 3),
        ("positive_family", "1", 4),
        ("positive_family", "2", 3),
    }
    assert all(card["dominance_warning"] == "dominant_market_within_segment" for card in summary["forecast_scorecards"])
    assert all(card["forecast_calibration"]["advisory_only"] is True for card in summary["forecast_scorecards"])
    assert all(card["forecast_calibration"]["not_for_runtime_policy"] is True for card in summary["forecast_scorecards"])
    assert {card["forecast_calibration"]["family_horizon_calibration_label"] for card in summary["forecast_scorecards"]}
    assert all(card["forecast_oos_calibration_evidence"]["advisory_only"] is True for card in summary["forecast_scorecards"])
    assert all(card["forecast_oos_calibration_evidence"]["not_for_runtime_policy"] is True for card in summary["forecast_scorecards"])
    assert all(card["forecast_oos_calibration_evidence"]["live_authorized"] is False for card in summary["forecast_scorecards"])
    assert all(card["forecast_oos_calibration_evidence"]["canary_authorized"] is False for card in summary["forecast_scorecards"])
    assert {card["forecast_oos_calibration_evidence"]["readiness_label"] for card in summary["forecast_scorecards"]}
    assert summary["forecast_scorecard_calibration_report"]["advisory_only"] is True
    assert summary["forecast_scorecard_calibration_report"]["not_for_runtime_policy"] is True
    assert isinstance(summary["forecast_scorecard_calibration_report"]["label_counts"], dict)
    assert summary["forecast_oos_calibration_report"]["advisory_only"] is True
    assert summary["forecast_oos_calibration_report"]["not_for_runtime_policy"] is True
    assert summary["forecast_oos_calibration_report"]["live_authorized"] is False
    assert summary["forecast_oos_calibration_report"]["canary_authorized"] is False
    assert isinstance(summary["forecast_oos_calibration_report"]["label_counts"], dict)
    assert isinstance(summary["forecast_oos_calibration_report"]["blocker_counts"], dict)
    assert set(summary["forecast_scorecard_alpha_positive_segments"]).issubset(
        {f"{card['family']}@{card['horizon']}" for card in summary["forecast_scorecards"]}
    )
    assert set(summary["forecast_scorecard_harmful_segments"]).issubset(
        {f"{card['family']}@{card['horizon']}" for card in summary["forecast_scorecards"]}
    )
    assert set(summary["forecast_scorecard_insufficient_recent_segments"]).issubset(
        {f"{card['family']}@{card['horizon']}" for card in summary["forecast_scorecards"]}
    )
    assert summary["forecast_scorecard_market_rollup_segments"] == [
        f"{card['family']}@{card['horizon']}"
        for card in summary["forecast_scorecards"]
        if card["accepted"]
    ]
    assert summary["forecast_scorecard_recent_support_segments"] == [
        f"{card['family']}@{card['horizon']}"
        for card in summary["forecast_scorecards"]
        if card["accepted"]
    ]
    assert summary["forecast_scorecard_stale_segments"] == []
    assert summary["forecast_scorecard_future_journal_support_segments"] == [
        f"{card['family']}@{card['horizon']}"
        for card in summary["forecast_scorecards"]
        if card["accepted"]
    ]
    assert summary["forecast_scorecard_evidence_warning_segments"] == []
    family_cards: dict[str, list[dict[str, object]]] = {}
    for card in summary["forecast_scorecards"]:
        family_cards.setdefault(str(card["family"]), []).append(card)
    consistency_by_family = {
        row["family"]: row
        for row in summary["forecast_scorecard_family_consistency"]
    }
    expected_robust_families: list[str] = []
    expected_warning_families: list[str] = []
    for family, cards in sorted(family_cards.items()):
        ordered_cards = sorted(cards, key=lambda item: int(item["horizon"]))
        accepted_horizons = [str(card["horizon"]) for card in ordered_cards if bool(card["accepted"])]
        rejected_horizons = [str(card["horizon"]) for card in ordered_cards if not bool(card["accepted"])]
        inconsistent_pairs = [
            f"{ordered_cards[index]['horizon']}->{ordered_cards[index + 1]['horizon']}"
            for index in range(len(ordered_cards) - 1)
            if bool(ordered_cards[index]["accepted"]) and not bool(ordered_cards[index + 1]["accepted"])
        ]
        expected_warning = None
        if accepted_horizons:
            if inconsistent_pairs:
                expected_warning = "adjacent_horizon_dropoff"
            elif len(accepted_horizons) == 1:
                expected_warning = "single_horizon_fragility"
            elif rejected_horizons:
                expected_warning = "mixed_horizon_outcomes"
        expected_robust = bool(accepted_horizons) and expected_warning is None and len(accepted_horizons) >= 2 and not rejected_horizons
        if expected_robust:
            expected_robust_families.append(family)
        elif expected_warning is not None:
            expected_warning_families.append(family)
        assert consistency_by_family[family] == {
            "family": family,
            "horizons_present": [str(card["horizon"]) for card in ordered_cards],
            "accepted_horizons": accepted_horizons,
            "rejected_horizons": rejected_horizons,
            "accepted_horizon_share": len(accepted_horizons) / len(ordered_cards),
            "robust_across_horizons": expected_robust,
            "consistency_warning": expected_warning,
            "inconsistent_adjacent_pairs": inconsistent_pairs,
        }
    assert summary["forecast_scorecard_robust_families"] == expected_robust_families
    assert summary["forecast_scorecard_consistency_warning_families"] == expected_warning_families
    expected_leaderboard_rows: list[dict[str, object]] = []
    for family, cards in sorted(family_cards.items()):
        ordered_cards = sorted(cards, key=lambda item: int(item["horizon"]))
        consistency_row = consistency_by_family[family]
        recent_support_share = sum(1 for card in ordered_cards if bool(card["recency"]["sufficient_recent_rows"])) / len(ordered_cards)
        future_journal_support_share = sum(1 for card in ordered_cards if bool(card["evidence"]["sufficient_future_journal_support"])) / len(ordered_cards)
        warning_reasons = tuple(
            sorted(
                {
                    str(reason)
                    for reason in [
                        consistency_row["consistency_warning"],
                        *[card["recency"]["staleness_warning"] for card in ordered_cards],
                        *[card["evidence"]["evidence_warning"] for card in ordered_cards],
                    ]
                    if reason
                }
            )
        )
        tier = "robust" if bool(consistency_row["robust_across_horizons"]) else ("warning" if warning_reasons else "mixed")
        expected_leaderboard_rows.append(
            {
                "family": family,
                "leaderboard_tier": tier,
                "robust_across_horizons": bool(consistency_row["robust_across_horizons"]),
                "accepted_horizon_share": consistency_row["accepted_horizon_share"],
                "recent_support_horizon_share": recent_support_share,
                "future_journal_support_horizon_share": future_journal_support_share,
                "warning_signal_count": len(warning_reasons),
                "warning_reasons": list(warning_reasons),
                "mean_brier_improvement": round(
                    sum(
                        float(card["mean_baseline_brier"]) - float(card["mean_hybrid_brier"])
                        for card in ordered_cards
                    ) / len(ordered_cards),
                    6,
                ),
                "mean_hybrid_net_pnl_bps": round(
                    sum(float(card["mean_hybrid_net_pnl_bps"]) for card in ordered_cards) / len(ordered_cards),
                    6,
                ),
            }
        )
    tier_order = {"robust": 0, "mixed": 1, "warning": 2}
    expected_leaderboard_rows.sort(
        key=lambda row: (
            tier_order[str(row["leaderboard_tier"])],
            -float(row["accepted_horizon_share"]),
            -float(row["recent_support_horizon_share"]),
            -float(row["future_journal_support_horizon_share"]),
            -float(row["mean_brier_improvement"]),
            -float(row["mean_hybrid_net_pnl_bps"]),
            str(row["family"]),
        )
    )
    assert summary["forecast_scorecard_family_leaderboard"] == expected_leaderboard_rows
    assert summary["forecast_scorecard_top_robust_families"] == [
        str(row["family"]) for row in expected_leaderboard_rows if str(row["leaderboard_tier"]) == "robust"
    ]
    expected_warning_rows = [row for row in expected_leaderboard_rows if str(row["leaderboard_tier"]) == "warning"]
    expected_warning_rows.sort(
        key=lambda row: (
            -int(row["warning_signal_count"]),
            float(row["accepted_horizon_share"]),
            float(row["recent_support_horizon_share"]),
            float(row["future_journal_support_horizon_share"]),
            float(row["mean_brier_improvement"]),
            float(row["mean_hybrid_net_pnl_bps"]),
            str(row["family"]),
        )
    )
    assert summary["forecast_scorecard_top_warning_prone_families"] == [str(row["family"]) for row in expected_warning_rows]
    trend_rows = {row["family"]: row for row in summary["forecast_scorecard_family_trends"]}
    assert set(trend_rows) == set(family_cards)
    for family, leaderboard_row in {
        row["family"]: row for row in summary["forecast_scorecard_family_leaderboard"]
    }.items():
        trend_row = trend_rows[family]
        assert trend_row["full_history_horizon_count"] == len(family_cards[family])
        assert trend_row["recent_history_horizon_count"] == len(family_cards[family])
        assert trend_row["full_history_tier"] == leaderboard_row["leaderboard_tier"]
        assert trend_row["recent_history_tier"] == leaderboard_row["leaderboard_tier"]
        assert trend_row["full_history_robust_across_horizons"] == leaderboard_row["robust_across_horizons"]
        assert trend_row["recent_history_robust_across_horizons"] == leaderboard_row["robust_across_horizons"]
        assert trend_row["accepted_horizon_share_delta"] == 0.0
        assert trend_row["warning_signal_count_delta"] == 0
        assert trend_row["mean_brier_improvement_delta"] == 0.0
        assert trend_row["mean_hybrid_net_pnl_bps_delta"] == 0.0
        assert trend_row["trend_label"] == "stable"
    assert summary["forecast_scorecard_top_improving_families"] == []
    assert summary["forecast_scorecard_top_decaying_families"] == []
    expected_market_by_family = {"negative_family": "m-neg", "positive_family": "m-pos"}
    concentration_rows = {
        row["family"]: row for row in summary["forecast_scorecard_family_concentration_drift"]
    }
    assert set(concentration_rows) == set(family_cards)
    for family in family_cards:
        concentration_row = concentration_rows[family]
        assert concentration_row == {
            "family": family,
            "full_history_horizon_count": len(family_cards[family]),
            "recent_history_horizon_count": len(family_cards[family]),
            "full_history_market_ids": [expected_market_by_family[family]],
            "recent_history_market_ids": [expected_market_by_family[family]],
            "full_history_supported_market_count": 1,
            "recent_history_supported_market_count": 1,
            "supported_market_count_delta": 0,
            "full_history_mean_dominant_market_share": 1.0,
            "recent_history_mean_dominant_market_share": 1.0,
            "dominant_market_share_delta": 0.0,
            "full_history_dominance_warning_share": 1.0,
            "recent_history_dominance_warning_share": 1.0,
            "dominance_warning_share_delta": 0.0,
            "concentration_trend_label": "stable",
        }
    assert summary["forecast_scorecard_top_broadening_families"] == []
    assert summary["forecast_scorecard_top_narrowing_families"] == []
    churn_rows = {
        row["family"]: row for row in summary["forecast_scorecard_family_dominant_market_churn"]
    }
    assert set(churn_rows) == set(family_cards)
    for family in family_cards:
        churn_row = churn_rows[family]
        assert churn_row == {
            "family": family,
            "full_history_horizon_count": len(family_cards[family]),
            "recent_history_horizon_count": len(family_cards[family]),
            "full_history_dominant_market_ids": [expected_market_by_family[family]],
            "recent_history_dominant_market_ids": [expected_market_by_family[family]],
            "full_history_primary_dominant_market": expected_market_by_family[family],
            "recent_history_primary_dominant_market": expected_market_by_family[family],
            "stable_core_market_ids": [expected_market_by_family[family]],
            "dominant_market_overlap_count": 1,
            "dominant_market_turnover_count": 0,
            "dominant_market_overlap_share": 1.0,
            "primary_dominant_market_changed": False,
            "dominant_market_churn_label": "stable_core",
        }
    assert summary["forecast_scorecard_top_rotating_families"] == []
    assert summary["forecast_scorecard_top_stable_core_families"] == [
        str(row["family"]) for row in summary["forecast_scorecard_family_dominant_market_churn"]
    ]
    support_core_rows = {
        row["family"]: row for row in summary["forecast_scorecard_family_support_core_overlap"]
    }
    assert set(support_core_rows) == set(family_cards)
    for family in family_cards:
        support_row = support_core_rows[family]
        assert support_row == {
            "family": family,
            "full_history_horizon_count": len(family_cards[family]),
            "recent_history_horizon_count": len(family_cards[family]),
            "full_history_support_market_ids": [expected_market_by_family[family]],
            "recent_history_support_market_ids": [expected_market_by_family[family]],
            "stable_support_core_market_ids": [expected_market_by_family[family]],
            "support_market_overlap_count": 1,
            "support_market_turnover_count": 0,
            "support_market_overlap_share": 1.0,
            "dominant_market_changed_with_stable_support_core": False,
            "support_core_overlap_label": "stable_support_core",
        }
    assert summary["forecast_scorecard_top_support_rotation_families"] == []
    assert summary["forecast_scorecard_top_stable_support_core_families"] == [
        str(row["family"]) for row in summary["forecast_scorecard_family_support_core_overlap"]
    ]
    support_basket_rows = {
        row["family"]: row for row in summary["forecast_scorecard_family_support_basket_stability"]
    }
    assert set(support_basket_rows) == set(family_cards)
    for family in family_cards:
        support_basket_row = support_basket_rows[family]
        assert support_basket_row == {
            "family": family,
            "full_history_horizon_count": len(family_cards[family]),
            "recent_history_horizon_count": len(family_cards[family]),
            "full_history_support_market_ids": [expected_market_by_family[family]],
            "recent_history_support_market_ids": [expected_market_by_family[family]],
            "stable_support_core_market_ids": [expected_market_by_family[family]],
            "full_history_mean_dominant_market_share": 1.0,
            "recent_history_mean_dominant_market_share": 1.0,
            "dominant_market_share_delta": 0.0,
            "full_history_dominance_warning_share": 1.0,
            "recent_history_dominance_warning_share": 1.0,
            "dominance_warning_share_delta": 0.0,
            "dominant_market_changed_with_stable_support_core": False,
            "support_basket_stability_label": "stable_support_balance",
        }
    assert summary["forecast_scorecard_top_weight_rotation_families"] == []
    assert summary["forecast_scorecard_top_stable_balance_families"] == [
        str(row["family"]) for row in summary["forecast_scorecard_family_support_basket_stability"]
    ]
    assert summary["forecast_scorecard_family_support_basket_balance_leaderboard"] == [
        {
            "family": str(row["family"]),
            "support_basket_stability_label": "stable_support_balance",
            "stable_support_core_size": 1,
            "dominant_market_changed_with_stable_support_core": False,
            "dominant_market_share_delta": 0.0,
            "dominance_warning_share_delta": 0.0,
            "balance_instability_score": 0.0,
            "balance_leaderboard_tier": "stable_balance_leader",
            "balance_leaderboard_rank": index + 1,
        }
        for index, row in enumerate(summary["forecast_scorecard_family_support_basket_stability"])
    ]
    assert summary["forecast_scorecard_family_support_basket_balance_contributors"] == [
        {
            "family": str(row["family"]),
            "support_basket_stability_label": "stable_support_balance",
            "balance_leaderboard_tier": "stable_balance_leader",
            "balance_leaderboard_rank": index + 1,
            "balance_instability_score": 0.0,
            "support_rotation_instability_component": 0.0,
            "dominant_share_instability_component": 0.0,
            "dominance_warning_instability_component": 0.0,
            "dominant_market_switch_instability_component": 0.0,
            "balance_contributor_label": "stable_balance",
        }
        for index, row in enumerate(summary["forecast_scorecard_family_support_basket_stability"])
    ]
    assert summary["forecast_scorecard_family_support_basket_driver_concentration"] == [
        {
            "family": str(row["family"]),
            "balance_contributor_label": "stable_balance",
            "balance_leaderboard_tier": "stable_balance_leader",
            "balance_leaderboard_rank": index + 1,
            "balance_instability_score": 0.0,
            "active_instability_driver_count": 0,
            "primary_instability_driver": None,
            "primary_instability_driver_score": None,
            "primary_instability_driver_share": None,
            "secondary_instability_driver": None,
            "secondary_instability_driver_score": None,
            "driver_concentration_gap": None,
            "driver_concentration_label": "stable_balance",
        }
        for index, row in enumerate(summary["forecast_scorecard_family_support_basket_stability"])
    ]
    assert summary["forecast_scorecard_family_support_basket_driver_persistence"] == [
        {
            "family": str(row["family"]),
            "balance_contributor_label": "stable_balance",
            "driver_concentration_label": "stable_balance",
            "balance_leaderboard_tier": "stable_balance_leader",
            "balance_leaderboard_rank": index + 1,
            "balance_instability_score": 0.0,
            "active_instability_driver_count": 0,
            "primary_instability_driver": None,
            "primary_instability_driver_score": None,
            "primary_instability_driver_share": None,
            "secondary_instability_driver": None,
            "secondary_instability_driver_score": None,
            "driver_concentration_gap": None,
            "driver_persistence_label": "persistent_stable_balance",
        }
        for index, row in enumerate(summary["forecast_scorecard_family_support_basket_stability"])
    ]
    assert summary["forecast_scorecard_family_support_basket_driver_switch_severity"] == [
        {
            "family": str(row["family"]),
            "driver_persistence_label": "persistent_stable_balance",
            "balance_contributor_label": "stable_balance",
            "driver_concentration_label": "stable_balance",
            "balance_leaderboard_tier": "stable_balance_leader",
            "balance_leaderboard_rank": index + 1,
            "balance_instability_score": 0.0,
            "active_instability_driver_count": 0,
            "primary_instability_driver": None,
            "primary_instability_driver_share": None,
            "secondary_instability_driver": None,
            "driver_concentration_gap": None,
            "driver_switching_pressure": None,
            "switch_severity_score": None,
            "switch_severity_label": "no_driver_switching",
        }
        for index, row in enumerate(summary["forecast_scorecard_family_support_basket_stability"])
    ]
    assert summary["forecast_scorecard_family_support_basket_driver_handoff"] == [
        {
            "family": str(row["family"]),
            "switch_severity_label": "no_driver_switching",
            "driver_persistence_label": "persistent_stable_balance",
            "balance_contributor_label": "stable_balance",
            "driver_concentration_label": "stable_balance",
            "balance_leaderboard_tier": "stable_balance_leader",
            "balance_leaderboard_rank": index + 1,
            "active_instability_driver_count": 0,
            "primary_instability_driver": None,
            "primary_instability_driver_share": None,
            "secondary_instability_driver": None,
            "secondary_instability_driver_share": None,
            "switch_severity_score": None,
            "top_two_instability_driver_share": None,
            "driver_handoff": None,
            "driver_handoff_label": "no_driver_switching",
        }
        for index, row in enumerate(summary["forecast_scorecard_family_support_basket_stability"])
    ]
    assert summary["forecast_scorecard_family_support_basket_driver_handoff_pair_leaderboard"] == []
    assert summary["forecast_scorecard_top_dominant_share_drift_families"] == []
    assert summary["forecast_scorecard_top_dominance_warning_drift_families"] == []
    assert summary["forecast_scorecard_top_mixed_driver_families"] == []
    assert summary["forecast_scorecard_top_concentrated_driver_families"] == []
    assert summary["forecast_scorecard_top_persistent_driver_families"] == []
    assert summary["forecast_scorecard_top_driver_switching_families"] == []
    assert summary["forecast_scorecard_top_severe_switch_families"] == []
    assert summary["forecast_scorecard_top_mild_switch_families"] == []
    assert summary["forecast_scorecard_top_clear_handoff_families"] == []
    assert summary["forecast_scorecard_top_ambiguous_switch_families"] == []
    assert summary["forecast_scorecard_top_recurring_clear_handoff_pairs"] == []
    assert summary["forecast_scorecard_top_recurring_ambiguous_switch_pairs"] == []
    assert summary["forecast_scorecard_top_severe_recurring_handoff_pairs"] == []
    assert summary["forecast_scorecard_top_mild_recurring_handoff_pairs"] == []
    assert summary["forecast_scorecard_skipped_market_slices"] == []
    for card in summary["forecast_scorecards"]:
        assert card["skipped_market_slices"] == []
        assert card["recency"] == {
            "recent_rows": card["rows"],
            "legacy_rows": 0,
            "recent_row_share": 1.0,
            "sufficient_recent_rows": card["rows"] >= 3,
            "staleness_warning": None,
        }
        assert card["evidence"] == {
            "label_source_counts": {"future_journal": card["rows"]},
            "primary_label_source": "future_journal",
            "primary_label_source_share": 1.0,
            "future_journal_rows": card["rows"],
            "future_journal_share": 1.0,
            "sufficient_future_journal_support": True,
            "evidence_warning": None,
        }
        expected_rollups = []
        if card["accepted"]:
            expected_rollups = [
                {
                    "market_id": expected_market_by_family[card["family"]],
                    "rows": card["rows"],
                    "row_share": 1.0,
                }
            ]
        assert card["market_rollups"] == expected_rollups
    assert summary["forecast_scorecard_dominance_warning_segments"] == [
        "negative_family@1",
        "negative_family@2",
        "positive_family@1",
        "positive_family@2",
    ]
    assert summary["forecast_scorecard_skipped_slices"] == [
        {"family": "negative_family", "horizon": "3", "rows": 2, "reason": "insufficient_rows"},
        {"family": "positive_family", "horizon": "3", "rows": 2, "reason": "insufficient_rows"},
    ]
    assert len(summary["forecast_scorecard_accepted_segments"] + summary["forecast_scorecard_rejected_segments"]) == 4
    if summary["forecast_scorecard_rejected_segments"]:
        assert summary["forecast_scorecard_rejection_reason_counts"]
        assert summary["forecast_scorecard_rejection_reasons_by_segment"]
    for segment in summary["forecast_scorecard_rejected_segments"]:
        assert summary["forecast_scorecard_rejection_reasons_by_segment"][segment]
    assert summary["forecast_eval_primary_horizon"] == "2"
    assert summary["forecast_eval"] is not None
    assert summary["forecast_eval"]["accepted"] is True
    assert summary["forecast_eval_by_horizon"] is not None
    assert set(summary["forecast_eval_by_horizon"]) == {"1", "2"}
    assert summary["forecast_eval_by_horizon"]["1"]["accepted"] is False
    assert summary["forecast_eval_by_horizon"]["2"]["accepted"] is True
    assert summary["forecast_eval"]["mean_hybrid_brier"] < summary["forecast_eval"]["mean_baseline_brier"]

    artifact_path = config.artifacts_dir / "cycle-99.json"
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["forecast_dataset_rows"] == 18
    assert payload["forecast_dataset_horizon_counts"] == {"1": 8, "2": 6, "3": 4}
    assert payload["forecast_coverage_sparse_slices"] == [
        {"family": "negative_family", "horizon": "3", "rows": 2},
        {"family": "positive_family", "horizon": "3", "rows": 2},
    ]
    assert payload["forecast_scorecard_dominance_warning_segments"] == [
        "negative_family@1",
        "negative_family@2",
        "positive_family@1",
        "positive_family@2",
    ]
    assert payload["forecast_scorecard_market_rollup_segments"] == summary["forecast_scorecard_market_rollup_segments"]
    assert payload["forecast_scorecard_rejection_reason_counts"] == summary[
        "forecast_scorecard_rejection_reason_counts"
    ]
    assert payload["forecast_scorecard_rejection_reasons_by_segment"] == summary[
        "forecast_scorecard_rejection_reasons_by_segment"
    ]
    assert payload["forecast_scorecard_recent_support_segments"] == summary["forecast_scorecard_recent_support_segments"]
    assert payload["forecast_scorecard_stale_segments"] == []
    assert payload["forecast_scorecard_future_journal_support_segments"] == summary["forecast_scorecard_future_journal_support_segments"]
    assert payload["forecast_scorecard_evidence_warning_segments"] == []
    assert payload["forecast_scorecard_robust_families"] == summary["forecast_scorecard_robust_families"]
    assert payload["forecast_scorecard_consistency_warning_families"] == summary["forecast_scorecard_consistency_warning_families"]
    assert payload["forecast_scorecard_family_consistency"] == summary["forecast_scorecard_family_consistency"]
    assert payload["forecast_scorecard_family_leaderboard"] == summary["forecast_scorecard_family_leaderboard"]
    assert payload["forecast_scorecard_family_trends"] == summary["forecast_scorecard_family_trends"]
    assert payload["forecast_scorecard_family_concentration_drift"] == summary["forecast_scorecard_family_concentration_drift"]
    assert payload["forecast_scorecard_family_dominant_market_churn"] == summary["forecast_scorecard_family_dominant_market_churn"]
    assert payload["forecast_scorecard_family_support_core_overlap"] == summary["forecast_scorecard_family_support_core_overlap"]
    assert payload["forecast_scorecard_family_support_basket_stability"] == summary["forecast_scorecard_family_support_basket_stability"]
    assert payload["forecast_scorecard_family_support_basket_balance_leaderboard"] == summary["forecast_scorecard_family_support_basket_balance_leaderboard"]
    assert payload["forecast_scorecard_family_support_basket_balance_contributors"] == summary["forecast_scorecard_family_support_basket_balance_contributors"]
    assert payload["forecast_scorecard_family_support_basket_driver_concentration"] == summary["forecast_scorecard_family_support_basket_driver_concentration"]
    assert payload["forecast_scorecard_family_support_basket_driver_persistence"] == summary["forecast_scorecard_family_support_basket_driver_persistence"]
    assert payload["forecast_scorecard_family_support_basket_driver_switch_severity"] == summary["forecast_scorecard_family_support_basket_driver_switch_severity"]
    assert payload["forecast_scorecard_family_support_basket_driver_handoff"] == summary["forecast_scorecard_family_support_basket_driver_handoff"]
    assert payload["forecast_scorecard_family_support_basket_driver_handoff_pair_leaderboard"] == summary["forecast_scorecard_family_support_basket_driver_handoff_pair_leaderboard"]
    assert payload["forecast_scorecard_top_robust_families"] == summary["forecast_scorecard_top_robust_families"]
    assert payload["forecast_scorecard_top_warning_prone_families"] == summary["forecast_scorecard_top_warning_prone_families"]
    assert payload["forecast_scorecard_top_improving_families"] == summary["forecast_scorecard_top_improving_families"]
    assert payload["forecast_scorecard_top_decaying_families"] == summary["forecast_scorecard_top_decaying_families"]
    assert payload["forecast_scorecard_top_broadening_families"] == summary["forecast_scorecard_top_broadening_families"]
    assert payload["forecast_scorecard_top_narrowing_families"] == summary["forecast_scorecard_top_narrowing_families"]
    assert payload["forecast_scorecard_top_rotating_families"] == summary["forecast_scorecard_top_rotating_families"]
    assert payload["forecast_scorecard_top_stable_core_families"] == summary["forecast_scorecard_top_stable_core_families"]
    assert payload["forecast_scorecard_top_support_rotation_families"] == summary["forecast_scorecard_top_support_rotation_families"]
    assert payload["forecast_scorecard_top_stable_support_core_families"] == summary["forecast_scorecard_top_stable_support_core_families"]
    assert payload["forecast_scorecard_top_weight_rotation_families"] == summary["forecast_scorecard_top_weight_rotation_families"]
    assert payload["forecast_scorecard_top_stable_balance_families"] == summary["forecast_scorecard_top_stable_balance_families"]
    assert payload["forecast_scorecard_top_dominant_share_drift_families"] == summary["forecast_scorecard_top_dominant_share_drift_families"]
    assert payload["forecast_scorecard_top_dominance_warning_drift_families"] == summary["forecast_scorecard_top_dominance_warning_drift_families"]
    assert payload["forecast_scorecard_top_mixed_driver_families"] == summary["forecast_scorecard_top_mixed_driver_families"]
    assert payload["forecast_scorecard_top_concentrated_driver_families"] == summary["forecast_scorecard_top_concentrated_driver_families"]
    assert payload["forecast_scorecard_top_persistent_driver_families"] == summary["forecast_scorecard_top_persistent_driver_families"]
    assert payload["forecast_scorecard_top_driver_switching_families"] == summary["forecast_scorecard_top_driver_switching_families"]
    assert payload["forecast_scorecard_top_severe_switch_families"] == summary["forecast_scorecard_top_severe_switch_families"]
    assert payload["forecast_scorecard_top_mild_switch_families"] == summary["forecast_scorecard_top_mild_switch_families"]
    assert payload["forecast_scorecard_top_clear_handoff_families"] == summary["forecast_scorecard_top_clear_handoff_families"]
    assert payload["forecast_scorecard_top_ambiguous_switch_families"] == summary["forecast_scorecard_top_ambiguous_switch_families"]
    assert payload["forecast_scorecard_top_recurring_clear_handoff_pairs"] == summary["forecast_scorecard_top_recurring_clear_handoff_pairs"]
    assert payload["forecast_scorecard_top_recurring_ambiguous_switch_pairs"] == summary["forecast_scorecard_top_recurring_ambiguous_switch_pairs"]
    assert payload["forecast_scorecard_top_severe_recurring_handoff_pairs"] == summary["forecast_scorecard_top_severe_recurring_handoff_pairs"]
    assert payload["forecast_scorecard_top_mild_recurring_handoff_pairs"] == summary["forecast_scorecard_top_mild_recurring_handoff_pairs"]
    assert payload["forecast_scorecard_skipped_market_slices"] == []
    assert [
        (
            card["family"],
            card["horizon"],
            card["market_rollups"],
            card["skipped_market_slices"],
            card["recency"],
            card["evidence"],
            card["rejection_reasons"],
        )
        for card in payload["forecast_scorecards"]
    ] == [
        (
            card["family"],
            card["horizon"],
            card["market_rollups"],
            card["skipped_market_slices"],
            card["recency"],
            card["evidence"],
            card["rejection_reasons"],
        )
        for card in summary["forecast_scorecards"]
    ]
    assert payload["forecast_eval_primary_horizon"] == "2"
    assert payload["forecast_eval_by_horizon"]["1"]["accepted"] is False


def _shadow_leaderboard_row(
    family: str,
    *,
    tier: str = "robust",
    robust: bool = True,
    mean_brier_improvement: float = 0.04,
    mean_hybrid_net_pnl_bps: float = 12.0,
) -> ForecastFamilyLeaderboardRow:
    return ForecastFamilyLeaderboardRow(
        family=family,
        leaderboard_tier=tier,
        robust_across_horizons=robust,
        accepted_horizon_share=1.0 if robust else 0.0,
        recent_support_horizon_share=1.0,
        future_journal_support_horizon_share=1.0,
        warning_signal_count=0,
        warning_reasons=(),
        mean_brier_improvement=mean_brier_improvement,
        mean_hybrid_net_pnl_bps=mean_hybrid_net_pnl_bps,
    )


def _shadow_scorecard_summary(*rows: ForecastFamilyLeaderboardRow) -> ForecastScorecardSummary:
    robust_families = tuple(sorted(row.family for row in rows if row.leaderboard_tier == "robust"))
    return ForecastScorecardSummary(
        scorecards=(),
        skipped_slices=(),
        family_consistency=(),
        family_leaderboard=tuple(rows),
        accepted_segment_keys=(),
        rejected_segment_keys=(),
        robust_families=robust_families,
        top_robust_families=robust_families,
    )


def test_run_single_cycle_exports_shadow_counterfactual_recovered_global_gate_promotions(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "global-blocked", "family": "robust_family", "market_id": "m-robust", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="global-blocked",
                title="robust family behind global shadow gate",
                rationale="actual policy should monitor, counterfactual should recover",
                confidence=0.91,
                metadata={
                    "market_id": "m-robust",
                    "token_id": "tok-robust",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "robust_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_risk_score": "0.08",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle.build_forecast_scorecards",
        lambda *args, **kwargs: _shadow_scorecard_summary(_shadow_leaderboard_row("robust_family")),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=103,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-robust",),
        feedback_min_samples=1,
        promote_threshold=0.8,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["promoted"] == 0
    assert summary["monitored"] == 1
    assert summary["runtime_shadow_promotion_block_reason_counts"] == {"forecast_global_shadow_not_accepted": 1}
    assert summary["shadow_counterfactual_current_promotes"] == 0
    assert summary["shadow_counterfactual_no_global_gate_promotes"] == 1
    assert summary["shadow_counterfactual_recovered_promotions"] == 1
    assert summary["shadow_counterfactual_recovered_family_counts"] == {"robust_family": 1}
    assert summary["shadow_counterfactual_still_blocked_reason_counts"] == {}

    artifact_path = config.artifacts_dir / "cycle-103.json"
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["promoted"] == 0
    assert payload["shadow_counterfactual_current_promotes"] == summary["shadow_counterfactual_current_promotes"]
    assert payload["shadow_counterfactual_no_global_gate_promotes"] == summary["shadow_counterfactual_no_global_gate_promotes"]
    assert payload["shadow_counterfactual_recovered_promotions"] == summary["shadow_counterfactual_recovered_promotions"]
    assert payload["shadow_counterfactual_recovered_family_counts"] == summary["shadow_counterfactual_recovered_family_counts"]
    assert (
        payload["shadow_counterfactual_still_blocked_reason_counts"]
        == summary["shadow_counterfactual_still_blocked_reason_counts"]
    )


def test_run_single_cycle_uses_calibrated_threshold_for_shadow_counterfactuals(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(2, "h2", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(3, "h3", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(4, "h4", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(5, "h5", "m3", "monitor", "ok", 0.7, 0.7, "ok", False),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "calibrated-global-blocked", "family": "robust_family", "market_id": "m-cal", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="calibrated-global-blocked",
                title="calibrated threshold keeps sub-threshold shadow candidate monitored",
                rationale="counterfactual recovery must use the same calibrated threshold as validation",
                confidence=0.82,
                metadata={
                    "market_id": "m-cal",
                    "token_id": "tok-cal",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "robust_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.82",
                    "semantic_risk_score": "0.08",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle.build_forecast_scorecards",
        lambda *args, **kwargs: _shadow_scorecard_summary(_shadow_leaderboard_row("robust_family")),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=108,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-cal",),
        feedback_min_samples=1,
        promote_threshold=0.8,
        monitor_threshold=0.5,
        auto_calibration_every_n_cycles=1,
        auto_calibration_window_cycles=200,
        calibration_target_promote_rate=0.4,
        calibration_tolerance=0.05,
        calibration_threshold_step=0.05,
        calibration_min_samples=5,
    )

    summary = run_single_cycle(config)

    assert summary["calibration_report"] is not None
    assert summary["calibration_report"]["action"] == "tighten"
    assert summary["promoted"] == 0
    assert summary["monitored"] == 1
    assert summary["runtime_shadow_promotion_block_reason_counts"] == {}
    assert summary["shadow_counterfactual_current_promotes"] == 0
    assert summary["shadow_counterfactual_no_global_gate_promotes"] == 0
    assert summary["shadow_counterfactual_recovered_promotions"] == 0
    assert summary["shadow_counterfactual_recovered_family_counts"] == {}
    assert summary["shadow_counterfactual_still_blocked_reason_counts"] == {}


def test_run_single_cycle_counts_family_shadow_counterfactual_blockers_when_global_gate_is_ignored(
    tmp_path,
    monkeypatch,
) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "mixed-global-blocked", "family": "mixed_family", "market_id": "m-mixed", "rule": []},
            {"id": "missing-global-blocked", "family": "missing_family", "market_id": "m-missing", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return tuple(
            Hypothesis(
                hypothesis_id=str(row["id"]),
                title=f"{row['family']} behind global shadow gate",
                rationale="family-level evidence should remain binding in the counterfactual",
                confidence=0.91,
                metadata={
                    "market_id": str(row["market_id"]),
                    "token_id": f"tok-{row['id']}",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": str(row["family"]),
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_risk_score": "0.08",
                },
            )
            for row in scan_rows
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle.build_forecast_scorecards",
        lambda *args, **kwargs: _shadow_scorecard_summary(
            _shadow_leaderboard_row("mixed_family", tier="mixed", robust=False),
            _shadow_leaderboard_row("missing_family", tier="missing", robust=False),
        ),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=104,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-mixed", "m-missing"),
        feedback_min_samples=1,
        promote_threshold=0.8,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["promoted"] == 0
    assert summary["shadow_counterfactual_current_promotes"] == 0
    assert summary["shadow_counterfactual_no_global_gate_promotes"] == 0
    assert summary["shadow_counterfactual_recovered_promotions"] == 0
    assert summary["shadow_counterfactual_recovered_family_counts"] == {}
    assert summary["shadow_counterfactual_still_blocked_reason_counts"] == {
        "forecast_shadow_missing": 1,
        "forecast_shadow_not_robust": 1,
    }
    assert "forecast_global_shadow_not_accepted" not in summary["shadow_counterfactual_still_blocked_reason_counts"]


def test_run_single_cycle_excludes_non_shadow_blockers_from_shadow_counterfactual_recovery(
    tmp_path,
    monkeypatch,
) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "semantic-blocked", "family": "robust_family", "market_id": "m-semantic", "rule": []},
            {"id": "monitor-only", "family": "robust_family", "market_id": "m-monitor", "rule": []},
            {"id": "below-threshold", "family": "robust_family", "market_id": "m-weak", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="semantic-blocked",
                title="semantic blocker remains binding",
                rationale="semantic block should exclude counterfactual recovery",
                confidence=0.91,
                metadata={
                    "market_id": "m-semantic",
                    "token_id": "tok-semantic",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "robust_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_ambiguity_blocked": "true",
                },
            ),
            Hypothesis(
                hypothesis_id="monitor-only",
                title="monitor-only row remains capped",
                rationale="monitor-only should exclude counterfactual recovery",
                confidence=0.91,
                metadata={
                    "market_id": "m-monitor",
                    "token_id": "tok-monitor",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "robust_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "monitor_only": "true",
                },
            ),
            Hypothesis(
                hypothesis_id="below-threshold",
                title="below-threshold row remains monitored",
                rationale="score threshold should exclude counterfactual recovery",
                confidence=0.79,
                metadata={
                    "market_id": "m-weak",
                    "token_id": "tok-weak",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "robust_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.79",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle.build_forecast_scorecards",
        lambda *args, **kwargs: _shadow_scorecard_summary(_shadow_leaderboard_row("robust_family")),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=105,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-semantic", "m-monitor", "m-weak"),
        feedback_min_samples=1,
        promote_threshold=0.8,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["promoted"] == 0
    assert summary["shadow_counterfactual_current_promotes"] == 0
    assert summary["shadow_counterfactual_no_global_gate_promotes"] == 0
    assert summary["shadow_counterfactual_recovered_promotions"] == 0
    assert summary["shadow_counterfactual_recovered_family_counts"] == {}
    assert summary["shadow_counterfactual_still_blocked_reason_counts"] == {}


def test_run_single_cycle_uses_runtime_shadow_evidence_to_cap_unproven_promotions(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=index,
                hypothesis_id=f"h-pos-{index}",
                market_id="m-pos",
                decision="promote",
                decision_reason="ok",
                validation_score=0.84,
                adjusted_score=0.82,
                regime_state="ok",
                live_allowed=True,
                family="positive_family",
                token_id="tok-pos",
                trade_side="buy",
                reference_price=0.58 + index * 0.07,
                liquidity_score=0.72,
                volume=12000.0,
                decision_ts=float(index),
                semantic_claim_confidence=0.82,
                semantic_risk_score=0.08,
                structural_opportunity_score=0.74,
                structural_pair_executable_edge_bps=120.0,
                structural_pair_fill_ratio=0.88,
            )
            for index in range(1, 7)
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "current-pos", "family": "positive_family", "market_id": "m-pos", "rule": []},
            {"id": "current-novel", "family": "novel_family", "market_id": "m-novel", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="current-pos",
                title="positive shadow-backed candidate",
                rationale="shadow evidence should allow promotion",
                confidence=0.91,
                metadata={
                    "market_id": "m-pos",
                    "token_id": "tok-pos",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "positive_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_risk_score": "0.08",
                },
            ),
            Hypothesis(
                hypothesis_id="current-novel",
                title="novel unproven candidate",
                rationale="missing forecast shadow evidence should cap an otherwise promotable candidate",
                confidence=0.91,
                metadata={
                    "market_id": "m-novel",
                    "token_id": "tok-novel",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "novel_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_risk_score": "0.10",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=100,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-pos", "m-novel"),
        feedback_min_samples=1,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_shadow_evidence_required"] is True
    assert summary["runtime_shadow_promotion_eligible_hypotheses"] == 1
    assert summary["runtime_shadow_promotion_blocked_hypotheses"] == 1
    assert summary["runtime_shadow_forecast_tier_counts"] == {"missing": 1, "robust": 1}
    assert summary["runtime_shadow_promotion_block_reason_counts"] == {"forecast_shadow_missing": 1}
    assert summary["runtime_validation_semantic_penalty_rows"] == 0
    assert summary["runtime_validation_forecast_penalty_rows"] == 1
    assert summary["runtime_validation_overlay_reason_counts"] == {
        "forecast_shadow_missing": 1,
    }
    assert summary["promoted"] == 1
    assert summary["monitored"] == 1
    assert summary["rejected"] == 0

    artifact_path = config.artifacts_dir / "cycle-100.json"
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["runtime_shadow_evidence_required"] is True
    assert payload["runtime_shadow_promotion_eligible_hypotheses"] == 1
    assert payload["runtime_shadow_promotion_blocked_hypotheses"] == 1
    assert payload["runtime_shadow_forecast_tier_counts"] == summary["runtime_shadow_forecast_tier_counts"]
    assert payload["runtime_shadow_promotion_block_reason_counts"] == summary["runtime_shadow_promotion_block_reason_counts"]
    assert payload["runtime_validation_overlay_reason_counts"] == summary["runtime_validation_overlay_reason_counts"]


def test_run_single_cycle_counts_only_truly_promotable_shadow_blocks(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=index,
                hypothesis_id=f"h-pos-{index}",
                market_id="m-pos",
                decision="promote",
                decision_reason="ok",
                validation_score=0.84,
                adjusted_score=0.82,
                regime_state="ok",
                live_allowed=True,
                family="positive_family",
                token_id="tok-pos",
                trade_side="buy",
                reference_price=0.58 + index * 0.07,
                liquidity_score=0.72,
                volume=12000.0,
                decision_ts=float(index),
                semantic_claim_confidence=0.82,
                semantic_risk_score=0.08,
                structural_opportunity_score=0.74,
                structural_pair_executable_edge_bps=120.0,
                structural_pair_fill_ratio=0.88,
            )
            for index in range(1, 7)
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "current-pos", "family": "positive_family", "market_id": "m-pos", "rule": []},
            {"id": "current-novel", "family": "novel_family", "market_id": "m-novel", "rule": []},
            {"id": "current-weak", "family": "novel_family", "market_id": "m-weak", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="current-pos",
                title="positive shadow-backed candidate",
                rationale="shadow evidence should allow promotion",
                confidence=0.91,
                metadata={
                    "market_id": "m-pos",
                    "token_id": "tok-pos",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "positive_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_risk_score": "0.08",
                },
            ),
            Hypothesis(
                hypothesis_id="current-novel",
                title="novel unproven candidate",
                rationale="missing forecast shadow evidence should cap an otherwise promotable candidate",
                confidence=0.91,
                metadata={
                    "market_id": "m-novel",
                    "token_id": "tok-novel",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "novel_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.86",
                    "semantic_risk_score": "0.10",
                },
            ),
            Hypothesis(
                hypothesis_id="current-weak",
                title="low-confidence novel candidate",
                rationale="shadow block reasons should not inflate blocked-promotion KPIs when promotion was impossible anyway",
                confidence=0.49,
                metadata={
                    "market_id": "m-weak",
                    "token_id": "tok-weak",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "novel_family",
                    "reference_price": "0.5",
                    "signal_strength": "0.41",
                    "semantic_risk_score": "0.10",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=101,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-pos", "m-novel", "m-weak"),
        feedback_min_samples=1,
        promote_threshold=0.8,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_shadow_promotion_eligible_hypotheses"] == 1
    assert summary["runtime_shadow_promotion_blocked_hypotheses"] == 1
    assert summary["runtime_shadow_promotion_block_reason_counts"] == {"forecast_shadow_missing": 1}
    assert summary["runtime_validation_overlay_reason_counts"]["forecast_shadow_missing"] == 2
    assert summary["promoted"] == 1
    assert summary["monitored"] == 1
    assert summary["rejected"] == 1

    artifact_path = config.artifacts_dir / "cycle-101.json"
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["runtime_shadow_promotion_blocked_hypotheses"] == 1
    assert payload["runtime_shadow_promotion_block_reason_counts"] == {"forecast_shadow_missing": 1}


def test_run_single_cycle_excludes_semantic_only_blocks_from_runtime_shadow_metrics(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "current-semantic", "family": "semantic_family", "market_id": "m-semantic", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="current-semantic",
                title="semantic blocker only",
                rationale="semantic block should not leak into runtime shadow KPIs when no shadow evidence is required",
                confidence=0.91,
                metadata={
                    "market_id": "m-semantic",
                    "token_id": "tok-semantic",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "semantic_family",
                    "reference_price": "0.5",
                    "semantic_ambiguity_score": "0.25",
                    "semantic_ambiguity_blocked": "true",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=102,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-semantic",),
        feedback_min_samples=1,
        promote_threshold=0.8,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_shadow_evidence_required"] is False
    assert summary["runtime_shadow_promotion_eligible_hypotheses"] == 0
    assert summary["runtime_shadow_promotion_blocked_hypotheses"] == 0
    assert summary["runtime_shadow_promotion_block_reason_counts"] == {}
    assert summary["runtime_validation_overlay_reason_counts"] == {"semantic_ambiguity_penalty": 1}
    assert summary["promoted"] == 0
    assert summary["monitored"] == 1
    assert summary["rejected"] == 0


def test_run_single_cycle_live_canary_dry_run_tracks_execution(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=43,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["execution_mode"] == "live_canary"
    assert summary["executor_dry_run"] is True
    assert summary["target_adapter_runtime_enabled"] is False
    assert summary["executions_dry_run"] >= 1
    assert summary["executions_blocked"] == 0
    assert summary["executions_kill_switched"] == 0
    assert summary["execution_reconciliation_status_counts"] == {}
    assert summary["execution_reason_counts"].get("dry_run", 0) >= 1


def test_run_single_cycle_real_submit_blocks_resting_order_mode_until_lifecycle_is_ready(tmp_path, monkeypatch) -> None:
    executed_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        executed_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=44,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
    )

    summary = run_single_cycle(config)

    assert executed_requests == []
    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] == 1
    assert summary["executions_submitted"] == 0
    assert summary["executions_blocked"] == 0
    assert summary["execution_reason_counts"] == {}
    assert summary["live_block_reason_counts"] == {"resting_order_mode_unsupported": 1}

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=44)
    assert len(journal_rows) == 1
    assert journal_rows[0].live_allowed is False
    assert journal_rows[0].live_reason == "resting_order_mode_unsupported"


def test_run_single_cycle_real_submit_fails_closed_when_freshness_timestamp_is_missing(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=44,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
    )

    summary = run_single_cycle(config)

    assert summary["live_allowed"] == 1
    assert captured_requests == []
    assert summary["executions_blocked"] == 1
    assert summary["execution_reason_counts"].get("freshness_timestamp_missing", 0) == 1


def test_run_single_cycle_real_submit_uses_market_snapshot_timestamp_for_freshness_gate(tmp_path, monkeypatch) -> None:
    captured_requests = []
    captured_configs = []
    captured_runtime_control_planes = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-20T11:59:00Z",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        captured_configs.append(config)
        captured_runtime_control_planes.append(runtime_control_plane)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
    )

    summary = run_single_cycle(config)

    assert [request.client_order_id for request in captured_requests] == ["45:h1:0"]
    assert [config.require_runtime_control_plane_readiness for config in captured_configs] == [False]
    assert captured_runtime_control_planes == [None]
    assert summary["executions_submitted"] == 1
    assert summary["execution_reason_counts"].get("freshness_timestamp_missing", 0) == 0
    assert summary["execution_reason_counts"].get("freshness_timestamp_stale", 0) == 0


def test_run_single_cycle_reports_runtime_control_plane_readiness_blockers_without_submit_accounting(
    tmp_path, monkeypatch
) -> None:
    captured_requests = []
    captured_runtime_control_planes = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        captured_runtime_control_planes.append(runtime_control_plane)
        return ExecutionResult(submitted=False, status="blocked", reasons=("runtime_heartbeat_unknown",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        enable_target_adapter_runtime=True,
    )

    summary = run_single_cycle(config)

    assert [request.client_order_id for request in captured_requests] == ["45:h1:0"]
    assert captured_runtime_control_planes and captured_runtime_control_planes[0] is not None
    assert summary["target_adapter_runtime_enabled"] is True
    assert summary["runtime_control_plane_required"] is True
    assert summary["runtime_control_plane_ready"] is False
    assert summary["runtime_control_plane_readiness_blockers"] == ["runtime_heartbeat_unknown"]
    assert summary["runtime_control_plane_readiness_blocker_counts"] == {"runtime_heartbeat_unknown": 1}
    assert "runtime_heartbeat_unknown" in summary["monetization_live_readiness_blockers"]
    assert summary["monetization_candidate_segments"][0]["live_readiness_blockers"] == [
        "runtime_heartbeat_unknown"
    ]
    assert summary["executions_blocked"] == 1
    assert summary["execution_reason_counts"].get("runtime_heartbeat_unknown", 0) == 1
    assert summary["live_submit_attempts_in_cycle"] == 0
    assert summary["live_submit_notional_attempted"] == 0.0


def test_run_single_cycle_reports_pre_submit_intent_recovery_counters_and_blockers(tmp_path, monkeypatch) -> None:
    captured_runtime_control_planes = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_runtime_control_planes.append(runtime_control_plane)
        return ExecutionResult(submitted=False, status="blocked", reasons=("runtime_recovered_intents_require_reconcile",))

    intent_path = tmp_path / "storage" / "pre_submit_intents.jsonl"
    intent_path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "type": "pre_submit_intent",
            "version": 1,
            "status": "pending",
            "fingerprint": "fp-1",
            "intent": {
                "adapter_kind": "target",
                "client_order_id": "cid-recovered",
                "limit_price": 0.42,
                "market_id": "m-safe",
                "notional": 3.5,
                "side": "buy",
                "size": None,
                "token_id": "tok-1",
            },
        },
        {
            "type": "pre_submit_intent_status",
            "version": 1,
            "client_order_id": "cid-recovered",
            "status": "submitted",
            "order_id": "ord-recovered",
            "terminal": False,
            "status_sequence": 1,
        },
    ]
    intent_path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        enable_target_adapter_runtime=True,
        pre_submit_intent_path=str(intent_path),
    )

    summary = run_single_cycle(config)

    assert captured_runtime_control_planes and captured_runtime_control_planes[0] is not None
    assert summary["pre_submit_intent_recovery"] == {
        "recovered_intent_count": 1,
        "recovered_submitted_order_count": 1,
        "pending_unresolved_intent_count": 0,
        "terminal_intent_count": 0,
        "malformed_row_count": 0,
        "blockers": ["runtime_recovered_intents_require_reconcile"],
    }
    assert "runtime_recovered_intents_require_reconcile" in summary["runtime_control_plane_readiness_blockers"]
    assert summary["runtime_control_plane_readiness_blocker_counts"]["runtime_recovered_intents_require_reconcile"] == 1
    assert "runtime_recovered_intents_require_reconcile" in summary["monetization_live_readiness_blockers"]


def test_run_single_cycle_force_block_reflects_summary(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=44,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        polymarket_api_key="k",
        polymarket_private_key="p",
        executor_force_block=True,
    )

    summary = run_single_cycle(config)

    assert summary["executions_force_blocked"] >= 1
    assert summary["execution_reason_counts"].get("execution_kill_switch_forced", 0) >= 1


def test_run_single_cycle_real_submit_blocks_duplicate_requests_within_cycle(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []},
            {"id": "h2", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t1",
                rationale="r1",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
            Hypothesis(
                hypothesis_id="h2",
                title="t2",
                rationale="r2",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    def _fake_allocate(*args, **kwargs):
        return {"h1": 1.0, "h2": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
    )

    summary = run_single_cycle(config)

    assert [request.client_order_id for request in captured_requests] == ["45:h1:0"]
    assert summary["executions_submitted"] == 1
    assert summary["executions_blocked"] == 1
    assert summary["execution_reason_counts"].get("duplicate_order_detected", 0) == 1


def test_run_single_cycle_real_submit_does_not_poison_duplicate_key_when_live_check_blocks(
    tmp_path, monkeypatch
) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []},
            {"id": "h2", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t1",
                rationale="r1",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:00:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:00:00Z",
                },
            ),
            Hypothesis(
                hypothesis_id="h2",
                title="t2",
                rationale="r2",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    def _fake_allocate(*args, **kwargs):
        return {"h1": 1.0, "h2": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
    )

    summary = run_single_cycle(config)

    assert [request.client_order_id for request in captured_requests] == ["46:h2:1"]
    assert summary["executions_submitted"] == 1
    assert summary["executions_blocked"] == 1
    assert summary["execution_reason_counts"].get("stale_data", 0) == 1
    assert "duplicate_order_detected" not in summary["execution_reason_counts"]


def test_run_single_cycle_real_submit_blocks_market_and_family_exposure_breaches(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []},
            {"id": "h2", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t1",
                rationale="r1",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
            Hypothesis(
                hypothesis_id="h2",
                title="t2",
                rationale="r2",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-2",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                    "market_snapshot_ts": "2026-04-23T11:59:00Z",
                    "rules_snapshot_ts": "2026-04-23T11:59:00Z",
                },
            ),
        )

    def _fake_allocate(*args, **kwargs):
        return {"h1": 1.0, "h2": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)
    monkeypatch.setattr("src.run_cycle._utc_now", lambda: dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc))

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        allocation_max_notional_per_market=1.5,
        allocation_max_notional_per_family=1.5,
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
    )

    summary = run_single_cycle(config)

    assert [request.client_order_id for request in captured_requests] == ["46:h1:0"]
    assert summary["executions_submitted"] == 1
    assert summary["executions_blocked"] == 1
    assert summary["execution_reason_counts"].get("market_exposure_limit_exceeded", 0) == 1
    assert summary["execution_reason_counts"].get("family_exposure_limit_exceeded", 0) == 1


def test_run_single_cycle_blocks_execution_below_min_adjusted_score(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.95,
    )

    summary = run_single_cycle(config)

    assert summary["live_allowed"] >= 1
    assert summary["executions_score_blocked"] >= 1
    assert summary["executions_dry_run"] == 0
    assert summary["executions_blocked"] == 0


def test_run_single_cycle_skips_execution_when_live_safety_blocks(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-unsafe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-unsafe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] >= 1
    assert summary["executions_submitted"] == 0
    assert summary["executions_dry_run"] == 0
    assert summary["executions_blocked"] == 0
    assert summary["execution_reason_counts"] == {}
    assert summary["live_block_reason_counts"].get("market_not_allowlisted", 0) >= 1


def test_run_single_cycle_blocks_batch_ineligible_microstructure_families_in_live_summary(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["proposed"] == 1
    assert summary["promoted"] == 1
    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] == 1
    assert summary["executions_submitted"] == 0
    assert summary["executions_dry_run"] == 0
    assert summary["executions_blocked"] == 0
    assert summary["execution_reason_counts"] == {}
    assert summary["live_block_reason_counts"] == {"family_batch_live_ineligible": 1}
    assert summary["live_block_reason_family_counts"] == {
        "family_batch_live_ineligible": {"spread_dislocation_mean_reversion": 1}
    }

    payload = json.loads((config.artifacts_dir / "cycle-45.json").read_text(encoding="utf-8"))
    assert payload["live_block_reason_counts"] == summary["live_block_reason_counts"]
    assert payload["live_block_reason_family_counts"] == summary["live_block_reason_family_counts"]

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=45)
    assert len(journal_rows) == 1
    assert journal_rows[0].live_allowed is False
    assert journal_rows[0].live_reason == "family_batch_live_ineligible"


def test_run_single_cycle_preserves_live_eligibility_when_non_promoted_rows_precede_promotions(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-low", "family": "oracle_lag_update_lag", "market_id": "m-low", "rule": []},
            {"id": "h-live", "family": "oracle_lag_update_lag", "market_id": "m-live", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-low",
                title="low",
                rationale="not promoted",
                confidence=0.1,
                metadata={
                    "market_id": "m-low",
                    "token_id": "tok-low",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.1",
                },
            ),
            Hypothesis(
                hypothesis_id="h-live",
                title="live",
                rationale="promoted",
                confidence=0.9,
                metadata={
                    "market_id": "m-live",
                    "token_id": "tok-live",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.9",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-live",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["proposed"] == 2
    assert summary["promoted"] == 1
    assert summary["live_allowed"] == 1
    assert summary["executions_dry_run"] == 1
    assert len(captured_requests) == 1
    assert captured_requests[0].market_id == "m-live"


def test_run_single_cycle_uses_dynamic_allowlist_from_feedback_history(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-top", trade_side="buy", reference_price=0.40),
            DecisionJournalEntry(2, "h2", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-top", trade_side="buy", reference_price=0.42),
            DecisionJournalEntry(1, "h3", "m-low", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-low", trade_side="buy", reference_price=0.40),
            DecisionJournalEntry(2, "h4", "m-low", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-low", trade_side="buy", reference_price=0.42),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "top", "family": "oracle_lag_update_lag", "market_id": "m-top", "token_id": "tok-top", "trade_side": "buy", "reference_price": 0.46, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
            {"id": "low", "family": "oracle_lag_update_lag", "market_id": "m-low", "token_id": "tok-low", "trade_side": "buy", "reference_price": 0.39, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        dynamic_allowlist_size=1,
        dynamic_allowlist_min_score=0.5,
        feedback_min_samples=1,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["dynamic_allowed_markets"] == ["m-top"]
    assert summary["effective_allowed_markets"] == ["m-top"]
    assert summary["live_allowed"] == 1


def test_run_single_cycle_fails_closed_when_dynamic_allowlist_resolves_empty(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "top", "family": "oracle_lag_update_lag", "market_id": "m-top", "token_id": "tok-top", "trade_side": "buy", "reference_price": 0.46, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []}
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        dynamic_allowlist_size=1,
        dynamic_allowlist_min_score=0.9,
        feedback_min_samples=3,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["dynamic_allowed_markets"] == []
    assert summary["effective_allowed_markets"] == []
    assert summary["dynamic_allowlist_fail_closed"] is True
    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] >= 1


def test_run_single_cycle_fails_closed_when_static_and_dynamic_allowlists_do_not_overlap(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-top", trade_side="buy", reference_price=0.40),
            DecisionJournalEntry(2, "h2", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-top", trade_side="buy", reference_price=0.42),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "top", "family": "oracle_lag_update_lag", "market_id": "m-top", "token_id": "tok-top", "trade_side": "buy", "reference_price": 0.47, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
            {"id": "static", "family": "oracle_lag_update_lag", "market_id": "m-static", "token_id": "tok-static", "trade_side": "buy", "reference_price": 0.47, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-static",),
        dynamic_allowlist_size=1,
        dynamic_allowlist_min_score=0.5,
        feedback_min_samples=1,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["dynamic_allowed_markets"] == ["m-top"]
    assert summary["effective_allowed_markets"] == []
    assert summary["dynamic_allowlist_fail_closed"] is True
    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] >= 1


def test_run_single_cycle_uses_allocator_notional_and_trade_side(tmp_path, monkeypatch) -> None:
    captured_requests = []
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m-sell", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-sell", trade_side="sell", reference_price=0.70),
            DecisionJournalEntry(2, "h2", "m-sell", "promote", "ok", 0.84, 0.84, "ok", True, family="oracle_lag_update_lag", token_id="tok-sell", trade_side="sell", reference_price=0.68),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-sell", "family": "oracle_lag_update_lag", "market_id": "m-sell", "token_id": "tok-sell", "trade_side": "sell", "reference_price": 0.62, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 20000, "rule": []}
        ]

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=47,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-sell",),
        max_order_notional=3.0,
        allocation_bankroll=6.0,
        allocation_max_notional_per_market=3.0,
        allocation_max_notional_per_family=3.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["allocator_candidates"] == 1
    assert summary["allocated_notional_total"] > 0
    assert len(captured_requests) == 1
    assert captured_requests[0].side == "sell"
    assert captured_requests[0].notional > 0


def test_run_single_cycle_blocks_execution_when_allocator_approves_no_budget(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-low-budget", "family": "oracle_lag_update_lag", "market_id": "m-low-budget", "token_id": "tok-low-budget", "trade_side": "buy", "reference_price": 0.51, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 15000, "rule": []}
        ]

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=47,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-low-budget",),
        allocation_bankroll=0.0,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["allocator_candidates"] == 1
    assert summary["allocated_notional_total"] == 0
    assert summary["executions_allocation_blocked"] == 1
    assert captured_requests == []


def test_run_single_cycle_runtime_live_gate_uses_effective_safety_config(tmp_path, monkeypatch) -> None:
    captured_live_configs = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    def _fake_runtime_gate(request, config):
        captured_live_configs.append(
            {
                "enabled": config.enabled,
                "kill_switch": config.kill_switch,
                "allowed_markets": config.allowed_markets,
                "max_order_notional": config.max_order_notional,
            }
        )
        return SimpleNamespace(allowed=True, reasons=())

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.evaluate_live_order", _fake_runtime_gate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=48,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe", "m-shadow"),
        max_order_notional=3.0,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    run_single_cycle(config)

    assert captured_live_configs == [
        {
            "enabled": True,
            "kill_switch": False,
            "allowed_markets": ("m-safe", "m-shadow"),
            "max_order_notional": 3.0,
        }
    ]


def test_run_single_cycle_blocks_invalid_trade_side_instead_of_defaulting_to_buy(tmp_path, monkeypatch) -> None:
    captured_requests = []
    hypothesis = Hypothesis(
        hypothesis_id="h1",
        title="t",
        rationale="r",
        confidence=0.9,
        metadata={
            "market_id": "m-safe",
            "token_id": "tok-1",
            "order_notional": "2",
            "trade_side": "hold",
            "family": "oracle_lag_update_lag",
            "reference_price": "0.5",
            "signal_strength": "0.8",
        },
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (hypothesis,)

    def _fake_run_cycle(self, cycle_id, regime_metrics=None, drift_metrics=None):
        return SimpleNamespace(
            cycle_id=cycle_id,
            proposed=(hypothesis,),
            decisions=(hypothesis,),
            promoted=(hypothesis,),
            monitored=(),
            rejected=(),
            live_decisions=(SimpleNamespace(allowed=True, reasons=()),),
            decision_traces=(
                SimpleNamespace(
                    hypothesis_id="h1",
                    live_allowed=True,
                    adjusted_validation_score=0.95,
                    governance_decision="promote",
                ),
            ),
            calibration_report=None,
            regime_decision=None,
        )

    def _fake_allocate(*args, **kwargs):
        return {"h1": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.Coordinator.run_cycle", _fake_run_cycle)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=48,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert captured_requests == []
    assert summary["executions_side_blocked"] == 1
    assert summary["execution_reason_counts"] == {"trade_side_invalid": 1}


def test_run_single_cycle_enforces_submit_cap_and_reason_breakdown(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-a", "rule": []},
            {"id": "h2", "family": "oracle_lag_update_lag", "market_id": "m-b", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t1",
                rationale="r1",
                confidence=0.9,
                metadata={
                    "market_id": "m-a",
                    "token_id": "tok-a",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
            Hypothesis(
                hypothesis_id="h2",
                title="t2",
                rationale="r2",
                confidence=0.9,
                metadata={
                    "market_id": "m-b",
                    "token_id": "tok-b",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    def _fake_runtime_gate(request, config):
        return SimpleNamespace(allowed=True, reasons=())

    def _fake_allocate(*args, **kwargs):
        return {"h1": 1.0, "h2": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.evaluate_live_order", _fake_runtime_gate)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=49,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-a", "m-b"),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        executor_max_live_submits_per_cycle=1,
        executor_max_live_notional_per_cycle=10.0,
    )

    summary = run_single_cycle(config)

    assert [request.market_id for request in captured_requests] == ["m-a"]
    assert summary["executions_submitted"] == 1
    assert summary["executions_cycle_cap_blocked"] == 1
    assert summary["live_submit_attempts_in_cycle"] == 1
    assert summary["live_submit_notional_attempted"] == 1.0
    assert summary["execution_reason_counts"].get("cycle_submit_cap_reached", 0) == 1
    assert summary["execution_reason_side_counts"] == {"cycle_submit_cap_reached": {"buy": 1}}
    assert summary["execution_reason_family_counts"] == {
        "cycle_submit_cap_reached": {"oracle_lag_update_lag": 1}
    }


def test_run_single_cycle_enforces_notional_cap(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-a", "rule": []},
            {"id": "h2", "family": "oracle_lag_update_lag", "market_id": "m-b", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t1",
                rationale="r1",
                confidence=0.9,
                metadata={
                    "market_id": "m-a",
                    "token_id": "tok-a",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
            Hypothesis(
                hypothesis_id="h2",
                title="t2",
                rationale="r2",
                confidence=0.9,
                metadata={
                    "market_id": "m-b",
                    "token_id": "tok-b",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    def _fake_runtime_gate(request, config):
        return SimpleNamespace(allowed=True, reasons=())

    def _fake_allocate(*args, **kwargs):
        return {"h1": 1.0, "h2": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=())

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.evaluate_live_order", _fake_runtime_gate)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=50,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-a", "m-b"),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        executor_max_live_submits_per_cycle=5,
        executor_max_live_notional_per_cycle=1.5,
    )

    summary = run_single_cycle(config)

    assert [request.market_id for request in captured_requests] == ["m-a"]
    assert summary["executions_submitted"] == 1
    assert summary["executions_cycle_cap_blocked"] == 1
    assert summary["live_submit_attempts_in_cycle"] == 1
    assert summary["live_submit_notional_attempted"] == 1.0
    assert summary["execution_reason_counts"].get("cycle_notional_cap_reached", 0) == 1


def test_run_single_cycle_forwards_live_executor_credentials(tmp_path, monkeypatch) -> None:
    captured_configs = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    def _fake_runtime_gate(request, config):
        return SimpleNamespace(allowed=True, reasons=())

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_configs.append(config)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.evaluate_live_order", _fake_runtime_gate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=51,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        polymarket_api_key="api-k",
        polymarket_private_key="pk-k",
        polymarket_passphrase="pass-k",
        polymarket_address="0x1111111111111111111111111111111111111111",
        polymarket_funder_address="0x2222222222222222222222222222222222222222",
        polymarket_l1_private_key="0xabc123",
        polymarket_chain_id=137,
        polymarket_signature_type=2,
    )

    run_single_cycle(config)

    assert len(captured_configs) == 1
    assert captured_configs[0].api_key == "api-k"
    assert captured_configs[0].private_key == "pk-k"
    assert captured_configs[0].passphrase == "pass-k"
    assert captured_configs[0].address == "0x1111111111111111111111111111111111111111"
    assert captured_configs[0].funder_address == "0x2222222222222222222222222222222222222222"
    assert captured_configs[0].l1_private_key == "0xabc123"
    assert captured_configs[0].chain_id == 137
    assert captured_configs[0].signature_type == 2
    assert captured_configs[0].enable_target_adapter_runtime is False


def test_run_single_cycle_forwards_target_adapter_runtime_opt_in(tmp_path, monkeypatch) -> None:
    captured_configs = []
    captured_runtime_control_planes = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "oracle_lag_update_lag", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "1",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
            ),
        )

    def _fake_runtime_gate(request, config):
        return SimpleNamespace(allowed=True, reasons=())

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_configs.append(config)
        captured_runtime_control_planes.append(runtime_control_plane)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.evaluate_live_order", _fake_runtime_gate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=52,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        resting_order_lifecycle_ready=True,
        polymarket_adapter_kind="target",
        enable_target_adapter_runtime=True,
        polymarket_api_key="api-k",
        polymarket_private_key="pk-k",
        polymarket_passphrase="pass-k",
        polymarket_address="0x1111111111111111111111111111111111111111",
        polymarket_l1_private_key="0xabc123",
        allocation_max_notional_per_market=2.75,
        executor_max_live_notional_per_cycle=3.25,
    )

    run_single_cycle(config)

    assert len(captured_configs) == 1
    assert captured_configs[0].adapter_kind == "target"
    assert captured_configs[0].enable_target_adapter_runtime is True
    assert len(captured_runtime_control_planes) == 1
    assert captured_runtime_control_planes[0] is not None
    assert captured_runtime_control_planes[0].max_active_notional == 3.25
    assert captured_runtime_control_planes[0].max_active_market_notional == 2.75


def test_run_single_cycle_wires_auto_calibration_and_runtime_metrics(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(2, "h2", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(3, "h3", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(4, "h4", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(5, "h5", "m3", "monitor", "ok", 0.7, 0.7, "ok", False),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-auto", "family": "spread_dislocation_mean_reversion", "market_id": "m-auto", "token_id": "tok-auto", "trade_side": "buy", "reference_price": 0.55, "signal_strength": 0.9, "liquidity_score": 0.7, "volume": 12000, "spread_bps": 18, "rule": []}
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=48,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=100,
        calibration_target_promote_rate=0.4,
        calibration_tolerance=0.05,
        calibration_threshold_step=0.05,
        calibration_min_samples=5,
    )

    summary = run_single_cycle(config)

    assert summary["calibration_report"] is not None
    assert summary["calibration_report"]["action"] == "tighten"
    assert summary["runtime_regime_metrics"]["fill_rate"] > 0
    assert summary["runtime_drift_metrics"]["realized_fill_rate"] > 0


def test_run_single_cycle_preserves_spread_signal_in_runtime_regime_metrics(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-wide", "family": "spread_dislocation_mean_reversion", "market_id": "m-wide", "token_id": "tok-wide", "trade_side": "buy", "reference_price": 0.52, "signal_strength": 0.9, "liquidity_score": 0.7, "volume": 9000, "spread_bps": 150, "rule": []}
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=49,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_regime_metrics"]["spread_bps"] == 150.0
    assert summary["regime_state"] in {"monitor", "halt"}


def test_run_single_cycle_normalizes_low_reference_spread_in_runtime_regime_metrics(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-low-ref",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-low-ref",
                "token_id": "tok-low-ref",
                "trade_side": "buy",
                "reference_price": 0.05,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "spread_bps": 2000,
                "rule": [],
            },
            {
                "id": "h-mid-ref",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-mid-ref",
                "token_id": "tok-mid-ref",
                "trade_side": "buy",
                "reference_price": 0.6,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "spread_bps": 80,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=50,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    # h-low-ref spread: 2000 bps @ 0.05 reference becomes 125 bps on 0.8 floor.
    # Median of [125, 80] => 102.5 bps.
    assert summary["runtime_regime_metrics"]["spread_bps"] == pytest.approx(102.5)
    assert summary["regime_state"] != "halt"


def test_safe_float_returns_default_for_non_finite_values() -> None:
    assert _safe_float(float("inf"), 7.5) == 7.5
    assert _safe_float(float("-inf"), 7.5) == 7.5


def test_apply_cli_overrides_ignores_non_finite_max_order_notional(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        max_order_notional=2.5,
        decision_journal_history_limit=77,
        relaxed_paper_discovery_enabled=True,
        relaxed_paper_discovery_score_threshold=0.72,
        relaxed_paper_discovery_max_observations=11,
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=float("inf"),
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
    )

    overridden = apply_cli_overrides(base, args)

    assert overridden.max_order_notional == 2.5
    assert overridden.decision_journal_history_limit == 77
    assert overridden.relaxed_paper_discovery_enabled is True
    assert overridden.relaxed_paper_discovery_score_threshold == 0.72
    assert overridden.relaxed_paper_discovery_max_observations == 11


def test_apply_cli_overrides_preserves_hyperliquid_probability_comparison_margin(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        hyperliquid_probability_comparison_enabled=True,
        hyperliquid_probability_comparison_uncertainty_margin_bps=125.5,
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        discovery_limit=None,
        book_probe_limit=None,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=None,
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
    )

    overridden = apply_cli_overrides(base, args)

    assert overridden.hyperliquid_probability_comparison_enabled is True
    assert overridden.hyperliquid_probability_comparison_uncertainty_margin_bps == 125.5


def test_apply_cli_overrides_preserves_broad_same_venue_reprobe_controls(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        broad_same_venue_reprobe_limit=7,
        broad_same_venue_reprobe_max_quote_age_ms=45_000,
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        discovery_limit=None,
        book_probe_limit=None,
        book_probe_chunk_size=None,
        book_probe_chunk_sleep_seconds=None,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=None,
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
    )

    overridden = apply_cli_overrides(base, args)

    assert overridden.broad_same_venue_reprobe_enabled is True
    assert overridden.broad_same_venue_reprobe_limit == 7
    assert overridden.broad_same_venue_reprobe_max_quote_age_ms == 45_000


def test_apply_cli_overrides_accepts_wide_discovery_controls(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=50,
        discovery_limit=None,
        book_probe_limit=None,
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        discovery_limit=1000,
        book_probe_limit=300,
        book_probe_chunk_size=50,
        book_probe_chunk_sleep_seconds=0.1,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=None,
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
    )

    overridden = apply_cli_overrides(base, args)

    assert overridden.market_limit == 50
    assert overridden.discovery_limit == 1000
    assert overridden.book_probe_limit == 300
    assert overridden.book_probe_chunk_size == 50
    assert overridden.book_probe_chunk_sleep_seconds == 0.1


def test_apply_cli_overrides_rejects_non_positive_wide_discovery_controls(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        discovery_limit=0,
        book_probe_limit=300,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=None,
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
    )

    with pytest.raises(ValueError, match="--discovery-limit must be > 0"):
        apply_cli_overrides(base, args)


def test_run_single_cycle_blocks_execution_when_allocator_notional_exceeds_live_limit(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-over",
                "family": "oracle_lag_update_lag",
                "market_id": "m-safe",
                "token_id": "tok-1",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-over",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.5",
                    "signal_strength": "0.9",
                    "liquidity_score": "0.8",
                    "volume": "10000",
                },
            ),
        )

    def _fake_allocate(*args, **kwargs):
        return {"h-over": 9.0}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=51,
        enable_live=True,
        kill_switch=False,
        max_order_notional=2.0,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert captured_requests == []
    assert summary["executions_blocked"] >= 1
    assert summary["execution_reason_counts"].get("order_notional_too_large", 0) >= 1


def test_run_single_cycle_regime_fill_rate_not_tied_to_trade_side(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-no-side",
                "family": "oracle_lag_update_lag",
                "market_id": "m-no-side",
                "token_id": "tok-no-side",
                # intentionally no trade_side field
                "reference_price": 0.53,
                "signal_strength": 0.88,
                "liquidity_score": 0.75,
                "volume": 8000,
                "spread_bps": 22,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=52,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_regime_metrics"]["fill_rate"] > 0.6


def test_run_single_cycle_uses_cycle_index_when_auto_calibration_enabled_without_cycle_id(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(2, "h2", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            # legacy timestamp-style cycle id; should not define next calibration index
            DecisionJournalEntry(1_710_000_000, "h-ts", "m-ts", "promote", "ok", 0.9, 0.9, "ok", True),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-auto",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-auto",
                "token_id": "tok-auto",
                "trade_side": "buy",
                "reference_price": 0.52,
                "signal_strength": 0.8,
                "liquidity_score": 0.7,
                "volume": 7000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=None,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=30,
        calibration_min_samples=1,
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 3


def test_run_single_cycle_uses_artifact_history_for_next_auto_calibration_cycle_id(tmp_path, monkeypatch) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    (artifacts_dir / "cycle-3.json").write_text("{}", encoding="utf-8")

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-auto-artifact",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-auto-artifact",
                "token_id": "tok-auto-artifact",
                "trade_side": "buy",
                "reference_price": 0.52,
                "signal_strength": 0.8,
                "liquidity_score": 0.7,
                "volume": 7000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=artifacts_dir,
        cycle_id=None,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=30,
        calibration_min_samples=1,
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 4


def test_run_single_cycle_sanitizes_invalid_calibration_inputs(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-cal",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-cal",
                "token_id": "tok-cal",
                "trade_side": "buy",
                "reference_price": 0.52,
                "signal_strength": 0.8,
                "liquidity_score": 0.7,
                "volume": 7000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=54,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=1,
        calibration_target_promote_rate=1.5,
        calibration_tolerance=1.5,
        calibration_threshold_step=0.0,
        calibration_min_samples=0,
    )

    summary = run_single_cycle(config)

    assert summary["calibration_report"] is not None


def test_run_single_cycle_sanitizes_invalid_allocator_inputs(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-alloc",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-alloc",
                "token_id": "tok-alloc",
                "trade_side": "buy",
                "reference_price": 0.55,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=55,
        enable_live=False,
        kill_switch=True,
        allocation_max_notional_per_market=0.0,
        allocation_max_notional_per_family=-1.0,
        allocation_correlation_penalty=2.0,
    )

    summary = run_single_cycle(config)

    assert "allocated_notional_total" in summary


def test_run_single_cycle_allocator_excludes_score_blocked_candidates(tmp_path, monkeypatch) -> None:
    captured_metric_ids: list[str] = []
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-high", "family": "oracle_lag_update_lag", "market_id": "m-high", "rule": []},
            {"id": "h-low", "family": "oracle_lag_update_lag", "market_id": "m-low", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-high",
                title="high",
                rationale="r",
                confidence=0.95,
                metadata={
                    "market_id": "m-high",
                    "token_id": "tok-high",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.55",
                    "signal_strength": "0.95",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
            Hypothesis(
                hypothesis_id="h-low",
                title="low",
                rationale="r",
                confidence=0.81,
                metadata={
                    "market_id": "m-low",
                    "token_id": "tok-low",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "oracle_lag_update_lag",
                    "reference_price": "0.55",
                    "signal_strength": "0.81",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
        )

    def _fake_allocate(*, metrics, bankroll, config, confidence_aware_bankroll):
        captured_metric_ids.extend(metric.hypothesis_id for metric in metrics)
        return {metric.hypothesis_id: 1.0 for metric in metrics}

    def _fake_execute(request, *, config, guard_state, force_block, runtime_control_plane=None):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=56,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-high", "m-low"),
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.9,
    )

    summary = run_single_cycle(config)

    assert "h-high" in captured_metric_ids
    assert "h-low" not in captured_metric_ids
    assert summary["executions_score_blocked"] >= 1
    assert len(captured_requests) == 1
    assert captured_requests[0].market_id == "m-high"



def test_run_single_cycle_reports_semantic_shadow_provider_counts_and_journal_fields(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "oracle-lag:m-sem",
                "family": "oracle_lag_update_lag",
                "market_id": "m-sem",
                "token_id": "tok-sem",
                "semantic_claim_id": "claim-cpi-apr-2026",
                "semantic_claim_subject": "us cpi",
                "semantic_claim_comparator": "gt",
                "semantic_claim_threshold": "3%",
                "semantic_claim_time_scope": "2026-04",
                "semantic_claim_resolution_authority": "Official BLS CPI release",
                "semantic_claim_confidence": 0.82,
                "semantic_claim_provider": "dspy",
                "semantic_ambiguity_score": 0.21,
                "semantic_ambiguity_level": "low",
                "semantic_ambiguity_flags": ["shadow_safe"],
                "semantic_ambiguity_blocked": False,
                "semantic_ambiguity_provider": "dspy",
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=77,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["semantic_shadow_claim_provider_counts"] == {"dspy": 1}
    assert summary["semantic_shadow_ambiguity_provider_counts"] == {"dspy": 1}
    assert summary["semantic_shadow_ambiguity_level_counts"] == {"low": 1}
    assert summary["semantic_shadow_ambiguity_blocked"] == 0

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=77)
    assert len(journal_rows) == 1
    assert journal_rows[0].semantic_claim_id == "claim-cpi-apr-2026"
    assert journal_rows[0].semantic_claim_provider == "dspy"
    assert journal_rows[0].semantic_ambiguity_score == 0.21
    assert journal_rows[0].semantic_ambiguity_level == "low"
    assert journal_rows[0].semantic_ambiguity_flags == "shadow_safe"
    assert journal_rows[0].semantic_ambiguity_provider == "dspy"



def test_load_config_from_env_parses_semantic_shadow_enabled(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("AI_SCREENER_SEMANTIC_SHADOW_ENABLED", "true")
    monkeypatch.setenv("AI_SCREENER_RELAXED_PAPER_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("AI_SCREENER_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD", "0.73")
    monkeypatch.setenv("AI_SCREENER_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS", "17")

    config = load_config_from_env()

    assert config.semantic_shadow_enabled is True
    assert config.relaxed_paper_discovery_enabled is True
    assert config.relaxed_paper_discovery_score_threshold == 0.73
    assert config.relaxed_paper_discovery_max_observations == 17


def test_load_config_from_env_parses_wide_discovery_controls(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("AI_SCREENER_MARKET_LIMIT", "300")
    monkeypatch.setenv("AI_SCREENER_DISCOVERY_LIMIT", "5000")
    monkeypatch.setenv("AI_SCREENER_BOOK_PROBE_LIMIT", "400")
    monkeypatch.setenv("AI_SCREENER_BOOK_PROBE_CHUNK_SIZE", "100")
    monkeypatch.setenv("AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS", "0.2")
    monkeypatch.setenv("AI_SCREENER_DECISION_JOURNAL_HISTORY_LIMIT", "1234")

    config = load_config_from_env()

    assert config.market_limit == 300
    assert config.discovery_limit == 5000
    assert config.book_probe_limit == 400
    assert config.book_probe_chunk_size == 100
    assert config.book_probe_chunk_sleep_seconds == 0.2
    assert config.decision_journal_history_limit == 1234


def test_load_config_from_env_parses_live_executor_credentials_and_caps(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE", "7")
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE", "9.5")
    monkeypatch.setenv("POLYMARKET_API_KEY", "api-k")
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "pk-k")
    monkeypatch.setenv("POLYMARKET_PASSPHRASE", "pass-k")
    monkeypatch.setenv("POLY_ADDRESS", "0x1111111111111111111111111111111111111111")
    monkeypatch.setenv("POLY_FUNDER_ADDRESS", "0x2222222222222222222222222222222222222222")
    monkeypatch.setenv("POLYMARKET_L1_PRIVATE_KEY", "0xabc123")
    monkeypatch.setenv("POLYMARKET_CHAIN_ID", "137")
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "2")

    config = load_config_from_env()

    assert config.executor_max_live_submits_per_cycle == 7
    assert config.executor_max_live_notional_per_cycle == 9.5
    assert config.polymarket_api_key == "api-k"
    assert config.polymarket_private_key == "pk-k"
    assert config.polymarket_passphrase == "pass-k"
    assert config.polymarket_address == "0x1111111111111111111111111111111111111111"
    assert config.polymarket_funder_address == "0x2222222222222222222222222222222222222222"
    assert config.polymarket_l1_private_key == "0xabc123"
    assert config.polymarket_chain_id == 137
    assert config.polymarket_signature_type == 2


def test_load_config_from_env_rejects_invalid_live_cap_env_values(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE", "not-an-int")
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE", "not-a-float")

    with pytest.raises(ValueError):
        load_config_from_env()


def test_load_config_from_env_defaults_signature_type_for_proxy_funder(monkeypatch) -> None:
    monkeypatch.setenv("POLY_ADDRESS", "0x1111111111111111111111111111111111111111")
    monkeypatch.setenv("POLY_FUNDER_ADDRESS", "0x2222222222222222222222222222222222222222")
    monkeypatch.delenv("POLYMARKET_SIGNATURE_TYPE", raising=False)

    config = load_config_from_env()

    assert config.polymarket_signature_type == 2


def test_load_config_from_env_parses_target_adapter_runtime_opt_in(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME", "true")

    config = load_config_from_env()

    assert config.enable_target_adapter_runtime is True


def test_load_config_from_env_parses_hyperliquid_probability_comparison_margin(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS", "125.5")

    config = load_config_from_env()

    assert config.hyperliquid_probability_comparison_uncertainty_margin_bps == 125.5


def test_apply_cli_overrides_preserves_semantic_shadow_and_live_credentials(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        semantic_shadow_enabled=True,
        polymarket_adapter_kind="target",
        enable_target_adapter_runtime=True,
        polymarket_api_key="api-k",
        polymarket_private_key="pk-k",
        polymarket_passphrase="pass-k",
        polymarket_address="0x1111111111111111111111111111111111111111",
        polymarket_funder_address="0x2222222222222222222222222222222222222222",
        polymarket_l1_private_key="0xabc123",
        polymarket_chain_id=137,
        polymarket_signature_type=2,
        executor_max_live_submits_per_cycle=4,
        executor_max_live_notional_per_cycle=6.5,
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        discovery_limit=None,
        book_probe_limit=None,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=None,
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
        enable_target_adapter_runtime=False,
    )

    config = apply_cli_overrides(base, args)

    assert config.semantic_shadow_enabled is True
    assert config.polymarket_adapter_kind == "target"
    assert config.enable_target_adapter_runtime is True
    assert config.polymarket_api_key == "api-k"
    assert config.polymarket_private_key == "pk-k"
    assert config.polymarket_passphrase == "pass-k"
    assert config.polymarket_address == "0x1111111111111111111111111111111111111111"
    assert config.polymarket_funder_address == "0x2222222222222222222222222222222222222222"
    assert config.polymarket_l1_private_key == "0xabc123"
    assert config.polymarket_chain_id == 137
    assert config.polymarket_signature_type == 2
    assert config.executor_max_live_submits_per_cycle == 4
    assert config.executor_max_live_notional_per_cycle == 6.5



def test_run_single_cycle_reports_claim_graph_relation_counts_and_journal_fields(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "oracle-lag:m-graph-a",
                "family": "oracle_lag_update_lag",
                "market_id": "m-graph-a",
                "token_id": "tok-a",
                "claim_cluster_id": "semantic:claim-cpi-apr-2026",
                "claim_graph_peer_count": 1,
                "claim_graph_peer_market_ids": ["m-graph-b"],
                "claim_graph_relation_types": ["exact_equivalent"],
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=78,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["claim_graph_clustered_hypotheses"] == 1
    assert summary["claim_graph_relation_type_counts"] == {"exact_equivalent": 1}

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=78)
    assert len(journal_rows) == 1
    assert journal_rows[0].claim_cluster_id == "semantic:claim-cpi-apr-2026"
    assert journal_rows[0].claim_graph_peer_count == 1
    assert journal_rows[0].claim_graph_peer_market_ids == "m-graph-b"
    assert journal_rows[0].claim_graph_relation_types == "exact_equivalent"


def test_run_single_cycle_reports_structural_monitor_summary_and_caps_monitor_only_rows(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "structural_exact_equivalent_monitor:m-graph-a",
                "family": "structural_exact_equivalent_monitor",
                "market_id": "m-graph-a",
                "token_id": "tok-a",
                "monitor_only": True,
                "claim_relation_type": "exact_equivalent",
                "claim_relation_peer_count": 1,
                "claim_relation_peer_market_ids": ["m-graph-b"],
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="structural_exact_equivalent_monitor:m-graph-a",
                title="structural monitor",
                rationale="r",
                confidence=0.91,
                metadata={
                    "market_id": "m-graph-a",
                    "token_id": "tok-a",
                    "trade_side": "",
                    "family": "structural_exact_equivalent_monitor",
                    "reference_price": "0.5",
                    "signal_strength": "0.91",
                    "monitor_only": "true",
                    "claim_relation_type": "exact_equivalent",
                    "claim_relation_peer_count": "1",
                    "claim_relation_peer_market_ids": "m-graph-b",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=79,
        enable_live=False,
        kill_switch=True,
        promote_threshold=0.75,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["structural_monitor_rows"] == 1
    assert summary["structural_relation_type_counts"] == {"exact_equivalent": 1}
    assert summary["promoted"] == 0
    assert summary["monitored"] == 1

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=79)
    assert len(journal_rows) == 1
    assert journal_rows[0].monitor_only is True
    assert journal_rows[0].claim_relation_type == "exact_equivalent"
    assert journal_rows[0].claim_relation_peer_count == 1
    assert journal_rows[0].claim_relation_peer_market_ids == "m-graph-b"


def test_run_single_cycle_reports_semantic_risk_monitor_summary_and_journal_fields(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "semantic_resolution_risk_monitor:m-risk",
                "family": "semantic_resolution_risk_monitor",
                "market_id": "m-risk",
                "token_id": "tok-risk",
                "monitor_only": True,
                "semantic_risk_type": "resolution_risk",
                "semantic_risk_score": 0.55,
                "semantic_risk_level": "high",
                "semantic_risk_flags": ["clarification_seen", "revised_data_sensitive"],
                "reference_price": 0.51,
                "spread_bps": 18.0,
                "liquidity_score": 0.72,
                "volume": 5000.0,
                "rule": [],
            },
            {
                "id": "semantic_title_rules_divergence_monitor:m-risk",
                "family": "semantic_title_rules_divergence_monitor",
                "market_id": "m-risk",
                "token_id": "tok-risk",
                "monitor_only": True,
                "semantic_risk_type": "title_rules_divergence",
                "semantic_risk_score": 0.9,
                "semantic_risk_level": "high",
                "semantic_risk_flags": ["comparator_conflict"],
                "reference_price": 0.51,
                "spread_bps": 18.0,
                "liquidity_score": 0.72,
                "volume": 5000.0,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=80,
        enable_live=False,
        kill_switch=True,
        promote_threshold=0.65,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["semantic_risk_monitor_rows"] == 2
    assert summary["semantic_risk_type_counts"] == {"resolution_risk": 1, "title_rules_divergence": 1}
    assert summary["semantic_risk_level_counts"] == {"high": 2}
    assert summary["promoted"] == 0
    assert summary["monitored"] == 2

    journal_rows = JsonlStorage(root_dir=config.storage_dir).list_decision_journal(cycle_id=80)
    assert len(journal_rows) == 2
    risk_row = next(row for row in journal_rows if row.semantic_risk_type == "resolution_risk")
    assert risk_row.monitor_only is True
    assert risk_row.semantic_risk_score == 0.55
    assert risk_row.semantic_risk_level == "high"
    assert risk_row.semantic_risk_flags == "clarification_seen,revised_data_sensitive"


def test_run_single_cycle_reports_structural_relation_type_counts_for_enriched_monitor_rows(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "structural_complementary_action_monitor:m-cut",
                "family": "structural_complementary_action_monitor",
                "market_id": "m-cut",
                "token_id": "tok-cut",
                "monitor_only": True,
                "claim_relation_type": "complementary_action",
                "claim_relation_peer_count": 1,
                "claim_relation_peer_market_ids": ["m-hold"],
                "reference_price": 0.51,
                "spread_bps": 18.0,
                "liquidity_score": 0.72,
                "volume": 5000.0,
                "rule": [],
            },
            {
                "id": "structural_comparator_split_monitor:m-cut",
                "family": "structural_comparator_split_monitor",
                "market_id": "m-cut",
                "token_id": "tok-cut",
                "monitor_only": True,
                "claim_relation_type": "comparator_split",
                "claim_relation_peer_count": 1,
                "claim_relation_peer_market_ids": ["m-over"],
                "reference_price": 0.51,
                "spread_bps": 18.0,
                "liquidity_score": 0.72,
                "volume": 5000.0,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=81,
        enable_live=False,
        kill_switch=True,
        promote_threshold=0.65,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["structural_monitor_rows"] == 2
    assert summary["structural_relation_type_counts"] == {
        "comparator_split": 1,
        "complementary_action": 1,
    }
    assert summary["promoted"] == 0
    assert summary["monitored"] == 2



def test_run_single_cycle_reports_structural_trade_templates_and_top_candidates(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "structural_exact_equivalent_monitor:m-rich",
                "family": "structural_exact_equivalent_monitor",
                "market_id": "m-rich",
                "token_id": "tok-rich",
                "monitor_only": True,
                "claim_relation_type": "exact_equivalent",
                "claim_relation_peer_count": 1,
                "claim_relation_peer_market_ids": ["m-cheap"],
                "reference_price": 0.63,
                "spread_bps": 12.0,
                "liquidity_score": 0.71,
                "volume": 7000.0,
                "structural_gap_bps": 900.0,
                "structural_gap_peer_market_ids": ["m-cheap"],
                "structural_dislocation_case": "equivalent_price_gap",
                "structural_dislocation_summary": "equivalent claim priced above peer",
                "structural_opportunity_score": 0.879,
                "structural_opportunity_rank": 1,
                "structural_trade_template": "sell_rich_buy_cheap",
                "structural_anchor_market_ids": ["m-rich", "m-cheap"],
                "structural_net_edge_bps": 879.0,
                "structural_pair_id": "structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
                "structural_leg_plan": [
                    {"market_id": "m-rich", "action": "sell", "role": "primary"},
                    {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
                ],
                "structural_pair_notional_hint": 2.0,
                "structural_pair_cost_floor_bps": 21.0,
                "structural_pair_displayed_edge_bps": 900.0,
                "structural_pair_effective_spread_bps": 10.5,
                "structural_pair_slippage_reserve_bps": 7.6,
                "structural_pair_fee_floor_bps": 12.0,
                "structural_pair_target_notional": 25.0,
                "structural_pair_executable_notional": 25.0,
                "structural_pair_unfilled_notional": 0.0,
                "structural_pair_fill_ratio": 1.0,
                "structural_pair_partial_fill_status": "full",
                "structural_pair_capacity_bottleneck_market_ids": [],
                "structural_pair_depth_capacity_notional": 80.0,
                "structural_pair_depth_utilization": 0.312,
                "structural_pair_executable_edge_bps": 867.0,
                "structural_pair_recommended_notional": 25.0,
                "structural_pair_recommended_edge_bps": 867.0,
                "structural_pair_composition_mode": "pair",
                "structural_pair_composition_leg_count": 2,
                "structural_pair_composition_market_ids": ["m-rich", "m-cheap"],
                "structural_pair_search_leg_count": 3,
                "structural_pair_search_market_ids": ["m-cheap", "m-rich", "m-thin"],
                "structural_pair_excluded_market_ids": ["m-thin"],
                "structural_pair_selection_reason": "admissible_sub_basket",
                "structural_pair_admissible_combination_count": 3,
                "structural_pair_comparison_mode": "selected_subset_vs_full_bundle",
                "structural_pair_comparison_reference_market_ids": ["m-cheap", "m-rich", "m-thin"],
                "structural_pair_comparison_reference_leg_count": 3,
                "structural_pair_comparison_reference_partial_fill_status": "clipped",
                "structural_pair_comparison_reference_viability_status": "thin",
                "structural_pair_comparison_reference_score": 0.267,
                "structural_pair_comparison_reference_recommended_notional": 4.0,
                "structural_pair_comparison_reference_recommended_edge_bps": 1334.0,
                "structural_pair_comparison_score_delta": 0.612,
                "structural_pair_comparison_recommended_notional_delta": 21.0,
                "structural_pair_comparison_recommended_edge_bps_delta": -467.0,
                "structural_pair_comparison_degraded_market_ids": ["m-thin"],
                "structural_pair_comparison_reasons": [
                    "selected_subset_preserves_notional",
                    "selected_subset_improves_viability",
                    "full_bundle_partial_fill_worse",
                ],
                "structural_pair_comparison_reference_stress_leg_market_ids": ["m-thin"],
                "structural_pair_comparison_reference_stress_driver_reasons": ["capacity_clipped"],
                "structural_pair_depth_asymmetry_ratio": 1.0,
                "structural_pair_resize_driver": "none",
                "structural_pair_resize_driver_market_ids": [],
                "structural_pair_stress_leg_market_ids": [],
                "structural_pair_stress_driver_reasons": [],
                "structural_pair_viability_status": "viable",
                "structural_pair_viability_reasons": [],
                "structural_leg_fill_assumptions": [
                    {
                        "market_id": "m-rich",
                        "action": "sell",
                        "reference_price": 0.63,
                        "assumed_fill_price": 0.629383,
                        "effective_spread_bps": 6.0,
                        "target_notional": 25.0,
                        "available_depth_notional": 95.0,
                        "depth_utilization": 0.263,
                        "depth_penalty_bps": 1.0,
                        "filled_notional": 25.0,
                        "unfilled_notional": 0.0,
                        "levels_consumed": 1,
                        "half_spread_bps": 6.0,
                        "slippage_bps": 3.8,
                    },
                    {
                        "market_id": "m-cheap",
                        "action": "buy",
                        "reference_price": 0.54,
                        "assumed_fill_price": 0.540459,
                        "effective_spread_bps": 4.5,
                        "target_notional": 25.0,
                        "available_depth_notional": 80.0,
                        "depth_utilization": 0.312,
                        "depth_penalty_bps": 0.5,
                        "filled_notional": 25.0,
                        "unfilled_notional": 0.0,
                        "levels_consumed": 1,
                        "half_spread_bps": 4.5,
                        "slippage_bps": 4.0,
                    },
                ],
                "structural_pair_fill_confidence": 0.694,
                "structural_pair_simulated_edge_bps": 889.24,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=82,
        enable_live=False,
        kill_switch=True,
        promote_threshold=0.65,
        monitor_threshold=0.5,
    )

    summary = run_single_cycle(config)

    assert summary["structural_trade_template_counts"] == {"sell_rich_buy_cheap": 1}
    assert summary["structural_pair_candidates"] == 1
    assert summary["structural_pair_viability_counts"] == {"viable": 1}
    assert summary["structural_pair_partial_fill_status_counts"] == {"full": 1}
    assert summary["structural_pair_composition_mode_counts"] == {"pair": 1}
    assert summary["structural_pair_selection_reason_counts"] == {"admissible_sub_basket": 1}
    assert summary["structural_pair_comparison_mode_counts"] == {"selected_subset_vs_full_bundle": 1}
    assert summary["structural_pair_stress_driver_reason_counts"] == {}
    assert summary["structural_pair_comparison_reason_counts"] == {
        "full_bundle_partial_fill_worse": 1,
        "selected_subset_improves_viability": 1,
        "selected_subset_preserves_notional": 1,
    }
    assert summary["structural_pair_comparison_degraded_market_counts"] == {"m-thin": 1}
    assert summary["structural_pair_comparison_reference_stress_driver_reason_counts"] == {"capacity_clipped": 1}
    assert summary["structural_opportunity_top_candidates"] == [
        {
            "row_id": "structural_exact_equivalent_monitor:m-rich",
            "market_id": "m-rich",
            "family": "structural_exact_equivalent_monitor",
            "score": 0.879,
            "gap_bps": 900.0,
            "rank": 1,
            "case": "equivalent_price_gap",
            "peer_market_ids": ["m-cheap"],
            "template": "sell_rich_buy_cheap",
            "anchor_market_ids": ["m-rich", "m-cheap"],
            "net_edge_bps": 879.0,
            "pair_id": "structural_pair:sell_rich_buy_cheap:m-cheap:m-rich",
            "leg_plan": [
                {"market_id": "m-rich", "action": "sell", "role": "primary"},
                {"market_id": "m-cheap", "action": "buy", "role": "hedge"},
            ],
            "pair_notional_hint": 2.0,
            "pair_cost_floor_bps": 21.0,
            "pair_displayed_edge_bps": 900.0,
            "pair_effective_spread_bps": 10.5,
            "pair_slippage_reserve_bps": 7.6,
            "pair_fee_floor_bps": 12.0,
            "pair_target_notional": 25.0,
            "pair_executable_notional": 25.0,
            "pair_unfilled_notional": 0.0,
            "pair_fill_ratio": 1.0,
            "pair_partial_fill_status": "full",
            "pair_capacity_bottleneck_market_ids": [],
            "pair_depth_capacity_notional": 80.0,
            "pair_depth_utilization": 0.312,
            "pair_executable_edge_bps": 867.0,
            "pair_recommended_notional": 25.0,
            "pair_recommended_edge_bps": 867.0,
            "pair_composition_mode": "pair",
            "pair_composition_leg_count": 2,
            "pair_composition_market_ids": ["m-rich", "m-cheap"],
            "pair_search_leg_count": 3,
            "pair_search_market_ids": ["m-cheap", "m-rich", "m-thin"],
            "pair_excluded_market_ids": ["m-thin"],
            "pair_selection_reason": "admissible_sub_basket",
            "pair_admissible_combination_count": 3,
            "pair_comparison_mode": "selected_subset_vs_full_bundle",
            "pair_comparison_reference_market_ids": ["m-cheap", "m-rich", "m-thin"],
            "pair_comparison_reference_leg_count": 3,
            "pair_comparison_reference_partial_fill_status": "clipped",
            "pair_comparison_reference_viability_status": "thin",
            "pair_comparison_reference_score": 0.267,
            "pair_comparison_reference_recommended_notional": 4.0,
            "pair_comparison_reference_recommended_edge_bps": 1334.0,
            "pair_comparison_score_delta": 0.612,
            "pair_comparison_recommended_notional_delta": 21.0,
            "pair_comparison_recommended_edge_bps_delta": -467.0,
            "pair_comparison_degraded_market_ids": ["m-thin"],
            "pair_comparison_reasons": [
                "selected_subset_preserves_notional",
                "selected_subset_improves_viability",
                "full_bundle_partial_fill_worse",
            ],
            "pair_comparison_reference_stress_leg_market_ids": ["m-thin"],
            "pair_comparison_reference_stress_driver_reasons": ["capacity_clipped"],
            "pair_depth_asymmetry_ratio": 1.0,
            "pair_resize_driver": "none",
            "pair_resize_driver_market_ids": [],
            "pair_stress_leg_market_ids": [],
            "pair_stress_driver_reasons": [],
            "pair_viability_status": "viable",
            "pair_viability_reasons": [],
            "simulated_edge_bps": 889.24,
            "fill_confidence": 0.694,
            "leg_fill_assumptions": [
                {
                    "market_id": "m-rich",
                    "action": "sell",
                    "reference_price": 0.63,
                    "assumed_fill_price": 0.629383,
                    "effective_spread_bps": 6.0,
                    "target_notional": 25.0,
                    "available_depth_notional": 95.0,
                    "depth_utilization": 0.263,
                    "depth_penalty_bps": 1.0,
                    "filled_notional": 25.0,
                    "unfilled_notional": 0.0,
                    "levels_consumed": 1,
                    "half_spread_bps": 6.0,
                    "slippage_bps": 3.8,
                },
                {
                    "market_id": "m-cheap",
                    "action": "buy",
                    "reference_price": 0.54,
                    "assumed_fill_price": 0.540459,
                    "effective_spread_bps": 4.5,
                    "target_notional": 25.0,
                    "available_depth_notional": 80.0,
                    "depth_utilization": 0.312,
                    "depth_penalty_bps": 0.5,
                    "filled_notional": 25.0,
                    "unfilled_notional": 0.0,
                    "levels_consumed": 1,
                    "half_spread_bps": 4.5,
                    "slippage_bps": 4.0,
                },
            ],
        }
    ]


def test_shadow_pnl_summary_reports_execution_adjustment_costs() -> None:
    observations = [
        replace(
            _shadow_obs(
                family="execution_adjusted",
                candidate_key="buy-partial",
                net_pnl=None,
                entry_edge_bps=10.0,
                requested_notional=5.0,
                executable_notional=2.0,
                spread_slippage_bps=85.0,
            ),
            fee_notional=0.004,
            blocked_reasons=("partial_fill", "orderbook_walk_fill"),
        ),
        ShadowTradeObservation(
            cycle_id=1,
            candidate_key="blocked",
            market_id="market-blocked",
            token_id="token-blocked",
            family="execution_adjusted",
            trade_side="buy",
            observation_status="blocked",
            entry_price=None,
            simulated_fill_price=None,
            requested_notional=1.0,
            executable_notional=0.0,
            fee_notional=0.0,
            spread_slippage_bps=0.0,
            executable_edge_bps=0.0,
            net_entry_edge_bps=0.0,
            blocked_reasons=("missing_book",),
        ),
    ]

    summary = _build_shadow_pnl_summary(observations)

    assert summary["shadow_pnl_total_requested_notional"] == 6.0
    assert summary["shadow_pnl_total_executable_notional"] == 2.0
    assert summary["shadow_pnl_total_fee_notional"] == 0.004
    assert summary["shadow_pnl_mean_spread_slippage_bps"] == 85.0
    assert summary["shadow_pnl_fill_adjustment_reason_counts"] == {"orderbook_walk_fill": 1, "partial_fill": 1}
    assert summary["shadow_pnl_blocked_reason_counts"] == {"missing_book": 1}
    assert summary["shadow_pnl_by_family"]["execution_adjusted"]["total_fee_notional"] == 0.004
    assert summary["shadow_pnl_by_family"]["execution_adjusted"]["mean_spread_slippage_bps"] == 85.0


def test_shadow_execution_replay_summary_is_advisory_only() -> None:
    observations = [
        ShadowTradeObservation(
            cycle_id=1,
            candidate_key="full",
            market_id="market-full",
            token_id="token-full",
            family="execution_adjusted",
            trade_side="buy",
            observation_status="observed",
            entry_price=0.42,
            simulated_fill_price=0.42,
            requested_notional=5.0,
            executable_notional=5.0,
            fee_notional=0.0,
            spread_slippage_bps=0.0,
            executable_edge_bps=0.0,
            net_entry_edge_bps=0.0,
            blocked_reasons=(),
            book_ts="100",
            ask_book_levels="[[0.43, 20.0]]",
            entry_ts=120.0,
        ),
        ShadowTradeObservation(
            cycle_id=1,
            candidate_key="missing-quote",
            market_id="market-missing-quote",
            token_id="token-missing-quote",
            family="execution_adjusted",
            trade_side="buy",
            observation_status="observed",
            entry_price=0.42,
            simulated_fill_price=0.42,
            requested_notional=5.0,
            executable_notional=5.0,
            fee_notional=0.0,
            spread_slippage_bps=0.0,
            executable_edge_bps=0.0,
            net_entry_edge_bps=0.0,
            blocked_reasons=(),
            book_ts="",
            ask_book_levels="[[0.43, 20.0]]",
            entry_ts=120.0,
        ),
    ]

    summary = _build_shadow_execution_replay_summary(observations)

    assert summary["execution_replay_advisory_only"] is True
    assert summary["execution_replay_not_for_runtime_policy"] is True
    assert summary["execution_replay_total_count"] == 2
    assert summary["execution_replay_fill_qualified_count"] == 1
    assert summary["execution_replay_markout_eligible_count"] == 1
    assert summary["execution_replay_blocked_count"] == 1
    assert summary["execution_replay_quote_age_missing_count"] == 1
    assert summary["execution_replay_reason_counts"] == {"quote_age_missing": 1}


def test_run_single_cycle_persists_shadow_trade_observations_and_summary_fields(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "shadow-observed:m-shadow-1",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-shadow-1",
                "token_id": "tok-shadow-1",
                "trade_side": "buy",
                "reference_price": 0.42,
                "signal_strength": 1.0,
                "liquidity_score": 0.8,
                "structural_pair_executable_edge_bps": 125.0,
                "structural_pair_recommended_notional": 1.25,
                "rule": [],
            },
            {
                "id": "shadow-blocked:m-shadow-2",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-shadow-2",
                "token_id": "",
                "trade_side": "",
                "reference_price": 0.51,
                "signal_strength": 1.0,
                "liquidity_score": 0.8,
                "monitor_only": True,
                "structural_pair_recommended_notional": 0.75,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=77,
        enable_live=False,
        kill_switch=True,
        allowed_markets=("m-shadow-1", "m-shadow-2"),
    )

    summary = run_single_cycle(config)

    assert summary["executions_submitted"] == 0
    assert summary["shadow_pnl_observation_count"] == 2
    assert summary["shadow_pnl_trade_candidate_count"] == 1
    assert summary["shadow_pnl_blocked_count"] == 1
    assert summary["shadow_pnl_blocked_reason_counts"] == {"missing_token_id": 1, "missing_trade_side": 1}
    assert summary["shadow_pnl_total_requested_notional"] == 2.0
    assert summary["shadow_pnl_total_executable_notional"] == 1.25
    assert summary["shadow_pnl_mean_executable_edge_bps"] == 125.0
    assert summary["shadow_pnl_total_fee_notional"] == 0.0
    assert summary["shadow_pnl_mean_spread_slippage_bps"] == 18.0
    assert summary["shadow_pnl_fill_adjustment_reason_counts"] == {}
    assert summary["shadow_pnl_mean_net_entry_edge_bps"] == 107.0
    assert summary["shadow_pnl_by_family"] == {
        "spread_dislocation_mean_reversion": {
            "observation_count": 2,
            "trade_candidate_count": 1,
            "blocked_count": 1,
            "requested_notional": 2.0,
            "executable_notional": 1.25,
            "total_fee_notional": 0.0,
            "mean_spread_slippage_bps": 18.0,
            "mean_net_entry_edge_bps": 107.0,
        }
    }

    storage = JsonlStorage(root_dir=config.storage_dir)
    observations = storage.list_shadow_trade_observations(cycle_id=77)
    assert len(observations) == 2
    assert observations[0].observation_status == "observed"
    assert observations[0].executable_edge_bps == 125.0
    assert observations[1].observation_status == "blocked"
    assert observations[1].blocked_reasons == ("missing_token_id", "missing_trade_side")

    artifact_payload = json.loads((config.artifacts_dir / "cycle-77.json").read_text(encoding="utf-8"))
    assert artifact_payload["shadow_pnl_observation_count"] == summary["shadow_pnl_observation_count"]
    assert artifact_payload["shadow_pnl_blocked_reason_counts"] == summary["shadow_pnl_blocked_reason_counts"]
    assert artifact_payload["shadow_pnl_by_family"] == summary["shadow_pnl_by_family"]

    replay_artifact_path = config.artifacts_dir / "shadow-execution-replay-cycle-77.json"
    assert replay_artifact_path.exists()
    replay_artifact_payload = json.loads(replay_artifact_path.read_text(encoding="utf-8"))
    assert replay_artifact_payload["schema_version"] == 1
    assert replay_artifact_payload["advisory_only"] is True
    assert replay_artifact_payload["not_for_runtime_policy"] is True
    assert replay_artifact_payload["execution_replay_version"] == 1
    assert replay_artifact_payload["row_count"] == summary["shadow_execution_replay_artifact_row_count"]
    assert summary["shadow_execution_replay_artifact_available"] is True
    assert summary["shadow_execution_replay_artifact_path"] == "shadow-execution-replay-cycle-77.json"
    assert summary["shadow_execution_replay_artifact_row_count"] == len(replay_artifact_payload["rows"])
    assert summary["shadow_execution_replay_artifact_schema_version"] == 1
    assert summary["shadow_execution_replay_artifact_schema_valid"] is True
    assert replay_artifact_payload["summary"]["execution_replay_total_count"] == summary["execution_replay_total_count"]


def test_run_single_cycle_upserts_prior_shadow_markouts_from_later_scan_prices(tmp_path, monkeypatch) -> None:
    current_ts = {"value": 1_776_000_000.0}
    current_reference_price = {"value": 0.50}

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "shadow-markout:m-shadow",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-shadow",
                "token_id": "tok-shadow",
                "trade_side": "buy",
                "reference_price": current_reference_price["value"],
                "signal_strength": 1.0,
                "liquidity_score": 0.8,
                "volume": 10_000,
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        row = scan_rows[0]
        return (
            Hypothesis(
                hypothesis_id=str(row["id"]),
                title="shadow markout",
                rationale="exercise prior shadow markout enrichment",
                confidence=0.9,
                metadata={
                    "market_id": str(row["market_id"]),
                    "token_id": str(row["token_id"]),
                    "family": str(row["family"]),
                    "trade_side": str(row["trade_side"]),
                    "reference_price": str(row["reference_price"]),
                    "signal_strength": str(row["signal_strength"]),
                    "liquidity_score": str(row["liquidity_score"]),
                    "volume": str(row["volume"]),
                    "decision_ts": str(current_ts["value"]),
                    "order_notional": "2",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle._utc_now",
        lambda: dt.datetime.fromtimestamp(current_ts["value"], tz=dt.timezone.utc),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=1,
        enable_live=False,
        kill_switch=True,
        allowed_markets=("m-shadow",),
    )

    first_summary = run_single_cycle(config)

    storage = JsonlStorage(root_dir=config.storage_dir)
    first_cycle_rows = storage.list_shadow_trade_observations(cycle_id=1)
    assert first_summary["shadow_pnl_observation_count"] == 1
    assert first_summary["shadow_markout_price_observation_count"] == 1
    assert first_summary["shadow_markout_prior_observation_count"] == 0
    assert first_summary["shadow_markout_enriched_prior_observation_count"] == 0
    assert first_summary["shadow_markout_enriched_prior_observed_markout_count"] == 0
    assert first_summary["shadow_markout_enriched_prior_observed_by_horizon"] == {}
    assert len(first_cycle_rows) == 1
    assert first_cycle_rows[0].entry_ts == pytest.approx(current_ts["value"])
    assert first_cycle_rows[0].entry_price == pytest.approx(0.50)
    assert dict(first_cycle_rows[0].markout_status_by_horizon) == {}

    current_ts["value"] += 300.0
    current_reference_price["value"] = 0.55
    second_summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=config.storage_dir,
            artifacts_dir=config.artifacts_dir,
            cycle_id=2,
            enable_live=False,
            kill_switch=True,
            allowed_markets=("m-shadow",),
        )
    )

    cycle_one_rows = storage.list_shadow_trade_observations(cycle_id=1)
    enriched = next(row for row in cycle_one_rows if dict(row.markout_status_by_horizon).get("5m") == "observed")
    assert len(cycle_one_rows) == 1
    assert enriched.entry_price == pytest.approx(0.50)
    assert enriched.markout_5m_bps == pytest.approx(1000.0)
    assert dict(enriched.markout_status_by_horizon) == {
        "5m": "observed",
        "15m": "pending",
        "30m": "pending",
        "1h": "pending",
        "2h": "pending",
        "4h": "pending",
        "24h": "pending",
    }
    assert enriched.markout_15m_bps is None
    assert enriched.markout_30m_bps is None
    assert enriched.markout_1h_bps is None
    assert enriched.markout_2h_bps is None
    assert enriched.markout_4h_bps is None
    assert enriched.markout_24h_bps is None
    assert second_summary["shadow_pnl_observation_count"] == 1
    assert second_summary["shadow_pnl_trade_candidate_count"] == 1
    assert second_summary["shadow_markout_price_observation_count"] == 1
    assert second_summary["shadow_markout_prior_observation_count"] == 1
    assert second_summary["shadow_markout_enriched_prior_observation_count"] == 1
    assert second_summary["shadow_markout_enriched_prior_observed_markout_count"] == 1
    assert second_summary["shadow_markout_enriched_prior_observed_by_horizon"] == {"5m": 1}
    assert second_summary["shadow_markout_enriched_prior_status_counts_by_horizon"] == {
        "5m": {"observed": 1},
        "15m": {"pending": 1},
        "30m": {"pending": 1},
        "1h": {"pending": 1},
        "2h": {"pending": 1},
        "4h": {"pending": 1},
        "24h": {"pending": 1},
    }

    second_artifact_payload = json.loads((config.artifacts_dir / "cycle-2.json").read_text(encoding="utf-8"))
    assert second_artifact_payload["shadow_markout_enriched_prior_observed_by_horizon"] == {"5m": 1}

    current_ts["value"] += 301.0
    current_reference_price["value"] = 0.60
    run_single_cycle(
        CycleRunnerConfig(
            storage_dir=config.storage_dir,
            artifacts_dir=config.artifacts_dir,
            cycle_id=3,
            enable_live=False,
            kill_switch=True,
            allowed_markets=("m-shadow",),
        )
    )

    cycle_one_rows_after_late_price = storage.list_shadow_trade_observations(cycle_id=1)
    assert len(cycle_one_rows_after_late_price) == 1
    assert sum(
        1
        for row in cycle_one_rows_after_late_price
        if dict(row.markout_status_by_horizon).get("5m") == "observed"
    ) == 1
    assert all(dict(row.markout_status_by_horizon).get("5m") != "stale" for row in cycle_one_rows_after_late_price)


def test_run_single_cycle_does_not_mark_out_prior_shadow_row_for_different_token(tmp_path, monkeypatch) -> None:
    current_ts = {"value": 1_776_000_000.0}
    current_token = {"value": "tok-original"}

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": f"shadow-markout:{current_token['value']}",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-shared",
                "token_id": current_token["value"],
                "trade_side": "buy",
                "reference_price": 0.55,
                "signal_strength": 1.0,
                "liquidity_score": 0.8,
                "volume": 10_000,
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        row = scan_rows[0]
        return (
            Hypothesis(
                hypothesis_id=str(row["id"]),
                title="shadow token match",
                rationale="exercise token-scoped markout enrichment",
                confidence=0.9,
                metadata={
                    "market_id": str(row["market_id"]),
                    "token_id": str(row["token_id"]),
                    "family": str(row["family"]),
                    "trade_side": str(row["trade_side"]),
                    "reference_price": str(row["reference_price"]),
                    "signal_strength": str(row["signal_strength"]),
                    "liquidity_score": str(row["liquidity_score"]),
                    "volume": str(row["volume"]),
                    "decision_ts": str(current_ts["value"]),
                    "order_notional": "2",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle._utc_now",
        lambda: dt.datetime.fromtimestamp(current_ts["value"], tz=dt.timezone.utc),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=1,
        enable_live=False,
        kill_switch=True,
        allowed_markets=("m-shared",),
    )

    run_single_cycle(config)

    current_ts["value"] += 300.0
    current_token["value"] = "tok-other"
    run_single_cycle(
        CycleRunnerConfig(
            storage_dir=config.storage_dir,
            artifacts_dir=config.artifacts_dir,
            cycle_id=2,
            enable_live=False,
            kill_switch=True,
            allowed_markets=("m-shared",),
        )
    )

    cycle_one_rows = JsonlStorage(root_dir=config.storage_dir).list_shadow_trade_observations(cycle_id=1)
    assert len(cycle_one_rows) == 1
    assert all(row.markout_5m_bps is None for row in cycle_one_rows)
    assert all(dict(row.markout_status_by_horizon).get("5m") != "observed" for row in cycle_one_rows)


def test_run_single_cycle_skips_non_finite_shadow_markout_enrichment(tmp_path, monkeypatch) -> None:
    current_ts = {"value": 1_776_000_000.0}
    current_reference_price = {"value": 5e-324}

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "shadow-markout:tiny-entry",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-tiny-entry",
                "token_id": "tok-tiny-entry",
                "trade_side": "buy",
                "reference_price": current_reference_price["value"],
                "signal_strength": 1.0,
                "liquidity_score": 0.8,
                "volume": 10_000,
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        row = scan_rows[0]
        return (
            Hypothesis(
                hypothesis_id=str(row["id"]),
                title="shadow finite markout",
                rationale="avoid non-finite markout enrichment",
                confidence=0.9,
                metadata={
                    "market_id": str(row["market_id"]),
                    "token_id": str(row["token_id"]),
                    "family": str(row["family"]),
                    "trade_side": str(row["trade_side"]),
                    "reference_price": str(row["reference_price"]),
                    "signal_strength": str(row["signal_strength"]),
                    "liquidity_score": str(row["liquidity_score"]),
                    "volume": str(row["volume"]),
                    "decision_ts": str(current_ts["value"]),
                    "order_notional": "2",
                },
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr(
        "src.run_cycle._utc_now",
        lambda: dt.datetime.fromtimestamp(current_ts["value"], tz=dt.timezone.utc),
    )

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=1,
        enable_live=False,
        kill_switch=True,
        allowed_markets=("m-tiny-entry",),
    )

    run_single_cycle(config)

    current_ts["value"] += 300.0
    current_reference_price["value"] = 0.55
    run_single_cycle(
        CycleRunnerConfig(
            storage_dir=config.storage_dir,
            artifacts_dir=config.artifacts_dir,
            cycle_id=2,
            enable_live=False,
            kill_switch=True,
            allowed_markets=("m-tiny-entry",),
        )
    )

    cycle_one_rows = JsonlStorage(root_dir=config.storage_dir).list_shadow_trade_observations(cycle_id=1)
    assert len(cycle_one_rows) == 1
    assert cycle_one_rows[0].markout_5m_bps is None
    assert dict(cycle_one_rows[0].markout_status_by_horizon).get("5m") != "observed"



def test_run_single_cycle_keeps_hyperliquid_observe_disabled_by_default(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    def _raise_if_hyperliquid_ingested(*args, **kwargs):
        raise AssertionError("Hyperliquid observe ingest must stay disabled by default")

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", _raise_if_hyperliquid_ingested, raising=False)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=83,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_observe_enabled"] is False
    assert summary["hyperliquid_observe_advisory_only"] is True
    assert summary["hyperliquid_observe_not_for_runtime_policy"] is True
    assert summary["hyperliquid_observe_rows"] == 0
    assert summary["hyperliquid_observe_executable_evidence_rows"] == 0
    assert summary["hyperliquid_observe_artifact_path"] is None
    assert not (config.artifacts_dir / "hyperliquid-observe-cycle-83.json").exists()


def test_run_single_cycle_writes_hyperliquid_observe_summary_and_artifact_when_enabled(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=42,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=[{"px": "0.497", "sz": "100"}],
        asks=[{"px": "0.503", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[
            HyperliquidOutcomeRow(
                contract_key=key,
                book=book,
                executable_evidence=True,
            )
        ],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_outcomes_parse_success=1,
        hyperliquid_all_mids_reference_key_count=3,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=84,
        enable_live=False,
        kill_switch=True,
        hyperliquid_observe_enabled=True,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_observe_enabled"] is True
    assert summary["hyperliquid_observe_advisory_only"] is True
    assert summary["hyperliquid_observe_not_for_runtime_policy"] is True
    assert summary["hyperliquid_observe_rows"] == 1
    assert summary["hyperliquid_observe_executable_evidence_rows"] == 1
    assert summary["hyperliquid_outcomes_seen"] == 1
    assert summary["hyperliquid_outcomes_parse_success"] == 1
    assert summary["hyperliquid_all_mids_reference_key_count"] == 3
    assert summary["hyperliquid_books_valid"] == 1
    assert summary["hyperliquid_books_one_sided"] == 0
    assert summary["hyperliquid_books_crossed"] == 0
    assert summary["hyperliquid_books_stale"] == 0
    assert summary["hyperliquid_book_block_reason_counts"] == {}
    assert summary["hyperliquid_degraded"] is False
    assert summary["hyperliquid_endpoint_error_counts"] == {}
    assert summary["hyperliquid_schema_miss_counts"] == {}
    assert summary["hyperliquid_observe_artifact_path"] == "hyperliquid-observe-cycle-84.json"

    artifact_payload = json.loads((config.artifacts_dir / "hyperliquid-observe-cycle-84.json").read_text(encoding="utf-8"))
    assert artifact_payload["advisory_only"] is True
    assert artifact_payload["not_for_runtime_policy"] is True
    assert artifact_payload["all_mids_executable_evidence"] is False
    assert artifact_payload["all_mids_reference_only"] is True
    assert artifact_payload["all_mids_reference_key_count"] == 3
    assert artifact_payload["outcome_meta_total"] == 1
    assert artifact_payload["outcome_meta_parseable_count"] == 1
    assert artifact_payload["outcome_meta_unparseable_count"] == 0
    assert artifact_payload["observe_scope"] == "outcomeMeta_parseable_binary_only"
    assert artifact_payload["low_row_count_explanation"] == "rows_count_parseable_binary_outcomes_times_sides_not_venue_market_size"
    assert artifact_payload["book_block_reason_counts"] == {}
    assert artifact_payload["hyperliquid_books_crossed"] == 0
    assert artifact_payload["hyperliquid_books_stale"] == 0
    assert artifact_payload["rows"] == [
        {
            "venue": "hyperliquid",
            "venue_market_id": "42",
            "venue_token_id": "+420",
            "asset_id": "100000420",
            "normalized_event_id": "hyperliquid:HYPE:20260310-1100:34.5:3m",
            "side": "side_0",
            "underlying": "HYPE",
            "expiry_ts_utc": 1773133200,
            "target_price": 34.5,
            "settlement_source": "hyperliquid_outcome_meta",
            "contract_class": "priceBinary",
            "executable_evidence": True,
            "block_reason": None,
            "book": {
                "best_bid": 0.497,
                "best_ask": 0.503,
                "mid_executable": 0.5,
                "spread_bps": pytest.approx(120.0),
                "depth_notional_1pct": pytest.approx(49.7),
                "snapshot_ts_ms": 1773133100000,
                "is_two_sided": True,
                "signal_block_reason": None,
            },
        }
    ]

    cycle_payload = json.loads((config.artifacts_dir / "cycle-84.json").read_text(encoding="utf-8"))
    assert cycle_payload["hyperliquid_observe_rows"] == 1
    assert cycle_payload["hyperliquid_observe_artifact_path"] == "hyperliquid-observe-cycle-84.json"



def test_run_single_cycle_writes_advisory_hyperliquid_probability_artifact_when_enabled(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=42,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=[{"px": "0.497", "sz": "100"}],
        asks=[{"px": "0.503", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=key, book=book, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=841,
        enable_live=False,
        kill_switch=True,
        hyperliquid_observe_enabled=True,
        hyperliquid_probability_enabled=True,
        hyperliquid_probability_spot_price=35.0,
        hyperliquid_probability_annualized_volatility=0.80,
        hyperliquid_probability_now_ts_utc=1773046800.0,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_probability_artifact_path"] == "hyperliquid-probability-cycle-841.json"
    assert summary["hyperliquid_probability_advisory_only"] is True
    assert summary["hyperliquid_probability_not_for_runtime_policy"] is True
    assert summary["hyperliquid_probability_available_count"] == 1
    assert summary["hyperliquid_probability_unavailable_count"] == 0
    assert summary["hyperliquid_probability_provenance_ready_count"] == 1
    assert summary["hyperliquid_probability_runtime_policy_probability_bridge_enabled"] is False
    assert summary["hyperliquid_probability_input_source_counts"] == {
        "annualized_volatility_source:explicit_input": 1,
        "now_ts_utc_source:explicit_input": 1,
        "spot_price_source:explicit_input": 1,
    }
    assert summary["hyperliquid_probability_generates_signals"] is False

    payload = json.loads((config.artifacts_dir / "hyperliquid-probability-cycle-841.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "hyperliquid_probability_artifact_v1"
    assert payload["advisory_only"] is True
    assert payload["compare_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["generates_signals"] is False
    assert payload["all_mids_executable_evidence"] is False
    assert payload["available_count"] == 1
    assert payload["unavailable_count"] == 0
    assert payload["rows"][0]["venue"] == "hyperliquid"
    assert payload["rows"][0]["asset_id"] == "100000420"
    assert payload["rows"][0]["probability_diagnostic"]["schema"] == "hyperliquid_binary_price_probability_v1"
    assert payload["rows"][0]["probability_diagnostic"]["status"] == "available"
    assert payload["rows"][0]["probability_diagnostic"]["forecast_probability"] is not None

    cycle_payload = json.loads((config.artifacts_dir / "cycle-841.json").read_text(encoding="utf-8"))
    assert cycle_payload["hyperliquid_probability_artifact_path"] == "hyperliquid-probability-cycle-841.json"
    assert cycle_payload["hyperliquid_probability_available_count"] == 1


def test_hyperliquid_probability_summary_defaults_clock_to_cycle_started_at(tmp_path, monkeypatch) -> None:
    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=42,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=key, book=None, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )
    monkeypatch.setattr(run_cycle_module, "_utc_now", lambda: dt.datetime.fromtimestamp(1773046800.0, tz=dt.timezone.utc))
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        hyperliquid_probability_enabled=True,
        hyperliquid_probability_spot_price={"HYPE": 35.0},
        hyperliquid_probability_spot_price_source={"HYPE": "oracle_snapshot:hype"},
        hyperliquid_probability_annualized_volatility={"HYPE": 0.8},
        hyperliquid_probability_annualized_volatility_source={"HYPE": "realized_volatility:hype:7d"},
    )

    summary = _build_hyperliquid_probability_summary(config, cycle_id=843, report=report)

    assert summary["hyperliquid_probability_available_count"] == 1
    assert summary["hyperliquid_probability_provenance_ready_count"] == 1
    assert summary["hyperliquid_probability_input_source_counts"] == {
        "annualized_volatility_source:realized_volatility:hype:7d": 1,
        "now_ts_utc_source:cycle_started_at": 1,
        "spot_price_source:oracle_snapshot:hype": 1,
    }
    payload = json.loads((config.artifacts_dir / "hyperliquid-probability-cycle-843.json").read_text(encoding="utf-8"))
    assert payload["rows"][0]["probability_input_provenance"]["now_ts_utc_source"] == "cycle_started_at"


def test_load_config_from_env_parses_hyperliquid_probability_maps_and_sources(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE", '{"hype": 35.0, "btc": 100000}')
    monkeypatch.setenv("AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE", '{"hype": "oracle_snapshot:hype"}')
    monkeypatch.setenv("AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY", '{"hype": 0.8}')
    monkeypatch.setenv(
        "AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE",
        '{"hype": "realized_volatility:hype:7d"}',
    )

    config = load_config_from_env()

    assert config.hyperliquid_probability_spot_price == {"HYPE": 35.0, "BTC": 100000.0}
    assert config.hyperliquid_probability_spot_price_source == {"HYPE": "oracle_snapshot:hype"}
    assert config.hyperliquid_probability_annualized_volatility == {"HYPE": 0.8}
    assert config.hyperliquid_probability_annualized_volatility_source == {"HYPE": "realized_volatility:hype:7d"}


def test_run_single_cycle_keeps_hyperliquid_probability_disabled_by_default(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=842,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_probability_enabled"] is False
    assert summary["hyperliquid_probability_artifact_path"] is None
    assert summary["hyperliquid_probability_advisory_only"] is True
    assert summary["hyperliquid_probability_not_for_runtime_policy"] is True
    assert summary["hyperliquid_probability_generates_signals"] is False
    assert not (config.artifacts_dir / "hyperliquid-probability-cycle-842.json").exists()


def test_run_single_cycle_writes_advisory_hyperliquid_probability_comparison_artifact_when_enabled(
    tmp_path, monkeypatch
) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=42,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=[{"px": "0.49", "sz": "100"}],
        asks=[{"px": "0.51", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=key, book=book, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=843,
        enable_live=False,
        kill_switch=True,
        hyperliquid_observe_enabled=True,
        hyperliquid_probability_enabled=True,
        hyperliquid_probability_comparison_enabled=True,
        hyperliquid_probability_spot_price=35.0,
        hyperliquid_probability_annualized_volatility=0.80,
        hyperliquid_probability_now_ts_utc=1773046800.0,
        hyperliquid_probability_comparison_uncertainty_margin_bps=10_000.0,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_probability_comparison_enabled"] is True
    assert (
        summary["hyperliquid_probability_comparison_artifact_path"]
        == "hyperliquid-probability-comparison-cycle-843.json"
    )
    assert summary["hyperliquid_probability_comparison_advisory_only"] is True
    assert summary["hyperliquid_probability_comparison_compare_only"] is True
    assert summary["hyperliquid_probability_comparison_not_for_runtime_policy"] is True
    assert summary["hyperliquid_probability_comparison_generates_signals"] is False
    assert summary["hyperliquid_probability_comparison_available_count"] == 1
    assert summary["hyperliquid_probability_comparison_unavailable_count"] == 0
    assert summary["hyperliquid_probability_comparison_uncertainty_margin_bps"] == 10_000.0
    assert summary["hyperliquid_probability_comparison_positive_after_cost_count"] == 0

    payload = json.loads(
        (config.artifacts_dir / "hyperliquid-probability-comparison-cycle-843.json").read_text(encoding="utf-8")
    )
    assert payload["schema"] == "hyperliquid_probability_market_comparison_v1"
    assert payload["advisory_only"] is True
    assert payload["compare_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["generates_signals"] is False
    assert payload["all_mids_executable_evidence"] is False
    assert payload["available_count"] == 1
    assert payload["uncertainty_margin_bps"] == 10_000.0
    assert payload["positive_after_cost_count"] == 0
    assert payload["rows"][0]["status"] == "available"
    assert payload["rows"][0]["market_mid_probability"] == 0.5
    assert payload["rows"][0]["price_source"] == "best_bid_ask_depth"
    assert payload["rows"][0]["uncertainty_margin_bps"] == 10_000.0
    assert payload["rows"][0]["positive_after_cost"] is False

    cycle_payload = json.loads((config.artifacts_dir / "cycle-843.json").read_text(encoding="utf-8"))
    assert (
        cycle_payload["hyperliquid_probability_comparison_artifact_path"]
        == "hyperliquid-probability-comparison-cycle-843.json"
    )
    assert cycle_payload["hyperliquid_probability_comparison_available_count"] == 1
    assert cycle_payload["hyperliquid_probability_comparison_uncertainty_margin_bps"] == 10_000.0
    assert cycle_payload["hyperliquid_probability_comparison_positive_after_cost_count"] == 0


def test_run_single_cycle_keeps_hyperliquid_probability_comparison_disabled_by_default(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=844,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_probability_comparison_enabled"] is False
    assert summary["hyperliquid_probability_comparison_artifact_path"] is None
    assert summary["hyperliquid_probability_comparison_advisory_only"] is True
    assert summary["hyperliquid_probability_comparison_not_for_runtime_policy"] is True
    assert summary["hyperliquid_probability_comparison_generates_signals"] is False
    assert not (config.artifacts_dir / "hyperliquid-probability-comparison-cycle-844.json").exists()


def test_run_single_cycle_requires_existing_probability_artifact_for_comparison(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=845,
        enable_live=False,
        kill_switch=True,
        hyperliquid_observe_enabled=True,
        hyperliquid_probability_enabled=False,
        hyperliquid_probability_comparison_enabled=True,
        hyperliquid_probability_spot_price=35.0,
        hyperliquid_probability_annualized_volatility=0.80,
        hyperliquid_probability_now_ts_utc=1773046800.0,
        hyperliquid_probability_comparison_uncertainty_margin_bps=250.0,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_probability_enabled"] is False
    assert summary["hyperliquid_probability_artifact_path"] is None
    assert summary["hyperliquid_probability_comparison_enabled"] is True
    assert summary["hyperliquid_probability_comparison_artifact_path"] is None
    assert summary["hyperliquid_probability_comparison_row_count"] == 0
    assert summary["hyperliquid_probability_comparison_available_count"] == 0
    assert summary["hyperliquid_probability_comparison_unavailable_count"] == 0
    assert summary["hyperliquid_probability_comparison_unavailable_reason_counts"] == {
        "source_probability_artifact_disabled": 1
    }
    assert summary["hyperliquid_probability_comparison_uncertainty_margin_bps"] == 250.0
    assert summary["hyperliquid_probability_comparison_generates_signals"] is False
    assert not (config.artifacts_dir / "hyperliquid-probability-cycle-845.json").exists()
    assert not (config.artifacts_dir / "hyperliquid-probability-comparison-cycle-845.json").exists()

    cycle_payload = json.loads((config.artifacts_dir / "cycle-845.json").read_text(encoding="utf-8"))
    assert cycle_payload["hyperliquid_probability_comparison_artifact_path"] is None
    assert cycle_payload["hyperliquid_probability_comparison_unavailable_reason_counts"] == {
        "source_probability_artifact_disabled": 1
    }
    assert cycle_payload["hyperliquid_probability_comparison_uncertainty_margin_bps"] == 250.0


def test_hyperliquid_probability_comparison_missing_source_summary_preserves_margin(tmp_path) -> None:
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=846,
        enable_live=False,
        kill_switch=True,
        hyperliquid_probability_enabled=True,
        hyperliquid_probability_comparison_enabled=True,
        hyperliquid_probability_comparison_uncertainty_margin_bps=175.0,
    )
    config.artifacts_dir.mkdir(parents=True)

    summary = _build_hyperliquid_probability_comparison_summary(config, cycle_id=846, report=None)

    assert summary["hyperliquid_probability_comparison_enabled"] is True
    assert summary["hyperliquid_probability_comparison_artifact_path"] is None
    assert summary["hyperliquid_probability_comparison_uncertainty_margin_bps"] == 175.0
    assert summary["hyperliquid_probability_comparison_unavailable_reason_counts"] == {
        "source_probability_artifact_missing": 1
    }
    assert not (config.artifacts_dir / "hyperliquid-probability-comparison-cycle-846.json").exists()


def test_run_single_cycle_writes_advisory_venue_evidence_artifact_from_polymarket_bundles(tmp_path, monkeypatch) -> None:
    polymarket_bundle = {
        "market": {
            "id": "pm-market-1",
            "condition_id": "cond-1",
            "question": "Will HYPE close above 34.5 on Mar 10?",
            "rules_text": "Resolves from official exchange settlement.",
            "resolution_source": "polymarket_rules",
            "end_date": "2026-03-10T11:00:00Z",
            "clob_token_ids": ["pm-yes", "pm-no"],
            "token_outcome_map": {
                "pm-yes": {"outcome": "Yes", "outcome_index": 0},
                "pm-no": {"outcome": "No", "outcome_index": 1},
            },
        },
        "token_data": {
            "pm-yes": {"book": {"bids": [{"price": "0.49", "size": "80"}], "asks": [{"price": "0.51", "size": "90"}]}},
            "pm-no": {"book": {"bids": [{"price": "0.48", "size": "70"}], "asks": []}},
        },
    }

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_ingest_bundles = [polymarket_bundle]
        return []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=85,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["venue_evidence_artifact_path"] == "venue-evidence-cycle-85.json"
    assert summary["venue_evidence_advisory_only"] is True
    assert summary["venue_evidence_not_for_runtime_policy"] is True
    assert summary["venue_evidence_all_mids_executable_evidence"] is False
    assert summary["venue_evidence_rows"] == 2
    assert summary["venue_evidence_executable_evidence_counts"] == {"polymarket": 1}
    assert summary["venue_evidence_blocked_counts"] == {"one_sided_or_empty_book": 1}

    payload = json.loads((config.artifacts_dir / "venue-evidence-cycle-85.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "venue_evidence_v1"
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["all_mids_executable_evidence"] is False
    assert payload["venue_counts"] == {"polymarket": 2}
    assert payload["executable_evidence_counts"] == {"polymarket": 1}
    assert payload["blocked_counts"] == {"one_sided_or_empty_book": 1}
    assert payload["rows"][0]["venue"] == "polymarket"
    assert payload["rows"][0]["venue_market_id"] == "pm-market-1"
    assert payload["rows"][0]["venue_token_id"] == "pm-yes"
    assert payload["rows"][0]["executable_evidence"] is True
    assert payload["rows"][1]["quote_block_reason"] == "one_sided_or_empty_book"

    cycle_payload = json.loads((config.artifacts_dir / "cycle-85.json").read_text(encoding="utf-8"))
    assert cycle_payload["venue_evidence_artifact_path"] == "venue-evidence-cycle-85.json"
    assert cycle_payload["venue_evidence_rows"] == 2


def test_run_single_cycle_venue_evidence_artifact_includes_hyperliquid_when_enabled(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_ingest_bundles = []
        return []

    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=43,
        side=1,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=[{"px": "0.497", "sz": "100"}],
        asks=[{"px": "0.503", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=key, book=book, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=86,
        enable_live=False,
        kill_switch=True,
        hyperliquid_observe_enabled=True,
    )

    summary = run_single_cycle(config)

    assert summary["venue_evidence_artifact_path"] == "venue-evidence-cycle-86.json"
    assert summary["venue_evidence_rows"] == 1
    assert summary["venue_evidence_venue_counts"] == {"hyperliquid": 1}
    assert summary["venue_evidence_executable_evidence_counts"] == {"hyperliquid": 1}
    payload = json.loads((config.artifacts_dir / "venue-evidence-cycle-86.json").read_text(encoding="utf-8"))
    assert payload["rows"][0]["venue"] == "hyperliquid"
    assert payload["hyperliquid_outcomes_seen"] == 1
    assert payload["hyperliquid_degraded"] is False
    assert payload["all_mids_executable_evidence"] is False

def test_run_single_cycle_writes_advisory_cross_venue_equivalence_artifact(tmp_path, monkeypatch) -> None:
    polymarket_bundle = {
        "market": {
            "id": "pm-market-exact",
            "condition_id": "cond-exact",
            "question": "Will HYPE close above 34.5 on Mar 10?",
            "normalized_event_id": "hyperliquid:HYPE:20260310-1100:34.5:3m",
            "underlying": "HYPE",
            "target_price": 34.5,
            "contract_class": "priceBinary",
            "rules_text": "class:priceBinary|underlying:HYPE|expiry_ts_utc:1773133200|target_price:34.5|settlement_source:hyperliquid_outcome_meta",
            "rules_source": "hyperliquid.outcomeMeta",
            "resolution_source": "hyperliquid_outcome_meta",
            "end_date": "2026-03-10T09:00:00Z",
            "clob_token_ids": ["pm-yes"],
            "token_outcome_map": {
                "pm-yes": {"outcome": "side_0", "outcome_index": 0},
            },
        },
        "token_data": {
            "pm-yes": {"book": {"bids": [{"price": "0.49", "size": "80"}], "asks": [{"price": "0.51", "size": "90"}]}},
        },
    }

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_ingest_bundles = [polymarket_bundle]
        return []

    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=44,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=[{"px": "0.497", "sz": "100"}],
        asks=[{"px": "0.503", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=key, book=book, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=87,
        enable_live=False,
        kill_switch=True,
        hyperliquid_observe_enabled=True,
    )

    summary = run_single_cycle(config)

    assert summary["cross_venue_equivalence_artifact_path"] == "cross-venue-equivalence-cycle-87.json"
    assert summary["cross_venue_equivalence_advisory_only"] is True
    assert summary["cross_venue_equivalence_not_for_runtime_policy"] is True
    assert summary["cross_venue_equivalence_generates_signals"] is False
    assert summary["cross_venue_equivalence_all_mids_executable_evidence"] is False
    assert summary["cross_venue_equivalence_pair_count"] == 1
    assert summary["cross_venue_equivalence_exact_pair_count"] == 1
    assert summary["cross_venue_equivalence_actionable_pair_count"] == 1
    assert summary["cross_venue_equivalence_class_counts"] == {"EXACT": 1}
    assert summary["cross_venue_equivalence_strict_settlement_match_required"] is True
    assert summary["cross_venue_equivalence_title_similarity_match_allowed"] is False
    assert summary["cross_venue_equivalence_non_exact_reason_counts"] == {}
    assert summary["cross_venue_equivalence_coverage_blocker_counts"] == {}

    payload = json.loads((config.artifacts_dir / "cross-venue-equivalence-cycle-87.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "cross_venue_equivalence_v1"
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["generates_signals"] is False
    assert payload["all_mids_executable_evidence"] is False
    assert payload["cross_venue_trade_candidates_require_exact"] is True
    assert payload["all_non_exact_pairs_blocked"] is True
    assert payload["exact_pair_count"] == 1
    assert payload["actionable_pair_count"] == 1
    assert payload["pairs"][0]["cross_venue_trade_allowed"] is True

    cycle_payload = json.loads((config.artifacts_dir / "cycle-87.json").read_text(encoding="utf-8"))
    assert cycle_payload["cross_venue_equivalence_artifact_path"] == "cross-venue-equivalence-cycle-87.json"
    assert cycle_payload["cross_venue_equivalence_exact_pair_count"] == 1



def test_run_single_cycle_writes_advisory_polymarket_outcome_parity_artifact(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_ingest_bundles = []
        return [
            {
                "id": "parity-gap:m-pm-under:tok-yes",
                "family": "outcome_parity_mispricing",
                "market_id": "m-pm-under",
                "token_id": "tok-yes",
                "market_slug": "pm-under",
                "question": "PM underround?",
                "outcome": "Yes",
                "outcome_index": 0,
                "outcome_side": "yes",
                "outcome_parity_gap_bps": -110.0,
                "book_depth_notional": 42.5,
                "signal_strength": 1.0,
                "source_type": "gamma_recent_event",
                "rule": {"all": [{"feature": "abs(outcome_parity_gap_bps)", "op": ">=", "value": 30}]},
            },
            {
                "id": "parity-gap:m-pm-over:tok-no",
                "family": "outcome_parity_mispricing",
                "market_id": "m-pm-over",
                "token_id": "tok-no",
                "market_slug": "pm-over",
                "question": "PM overround?",
                "outcome": "No",
                "outcome_index": 1,
                "outcome_side": "no",
                "outcome_parity_gap_bps": 75.0,
                "book_depth_notional": 10.0,
                "signal_strength": 0.8,
                "source_type": "primary",
                "rule": {"all": [{"feature": "abs(outcome_parity_gap_bps)", "op": ">=", "value": 30}]},
            },
            {
                "id": "pm-parity-incomplete",
                "family": "outcome_parity_mispricing",
                "market_id": "",
                "token_id": "",
                "market_slug": "pm-incomplete",
                "question": "PM incomplete?",
                "outcome": "",
                "outcome_index": -1,
                "outcome_side": "",
                "outcome_parity_gap_bps": -45.0,
                "book_depth_notional": 0.0,
                "signal_strength": 0.4,
                "source_type": "",
                "rule": {"all": [{"feature": "abs(outcome_parity_gap_bps)", "op": ">=", "value": 30}]},
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=93,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
    )

    summary = run_single_cycle(config)

    assert summary["polymarket_outcome_parity_artifact_path"] == "polymarket-outcome-parity-cycle-93.json"
    assert summary["polymarket_outcome_parity_advisory_only"] is True
    assert summary["polymarket_outcome_parity_not_for_runtime_policy"] is True
    assert summary["polymarket_outcome_parity_generates_signals"] is False
    assert summary["polymarket_outcome_parity_paper_trade_authorized"] is False
    assert summary["polymarket_outcome_parity_live_execution_authorized"] is False
    assert summary["polymarket_outcome_parity_row_count"] == 3
    assert summary["polymarket_outcome_parity_market_count"] == 2
    assert summary["polymarket_outcome_parity_underround_count"] == 2
    assert summary["polymarket_outcome_parity_overround_count"] == 1
    assert summary["polymarket_outcome_parity_max_abs_gap_bps"] == 110.0
    assert summary["polymarket_outcome_parity_total_book_depth_notional"] == 52.5
    assert summary["polymarket_outcome_parity_evidence_quality_ready"] is False
    assert summary["polymarket_outcome_parity_evidence_quality_ready_count"] == 2
    assert summary["polymarket_outcome_parity_evidence_quality_blocked_count"] == 1
    assert summary["polymarket_outcome_parity_evidence_issue_counts"] == {
        "missing_market_id": 1,
        "missing_outcome": 1,
        "missing_source_type": 1,
        "missing_token_id": 1,
        "zero_or_missing_book_depth": 1,
    }
    assert summary["polymarket_outcome_parity_source_type_counts"] == {
        "gamma_recent_event": 1,
        "missing": 1,
        "primary": 1,
    }

    payload = json.loads((config.artifacts_dir / "polymarket-outcome-parity-cycle-93.json").read_text())
    assert payload["schema"] == "polymarket_outcome_parity_v1"
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["paper_trade_authorized"] is False
    assert payload["live_execution_authorized"] is False
    assert payload["row_count"] == 3
    assert payload["max_underround_gap_bps"] == -110.0
    assert payload["evidence_quality_ready"] is False
    assert payload["evidence_quality_ready_count"] == 2
    assert payload["evidence_quality_blocked_count"] == 1
    assert payload["evidence_issue_counts"] == {
        "missing_market_id": 1,
        "missing_outcome": 1,
        "missing_source_type": 1,
        "missing_token_id": 1,
        "zero_or_missing_book_depth": 1,
    }
    assert payload["max_overround_gap_bps"] == 75.0
    assert payload["rows"][0]["parity_type"] == "buy_all_underround"
    assert payload["rows"][1]["parity_type"] == "sell_all_overround"
    assert payload["rows"][2]["evidence_quality_ready"] is False
    assert payload["rows"][2]["evidence_issue_reasons"] == [
        "missing_market_id",
        "missing_token_id",
        "missing_outcome",
        "missing_source_type",
        "zero_or_missing_book_depth",
    ]

def test_run_single_cycle_writes_advisory_hyperliquid_parity_artifact(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_ingest_bundles = []
        return []

    event_id = "hyperliquid:HYPE:20260310-1100:34.5:3m"
    key0 = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=45,
        side=0,
        normalized_event_id=event_id,
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    key1 = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=45,
        side=1,
        normalized_event_id=event_id,
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book0 = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key0.asset_id),
        bids=[{"px": "0.47", "sz": "100"}],
        asks=[{"px": "0.48", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    book1 = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key1.asset_id),
        bids=[{"px": "0.49", "sz": "100"}],
        asks=[{"px": "0.50", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[
            HyperliquidOutcomeRow(contract_key=key0, book=book0, executable_evidence=True),
            HyperliquidOutcomeRow(contract_key=key1, book=book1, executable_evidence=True),
        ],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=2,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=88,
        enable_live=False,
        kill_switch=True,
        max_order_notional=20.0,
        feedback_fee_bps=25.0,
        hyperliquid_observe_enabled=True,
    )

    summary = run_single_cycle(config)

    assert summary["hyperliquid_parity_artifact_path"] == "hyperliquid-parity-cycle-88.json"
    assert summary["hyperliquid_parity_advisory_only"] is True
    assert summary["hyperliquid_parity_not_for_runtime_policy"] is True
    assert summary["hyperliquid_parity_generates_signals"] is False
    assert summary["hyperliquid_parity_all_mids_executable_evidence"] is False
    assert summary["hyperliquid_parity_pair_count"] == 1
    assert summary["hyperliquid_parity_opportunity_count"] == 1
    assert summary["hyperliquid_parity_opportunity_type_counts"] == {"buy_all_underround": 1}
    assert summary["hyperliquid_parity_max_after_cost_edge_bps"] == 175.5
    assert summary["hyperliquid_parity_total_opportunity_capacity_notional"] == 48.0
    assert summary["hyperliquid_parity_blocked_count"] == 0

    payload = json.loads((config.artifacts_dir / "hyperliquid-parity-cycle-88.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "hyperliquid_parity_v1"
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["generates_signals"] is False
    assert payload["all_mids_executable_evidence"] is False
    assert payload["opportunity_count"] == 1
    assert payload["opportunity_type_counts"] == {"buy_all_underround": 1}
    assert payload["max_after_cost_edge_bps"] == 175.5
    assert payload["total_opportunity_capacity_notional"] == 48.0
    assert payload["max_opportunity_capacity_notional"] == 48.0
    assert payload["rows"][0]["parity_type"] == "buy_all_underround"
    assert payload["rows"][0]["paper_trade_allowed"] is True
    assert payload["rows"][0]["after_cost_edge"] == 0.01755

    cycle_payload = json.loads((config.artifacts_dir / "cycle-88.json").read_text(encoding="utf-8"))
    assert cycle_payload["hyperliquid_parity_artifact_path"] == "hyperliquid-parity-cycle-88.json"
    assert cycle_payload["hyperliquid_parity_opportunity_count"] == 1
    assert cycle_payload["hyperliquid_parity_max_after_cost_edge_bps"] == 175.5


def test_run_single_cycle_writes_advisory_cross_venue_outcome_arbitrage_artifact(tmp_path, monkeypatch) -> None:
    polymarket_bundle = {
        "market": {
            "id": "pm-market-arb",
            "condition_id": "cond-arb",
            "question": "Will HYPE close above 34.5 on Mar 10?",
            "normalized_event_id": "hyperliquid:HYPE:20260310-1100:34.5:3m",
            "underlying": "HYPE",
            "target_price": 34.5,
            "contract_class": "priceBinary",
            "rules_text": "class:priceBinary|underlying:HYPE|expiry_ts_utc:1773133200|target_price:34.5|settlement_source:hyperliquid_outcome_meta",
            "rules_source": "hyperliquid.outcomeMeta",
            "resolution_source": "hyperliquid_outcome_meta",
            "end_date": "2026-03-10T09:00:00Z",
            "clob_token_ids": ["pm-yes"],
            "token_outcome_map": {
                "pm-yes": {"outcome": "side_0", "outcome_index": 0},
            },
        },
        "token_data": {
            "pm-yes": {"book": {"bids": [{"price": "0.47", "size": "80"}], "asks": [{"price": "0.48", "size": "90"}]}},
        },
        "snapshot_ts": "2026-03-10T08:58:20Z",
    }

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        self.last_ingest_bundles = [polymarket_bundle]
        return []

    key = OutcomeContractKey.for_hyperliquid_outcome(
        outcome_id=46,
        side=0,
        normalized_event_id="hyperliquid:HYPE:20260310-1100:34.5:3m",
        underlying="HYPE",
        expiry_ts_utc=1773133200,
        target_price=34.5,
        settlement_source="hyperliquid_outcome_meta",
        contract_class="priceBinary",
    )
    book = NormalizedOrderBook.from_levels(
        venue="hyperliquid",
        asset_id=str(key.asset_id),
        bids=[{"px": "0.52", "sz": "100"}],
        asks=[{"px": "0.53", "sz": "100"}],
        snapshot_ts_ms=1773133100000,
    )
    report = HyperliquidOutcomeIngestReport(
        rows=[HyperliquidOutcomeRow(contract_key=key, book=book, executable_evidence=True)],
        hyperliquid_outcomes_seen=1,
        hyperliquid_outcomes_parse_failed=0,
        hyperliquid_books_valid=1,
        hyperliquid_books_one_sided=0,
        hyperliquid_books_schema_miss=0,
        endpoint_error_counts={},
        schema_miss_counts={},
        hyperliquid_degraded=False,
        hyperliquid_degradation_reasons=(),
    )

    class FakeHyperliquidOutcomeIngestor:
        def __init__(self, client):
            self.client = client

        def ingest(self) -> HyperliquidOutcomeIngestReport:
            return report

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.HyperliquidOutcomeIngestor", FakeHyperliquidOutcomeIngestor, raising=False)
    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=89,
        enable_live=False,
        kill_switch=True,
        max_order_notional=20.0,
        feedback_fee_bps=25.0,
        hyperliquid_observe_enabled=True,
    )

    summary = run_single_cycle(config)

    assert summary["cross_venue_outcome_arbitrage_artifact_path"] == "cross-venue-outcome-arbitrage-cycle-89.json"
    assert summary["cross_venue_outcome_arbitrage_advisory_only"] is True
    assert summary["cross_venue_outcome_arbitrage_not_for_runtime_policy"] is True
    assert summary["cross_venue_outcome_arbitrage_generates_signals"] is False
    assert summary["cross_venue_outcome_arbitrage_all_mids_executable_evidence"] is False
    assert summary["cross_venue_outcome_arbitrage_requires_exact_equivalence"] is True
    assert summary["cross_venue_outcome_arbitrage_pair_count"] == 1
    assert summary["cross_venue_outcome_arbitrage_exact_pair_count"] == 1
    assert summary["cross_venue_outcome_arbitrage_opportunity_count"] == 0
    assert summary["cross_venue_outcome_arbitrage_fee_state"] == "fallback_fee"
    assert summary["cross_venue_outcome_arbitrage_fee_source"] == "fallback_config"
    assert summary["cross_venue_outcome_arbitrage_fee_provenance_reason"] == "fallback_fee_blocks_ev"
    assert summary["cross_venue_outcome_arbitrage_fee_provenance_ready"] is False
    assert summary["cross_venue_outcome_arbitrage_fee_state_counts"] == {"fallback_fee": 1}
    assert summary["cross_venue_outcome_arbitrage_fee_provenance_blocked_count"] == 1
    assert summary["cross_venue_outcome_arbitrage_blocked_count"] == 1
    assert summary["cross_venue_ev_artifact_path"] == "cross-venue-ev-cycle-89.json"
    assert summary["cross_venue_ev_advisory_only"] is True
    assert summary["cross_venue_ev_not_for_runtime_policy"] is True
    assert summary["cross_venue_ev_generates_signals"] is False
    assert summary["cross_venue_ev_all_mids_executable_evidence"] is False
    assert summary["cross_venue_ev_available_count"] == 0
    assert summary["cross_venue_ev_positive_after_cost_count"] == 0
    assert summary["cross_venue_ev_fee_state_counts"] == {"fallback_fee": 1}
    assert summary["cross_venue_ev_fee_provenance_blocked_count"] == 1
    assert summary["cross_venue_ev_requires_fee_provenance"] is True
    assert summary["cross_venue_ev_blocked_count"] == 1

    payload = json.loads((config.artifacts_dir / "cross-venue-outcome-arbitrage-cycle-89.json").read_text(encoding="utf-8"))
    assert payload["schema"] == "cross_venue_outcome_arbitrage_v1"
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["generates_signals"] is False
    assert payload["all_mids_executable_evidence"] is False
    assert payload["requires_exact_equivalence"] is True
    assert payload["fee_state"] == "fallback_fee"
    assert payload["fee_source"] == "fallback_config"
    assert payload["fee_provenance_reason"] == "fallback_fee_blocks_ev"
    assert payload["fee_provenance_ready"] is False
    assert payload["opportunity_count"] == 0
    assert payload["blocked_reason_counts"] == {"fallback_fee": 1}
    assert payload["rows"][0]["paper_trade_allowed"] is False
    assert payload["rows"][0]["arbitrage_type"] == "blocked"
    assert payload["rows"][0]["blocked_reason"] == "fallback_fee"
    assert payload["rows"][0]["capacity_notional"] == 37.6

    ev_payload = json.loads((config.artifacts_dir / "cross-venue-ev-cycle-89.json").read_text(encoding="utf-8"))
    assert ev_payload["schema"] == "cross_venue_ev_v1"
    assert ev_payload["advisory_only"] is True
    assert ev_payload["not_for_runtime_policy"] is True
    assert ev_payload["generates_signals"] is False
    assert ev_payload["all_mids_executable_evidence"] is False
    assert ev_payload["requires_fee_provenance"] is True
    assert ev_payload["fee_state_counts"] == {"fallback_fee": 1}
    assert ev_payload["fee_provenance_blocked_count"] == 1
    assert ev_payload["ev_available_count"] == 0
    assert ev_payload["positive_after_cost_count"] == 0
    assert ev_payload["blocked_reason_counts"] == {"fallback_fee": 1}
    assert ev_payload["rows"][0]["net_edge_bps"] is None
    assert ev_payload["rows"][0]["expected_net_notional_edge"] is None

    cycle_payload = json.loads((config.artifacts_dir / "cycle-89.json").read_text(encoding="utf-8"))
    assert cycle_payload["cross_venue_outcome_arbitrage_artifact_path"] == "cross-venue-outcome-arbitrage-cycle-89.json"
    assert cycle_payload["cross_venue_outcome_arbitrage_opportunity_count"] == 0
    assert cycle_payload["cross_venue_ev_artifact_path"] == "cross-venue-ev-cycle-89.json"
    assert cycle_payload["cross_venue_ev_positive_after_cost_count"] == 0



def test_load_config_from_env_rejects_malformed_numeric_values(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_MARKET_LIMIT", "not-an-int")

    with pytest.raises(ValueError, match="config_invalid_int:AI_SCREENER_MARKET_LIMIT"):
        run_cycle_module.load_config_from_env()


def test_load_config_from_env_rejects_nonfinite_float_values(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_FEEDBACK_FEE_BPS", "NaN")

    with pytest.raises(ValueError, match="config_invalid_float:AI_SCREENER_FEEDBACK_FEE_BPS"):
        run_cycle_module.load_config_from_env()


def test_load_config_from_env_rejects_malformed_cycle_id(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AI_SCREENER_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("AI_SCREENER_CYCLE_ID", "cycle-seven")

    with pytest.raises(ValueError, match="config_invalid_int:AI_SCREENER_CYCLE_ID"):
        run_cycle_module.load_config_from_env()


def test_prediction_market_alpha_map_cycle_summary_writes_fail_closed_artifact(tmp_path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    _write_json_artifact_atomic(
        artifacts_dir / "hyperliquid-probability-comparison-cycle-42.json",
        {
            "schema": "hyperliquid_probability_market_comparison_v1",
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "rows": [
                {
                    "venue": "hyperliquid",
                    "venue_market_id": "hl-market",
                    "venue_token_id": "hl-token",
                    "asset_id": "asset-1",
                    "status": "available",
                    "best_bid": 0.41,
                    "best_ask": 0.42,
                    "after_cost_edge_bps": 12.5,
                    "positive_after_cost": True,
                    "price_source": "best_bid_ask_depth",
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "generates_signals": False,
                    "all_mids_executable_evidence": False,
                }
            ],
        },
    )
    config = CycleRunnerConfig(storage_dir=tmp_path / "storage", artifacts_dir=artifacts_dir)

    summary = _build_prediction_market_alpha_map_summary(config, cycle_id=42)

    assert summary["prediction_market_alpha_map_artifact_path"] == "prediction-market-alpha-map-cycle-42.json"
    assert summary["prediction_market_alpha_map_advisory_only"] is True
    assert summary["prediction_market_alpha_map_not_for_runtime_policy"] is True
    assert summary["prediction_market_alpha_map_paper_execution_authorized"] is False
    assert summary["prediction_market_alpha_map_live_execution_authorized"] is False
    assert summary["prediction_market_alpha_map_candidate_count"] == 1
    assert summary["prediction_market_alpha_map_blocked_candidate_count"] == 1
    assert summary["prediction_market_alpha_map_blocker_counts"]["missing_risk_terms"] == 1

    artifact = json.loads((artifacts_dir / "prediction-market-alpha-map-cycle-42.json").read_text(encoding="utf-8"))
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["candidates"][0]["candidate_key"] == "hyperliquid_probability_comparison:asset-1"
    assert artifact["candidates"][0]["paper_execution_authorized"] is False
    assert artifact["candidates"][0]["live_execution_authorized"] is False


def test_polymarket_constraint_graph_summary_writes_source_and_graph_artifacts(tmp_path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    config = CycleRunnerConfig(storage_dir=tmp_path / "storage", artifacts_dir=artifacts_dir)

    summary = run_cycle_module._build_polymarket_constraint_graph_summary(
        config,
        cycle_id=44,
        polymarket_bundles=[
            {
                "market": {
                    "id": "market-a",
                    "event_id": "event-a",
                    "event_slug": "event-a-basket",
                    "outcomes": ["A", "B", "C"],
                    "clob_token_ids": ["token-a", "token-b", "token-c"],
                    "resolution_source": "Chainlink BTC/USD oracle",
                    "basket_complete": True,
                    "expected_outcome_count": 3,
                },
                "token_data": {
                    "token-a": {"book": {"bids": [{"price": "0.28", "size": "10"}], "asks": [{"price": "0.30", "size": "11"}]}},
                    "token-b": {"book": {"bids": [{"price": "0.31", "size": "10"}], "asks": [{"price": "0.33", "size": "12"}]}},
                    "token-c": {"book": {"bids": [{"price": "0.29", "size": "10"}], "asks": [{"price": "0.31", "size": "13"}]}},
                },
            }
        ],
    )

    assert summary["polymarket_constraint_graph_source_rows_artifact_path"] == "polymarket-constraint-graph-source-rows-cycle-44.json"
    assert summary["polymarket_constraint_graph_artifact_path"] == "polymarket-constraint-graph-cycle-44.json"
    assert summary["polymarket_constraint_graph_source_row_count"] == 3
    assert summary["polymarket_constraint_graph_candidate_count"] == 1
    assert summary["polymarket_constraint_graph_paper_execution_authorized"] is False
    source = json.loads((artifacts_dir / "polymarket-constraint-graph-source-rows-cycle-44.json").read_text(encoding="utf-8"))
    graph = json.loads((artifacts_dir / "polymarket-constraint-graph-cycle-44.json").read_text(encoding="utf-8"))
    assert source["paper_execution_authorized"] is False
    assert source["rows"][0]["paper_execution_authorized"] is False
    assert graph["candidate_count"] == 1
    assert graph["paper_execution_authorized"] is False


def test_prediction_market_alpha_map_cycle_summary_ingests_constraint_graph_artifact(tmp_path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    artifact_payload = build_polymarket_constraint_graph_artifact(
        cycle_id=43,
        rows=[
            {
                "venue": "polymarket",
                "event_id": "event-a",
                "relation_group": "group-a",
                "market_id": "market-a",
                "outcome_id": "token-a",
                "best_bid": 0.28,
                "best_ask": 0.30,
                "depth_notional": 3.3,
                "public_source_provenance": "polymarket_gamma_event",
                "rules_source": "Chainlink BTC/USD oracle",
                "basket_complete": True,
                "expected_outcome_count": 3,
            },
            {
                "venue": "polymarket",
                "event_id": "event-a",
                "relation_group": "group-a",
                "market_id": "market-b",
                "outcome_id": "token-b",
                "best_bid": 0.31,
                "best_ask": 0.33,
                "depth_notional": 3.96,
                "public_source_provenance": "polymarket_gamma_event",
                "rules_source": "Chainlink BTC/USD oracle",
                "basket_complete": True,
                "expected_outcome_count": 3,
            },
            {
                "venue": "polymarket",
                "event_id": "event-a",
                "relation_group": "group-a",
                "market_id": "market-c",
                "outcome_id": "token-c",
                "best_bid": 0.29,
                "best_ask": 0.31,
                "depth_notional": 4.03,
                "public_source_provenance": "polymarket_gamma_event",
                "rules_source": "Chainlink BTC/USD oracle",
                "basket_complete": True,
                "expected_outcome_count": 3,
            },
        ],
    )
    _write_json_artifact_atomic(artifacts_dir / "polymarket-constraint-graph-cycle-43.json", artifact_payload)
    config = CycleRunnerConfig(storage_dir=tmp_path / "storage", artifacts_dir=artifacts_dir)

    summary = _build_prediction_market_alpha_map_summary(config, cycle_id=43)

    assert summary["prediction_market_alpha_map_artifact_path"] == "prediction-market-alpha-map-cycle-43.json"
    assert summary["prediction_market_alpha_map_source_artifact_count"] == 1
    assert summary["prediction_market_alpha_map_candidate_count"] == 1
    assert summary["prediction_market_alpha_map_positive_edge_candidate_count"] == 1
    artifact = json.loads((artifacts_dir / "prediction-market-alpha-map-cycle-43.json").read_text(encoding="utf-8"))
    row = artifact["candidates"][0]
    assert row["candidate_key"] == "constraint_violation|polymarket|event-a|group-a|multi_outcome_underround"
    assert row["market_id"] == "market-a"
    assert row["outcome_id"] == "constraint:multi_outcome_underround"
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False
    assert artifact["edge_proof_state"]["status"] == "positive_edge_candidates_need_risk_fill_proof"
    assert artifact["edge_proof_state"]["required_proof_terms"] == ["manipulation_risk", "fill_replay"]
    assert artifact["falsified_no_edge_state"]["no_edge_count"] == 0


def test_prediction_market_alpha_map_cycle_summary_skips_when_no_sources(tmp_path) -> None:
    config = CycleRunnerConfig(storage_dir=tmp_path / "storage", artifacts_dir=tmp_path / "artifacts")
    config.artifacts_dir.mkdir()

    summary = _build_prediction_market_alpha_map_summary(config, cycle_id=7)

    assert summary["prediction_market_alpha_map_artifact_path"] is None
    assert summary["prediction_market_alpha_map_source_artifact_count"] == 0
    assert summary["prediction_market_alpha_map_candidate_count"] == 0
    assert not (config.artifacts_dir / "prediction-market-alpha-map-cycle-7.json").exists()


def test_prediction_market_alpha_map_cycle_summary_skips_empty_source_artifacts(tmp_path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    _write_json_artifact_atomic(
        artifacts_dir / "cross-venue-ev-cycle-9.json",
        {
            "schema": "cross_venue_ev_v1",
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "rows": [],
        },
    )
    config = CycleRunnerConfig(storage_dir=tmp_path / "storage", artifacts_dir=artifacts_dir)

    summary = _build_prediction_market_alpha_map_summary(config, cycle_id=9)

    assert summary["prediction_market_alpha_map_artifact_path"] is None
    assert summary["prediction_market_alpha_map_source_artifact_count"] == 1
    assert summary["prediction_market_alpha_map_candidate_count"] == 0
    assert not (artifacts_dir / "prediction-market-alpha-map-cycle-9.json").exists()


def test_prediction_market_alpha_map_cycle_summary_skips_malformed_source_rows(tmp_path) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    _write_json_artifact_atomic(
        artifacts_dir / "hyperliquid-probability-comparison-cycle-10.json",
        {
            "schema": "hyperliquid_probability_market_comparison_v1",
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "rows": [{}],
        },
    )
    config = CycleRunnerConfig(storage_dir=tmp_path / "storage", artifacts_dir=artifacts_dir)

    summary = _build_prediction_market_alpha_map_summary(config, cycle_id=10)

    assert summary["prediction_market_alpha_map_artifact_path"] is None
    assert summary["prediction_market_alpha_map_source_artifact_count"] == 1
    assert summary["prediction_market_alpha_map_candidate_count"] == 0
    assert not (artifacts_dir / "prediction-market-alpha-map-cycle-10.json").exists()


def test_broad_same_venue_reprobe_summary_collects_books_read_only_and_writes_artifact(tmp_path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.requested: list[str] = []

        def get_book(self, token_id: str) -> dict[str, object]:
            self.requested.append(token_id)
            return {
                "bids": [{"price": "0.30", "size": "5"}],
                "asks": [{"price": "0.33", "size": "4"}],
            }

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        broad_same_venue_reprobe_limit=1,
        broad_same_venue_reprobe_max_quote_age_ms=30_000,
    )
    config.artifacts_dir.mkdir(parents=True)
    client = FakeClient()

    summary = run_cycle_module._build_broad_same_venue_reprobe_summary(
        config,
        cycle_id=88,
        candidate_evidence=[
            {
                "candidate_key": "c1",
                "market_id": "m1",
                "token_id": "t1",
                "family": "spread_dislocation_mean_reversion",
                "trade_side": "buy",
                "source_type": "official",
                "adjusted_validation_score": 0.9,
                "requested_notional": 1.0,
                "max_spread_bps": 1_000.0,
                "max_depth_utilization": 1.0,
            },
            {
                "candidate_key": "c2",
                "market_id": "m2",
                "token_id": "t2",
                "source_type": "social",
                "adjusted_validation_score": 1.0,
            },
        ],
        client=client,
        observed_ts_ms=1_700_000_000_000,
    )

    assert client.requested == ["t1"]
    assert summary["broad_same_venue_reprobe_artifact_path"] == "broad-same-venue-reprobe-cycle-88.json"
    assert summary["broad_same_venue_reprobe_enabled"] is True
    assert summary["broad_same_venue_reprobe_candidate_count"] == 1
    assert summary["broad_same_venue_reprobe_fresh_quote_candidate_count"] == 1
    assert summary["broad_same_venue_reprobe_fill_capacity_ready_count"] == 1
    assert summary["broad_same_venue_reprobe_after_cost_edge_available_count"] == 0
    assert summary["broad_same_venue_reprobe_positive_after_cost_edge_count"] == 0
    assert summary["broad_same_venue_reprobe_capacity_supported_count"] == 1
    assert summary["broad_same_venue_reprobe_capacity_constrained_count"] == 0
    assert summary["broad_same_venue_reprobe_missing_fill_capacity_inputs_count"] == 0
    assert summary["broad_same_venue_reprobe_fill_realism_label_counts"] == {"capacity_supported": 1}
    assert summary["broad_same_venue_reprobe_fill_realism_blocker_counts"] == {}
    assert summary["broad_same_venue_reprobe_total_top_of_book_capacity_notional"] == 1.32
    assert summary["broad_same_venue_reprobe_paper_execution_authorized"] is False
    assert summary["broad_same_venue_reprobe_live_execution_authorized"] is False
    artifact = json.loads((config.artifacts_dir / "broad-same-venue-reprobe-cycle-88.json").read_text())
    assert artifact["rows"][0]["token_id"] == "t1"
    assert artifact["rows"][0]["fresh_quote_ready"] is True
    assert artifact["rows"][0]["taker_fee_bps"] == 4.0
    assert artifact["rows"][0]["fill_capacity_ready"] is True
    assert artifact["rows"][0]["fill_realism_label"] == "capacity_supported"
    assert artifact["rows"][0]["fill_ratio"] == 1.0
    assert artifact["rows"][0]["depth_utilization"] == 0.757576
    assert artifact["rows"][0]["top_of_book_capacity_notional"] == 1.32
    assert artifact["rows"][0]["after_cost_edge_available"] is False
    assert artifact["rows"][0]["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]
    assert artifact["rows"][0]["paper_execution_authorized"] is False
    assert artifact["rows"][0]["live_execution_authorized"] is False


def test_broad_same_venue_reprobe_summary_fails_closed_on_book_errors(tmp_path) -> None:
    class FailingClient:
        def get_book(self, token_id: str) -> dict[str, object]:
            raise RuntimeError("boom")

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        broad_same_venue_reprobe_limit=3,
    )
    config.artifacts_dir.mkdir(parents=True)

    summary = run_cycle_module._build_broad_same_venue_reprobe_summary(
        config,
        cycle_id=89,
        candidate_evidence=[
            {
                "candidate_key": "c1",
                "market_id": "m1",
                "token_id": "t1",
                "source_type": "platform",
            }
        ],
        client=FailingClient(),
        observed_ts_ms=1_700_000_000_000,
    )

    assert summary["broad_same_venue_reprobe_candidate_count"] == 1
    assert summary["broad_same_venue_reprobe_fresh_quote_candidate_count"] == 0
    assert summary["broad_same_venue_reprobe_blocker_counts"] == {"missing_fresh_book": 1}
    assert summary["broad_same_venue_reprobe_endpoint_error_counts"] == {"get_book:RuntimeError": 1}
    artifact = json.loads((config.artifacts_dir / "broad-same-venue-reprobe-cycle-89.json").read_text())
    assert artifact["rows"][0]["blockers"] == ["missing_fresh_book"]
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False


def test_broad_same_venue_reprobe_attaches_explicit_advisory_fair_value_probability(tmp_path) -> None:
    class FakeClient:
        def get_book(self, token_id: str) -> dict[str, object]:
            assert token_id == "t1"
            return {
                "bids": [{"price": "0.40", "size": "5"}],
                "asks": [{"price": "0.42", "size": "4"}],
            }

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        broad_same_venue_reprobe_limit=1,
        feedback_fee_bps=25,
    )
    config.artifacts_dir.mkdir(parents=True)

    summary = run_cycle_module._build_broad_same_venue_reprobe_summary(
        config,
        cycle_id=91,
        candidate_evidence=[
            {
                "candidate_key": "c1",
                "market_id": "m1",
                "token_id": "t1",
                "family": "spread_dislocation_mean_reversion",
                "trade_side": "buy",
                "source_type": "official",
                "adjusted_validation_score": 0.9,
                "slippage_bps": 5,
                "adverse_selection_bps": 10,
                "forecast_probability_advisory": {
                    "available": True,
                    "probability": 0.50,
                    "source": "accepted_forecast_scorecard_hybrid_model",
                    "version": 1,
                    "horizon": "60",
                    "samples": 12,
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                },
            }
        ],
        client=FakeClient(),
        observed_ts_ms=1_700_000_000_000,
    )

    assert summary["broad_same_venue_reprobe_fair_value_available_count"] == 1
    assert summary["broad_same_venue_reprobe_after_cost_edge_available_count"] == 1
    assert summary["broad_same_venue_reprobe_positive_after_cost_edge_count"] == 1
    assert summary["broad_same_venue_reprobe_after_cost_segment_rollups"] == {
        "spread_dislocation_mean_reversion|buy": {
            "candidate_count": 1,
            "positive_after_cost_edge_count": 1,
            "mean_probability_margin_bps": 680.760976,
            "mean_total_probability_cost_bps": 283.902439,
        }
    }
    artifact = json.loads((config.artifacts_dir / "broad-same-venue-reprobe-cycle-91.json").read_text())
    row = artifact["rows"][0]
    assert row["fair_value_probability"] == 0.5
    assert row["fair_value_probability_source"] == "accepted_forecast_scorecard_hybrid_model"
    assert row["fair_value_probability_provenance_ready"] is True
    assert row["net_after_cost_edge_bps"] > 0
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False


def test_broad_same_venue_reprobe_rejects_advisory_probability_without_provenance_flags(tmp_path) -> None:
    class FakeClient:
        def get_book(self, token_id: str) -> dict[str, object]:
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.42", "size": "4"}]}

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        feedback_fee_bps=25,
    )
    config.artifacts_dir.mkdir(parents=True)

    run_cycle_module._build_broad_same_venue_reprobe_summary(
        config,
        cycle_id=92,
        candidate_evidence=[
            {
                "candidate_key": "c1",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "forecast_probability_advisory": {
                    "available": True,
                    "probability": 0.50,
                    "source": "accepted_forecast_scorecard_hybrid_model",
                    "advisory_only": True,
                    "compare_only": False,
                    "not_for_runtime_policy": True,
                },
            }
        ],
        client=FakeClient(),
        observed_ts_ms=1_700_000_000_000,
    )

    artifact = json.loads((config.artifacts_dir / "broad-same-venue-reprobe-cycle-92.json").read_text())
    row = artifact["rows"][0]
    assert row["fair_value_probability"] is None
    assert row["fair_value_probability_provenance_ready"] is False
    assert row["after_cost_edge_available"] is False
    assert row["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]


def test_broad_same_venue_reprobe_rejects_coerced_advisory_probability_flags(tmp_path) -> None:
    class FakeClient:
        def get_book(self, token_id: str) -> dict[str, object]:
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.42", "size": "4"}]}

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        feedback_fee_bps=25,
    )
    config.artifacts_dir.mkdir(parents=True)

    run_cycle_module._build_broad_same_venue_reprobe_summary(
        config,
        cycle_id=93,
        candidate_evidence=[
            {
                "candidate_key": "c1",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "forecast_probability_advisory": {
                    "available": "true",
                    "probability": 0.50,
                    "source": "accepted_forecast_scorecard_hybrid_model",
                    "advisory_only": "true",
                    "compare_only": "true",
                    "not_for_runtime_policy": "true",
                },
            }
        ],
        client=FakeClient(),
        observed_ts_ms=1_700_000_000_000,
    )

    artifact = json.loads((config.artifacts_dir / "broad-same-venue-reprobe-cycle-93.json").read_text())
    row = artifact["rows"][0]
    assert row["fair_value_probability_provenance_ready"] is False
    assert row["after_cost_edge_available"] is False
    assert row["diagnostic_blockers"] == [
        "missing_fair_value_probability",
        "missing_slippage_bps",
        "missing_adverse_selection_bps",
    ]


def test_broad_same_venue_reprobe_carries_unavailable_forecast_repair_diagnostics(tmp_path) -> None:
    class FakeClient:
        def get_book(self, token_id: str) -> dict[str, object]:
            return {"bids": [{"price": "0.40", "size": "5"}], "asks": [{"price": "0.42", "size": "4"}]}

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        broad_same_venue_reprobe_enabled=True,
        feedback_fee_bps=25,
    )
    config.artifacts_dir.mkdir(parents=True)

    summary = run_cycle_module._build_broad_same_venue_reprobe_summary(
        config,
        cycle_id=94,
        candidate_evidence=[
            {
                "candidate_key": "c1",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "source_type": "official",
                "forecast_probability_advisory": {
                    "available": False,
                    "unavailable_reason": "no_accepted_forecast_scorecard_segments",
                    "source": "missing",
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                },
            }
        ],
        client=FakeClient(),
        observed_ts_ms=1_700_000_000_000,
    )

    assert summary["broad_same_venue_reprobe_fair_value_unavailable_reason_counts"] == {
        "no_accepted_forecast_scorecard_segments": 1
    }
    artifact = json.loads((config.artifacts_dir / "broad-same-venue-reprobe-cycle-94.json").read_text())
    row = artifact["rows"][0]
    assert row["fair_value_probability_unavailable_reason"] == "no_accepted_forecast_scorecard_segments"
    assert row["fair_value_probability_repair_label"] == "run_market_baseline_calibration_shadow_experiment_offline"
    assert row["after_cost_edge_available"] is False
