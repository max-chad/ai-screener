from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path


def test_offline_demo_reproduces_the_worked_example_without_installation(tmp_path) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "analyze_money_readiness_snapshot.py"
    command = [sys.executable, "-B", "-I", "-S", str(script), "--demo"]
    result = subprocess.run(command, cwd=tmp_path, check=True, text=True, capture_output=True, timeout=15)
    assert "Synthetic example" in result.stdout
    assert "Mean +0.01200 | Median +0.02000" in result.stdout
    assert "Lower bound -0.00368" in result.stdout
    assert "STOP:" in result.stdout
    assert not list(tmp_path.iterdir())
    conflict = subprocess.run(command + ["--artifacts-dir", "."], cwd=tmp_path, capture_output=True, timeout=15)
    assert conflict.returncode == 2
    assert not conflict.stdout


def _load_module():
    script = Path(__file__).resolve().parents[2] / "scripts" / "analyze_money_readiness_snapshot.py"
    spec = importlib.util.spec_from_file_location("analyze_money_readiness_snapshot", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_paper_module():
    script = Path(__file__).resolve().parents[2] / "scripts" / "run_paper_only_canary.py"
    spec = importlib.util.spec_from_file_location("run_paper_only_canary", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_markout_module():
    script = Path(__file__).resolve().parents[2] / "scripts" / "run_paper_markout_reprobe.py"
    spec = importlib.util.spec_from_file_location("run_paper_markout_reprobe", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_money_readiness_snapshot_surfaces_fee_provenance_blockers(tmp_path) -> None:
    (tmp_path / "cross-venue-outcome-arbitrage-cycle-1.json").write_text(
        json.dumps(
            {
                "candidate_pair_count": 1,
                "fee_state_counts": {"market_fee": 1},
                "fee_provenance_ready": True,
                "fee_provenance_blocked_count": 0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cross-venue-ev-cycle-1.json").write_text(
        json.dumps(
            {
                "ev_available_count": 0,
                "positive_after_cost_count": 0,
                "fee_state_counts": {"fallback_fee": 2},
                "fee_provenance_blocked_count": 2,
                "requires_fee_provenance": True,
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    assert summary["cross_venue_outcome_arbitrage"]["fee_provenance_blocked_count"] == 0
    assert "rows" not in summary["cross_venue_outcome_arbitrage"]
    assert summary["cross_venue_ev"]["fee_provenance_blocked_count"] == 2
    assert summary["cross_venue_ev"]["requires_fee_provenance"] is True


def test_money_readiness_snapshot_surfaces_freshness_and_fill_replay_blockers(tmp_path) -> None:
    marker_path = tmp_path / "cycle-7.complete.json"
    marker_path.write_text(
        json.dumps({"cycle_complete": True, "cycle_artifact_path": "cycle-7.json"}),
        encoding="utf-8",
    )
    (tmp_path / "cycle-7.json").write_text(
        json.dumps(
            {
                "quote_book_freshness_ready": False,
                "quote_book_freshness_row_issue_counts": {"missing_executable_quote_timestamp": 2},
                "execution_replay_total_count": 3,
                "execution_replay_fill_qualified_count": 0,
                "advisory_forecast_probability_available_count": 0,
                "advisory_forecast_probability_unavailable_reason_counts": {
                    "no_accepted_forecast_scorecard_segments": 3,
                },
                "shadow_calibrated_forecast_probability_candidate_count": 3,
                "shadow_calibrated_forecast_probability_shadow_accepted_count": 1,
                "shadow_calibrated_forecast_probability_source_counts": {"market_prior_only_bias": 3},
                "shadow_calibrated_forecast_probability_segment_counts": {
                    "spread_dislocation_mean_reversion@1": 2,
                    "spread_dislocation_mean_reversion@2": 1,
                },
                "shadow_calibrated_forecast_probability_gap_reduction_total": 0.12345678,
                "shadow_calibrated_forecast_probability_not_for_runtime_policy": False,
            }
        ),
        encoding="utf-8",
    )
    os.utime(marker_path, (2_000_000_000, 2_000_000_000))
    (tmp_path / "shadow-execution-replay-cycle-7.json").write_text(
        json.dumps(
            {
                "summary": {
                    "execution_replay_quote_freshness_blocked_count": 3,
                    "execution_replay_quote_from_future_count": 1,
                    "execution_replay_quote_freshness_reason_counts": {
                        "quote_age_missing": 1,
                        "quote_from_future": 1,
                        "quote_stale": 1,
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    assert summary["cycle_summary"]["quote_book_freshness_ready"] is False
    assert summary["cycle_summary"]["quote_book_freshness_row_issue_counts"] == {
        "missing_executable_quote_timestamp": 2
    }
    assert summary["cycle_summary"]["forecast_probability_available_count"] == 0
    assert summary["cycle_summary"]["forecast_probability_unavailable_reason_counts"] == {
        "no_accepted_forecast_scorecard_segments": 3
    }
    assert summary["cycle_summary"]["shadow_calibrated_forecast_probability"] == {
        "candidate_count": 3,
        "shadow_accepted_count": 1,
        "source_counts": {"market_prior_only_bias": 3},
        "segment_counts": {
            "spread_dislocation_mean_reversion@1": 2,
            "spread_dislocation_mean_reversion@2": 1,
        },
        "gap_reduction_total": 0.12345678,
        "not_for_runtime_policy": True,
    }
    assert summary["shadow_execution_replay"]["quote_freshness_blocked_count"] == 3
    assert summary["shadow_execution_replay"]["quote_from_future_count"] == 1
    assert summary["shadow_execution_replay"]["quote_freshness_reason_counts"] == {
        "quote_age_missing": 1,
        "quote_from_future": 1,
        "quote_stale": 1,
    }


def test_money_readiness_snapshot_decision_review_fails_closed_until_all_evidence_ready(tmp_path) -> None:
    (tmp_path / "cross-venue-outcome-arbitrage-cycle-8.json").write_text(
        json.dumps(
            {
                "exact_pair_count": 0,
                "blocked_reason_counts": {"non_exact_equivalence": 4},
                "fee_provenance_ready": False,
                "fee_provenance_blocked_count": 2,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cross-venue-ev-cycle-8.json").write_text(
        json.dumps(
            {
                "ev_available_count": 0,
                "positive_after_cost_count": 0,
                "coverage_reason_counts": {"no_exact_equivalence": 4},
                "requires_fee_provenance": True,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "hyperliquid-probability-cycle-8.json").write_text(
        json.dumps({"available_count": 0, "probability_provenance_ready_count": 0}),
        encoding="utf-8",
    )
    (tmp_path / "cycle-8.json").write_text(
        json.dumps(
            {
                "quote_book_freshness_ready": False,
                "quote_book_freshness_row_issue_counts": {"missing_executable_quote_timestamp": 2},
                "execution_replay_total_count": 3,
                "execution_replay_fill_qualified_count": 0,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-8.json").write_text(
        json.dumps({"summary": {"execution_replay_quote_freshness_blocked_count": 3}}),
        encoding="utf-8",
    )

    review = _load_module().build_summary(tmp_path)["decision_review"]

    assert review["advisory_only"] is True
    assert review["not_for_runtime_policy"] is True
    assert review["live_execution_authorized"] is False
    assert review["status"] == "blocked_before_observe_tuning_review"
    assert review["can_tune_observe_thresholds"] is False
    assert review["can_review_for_paper_monetization"] is False
    assert review["blockers"] == [
        "no_exact_cross_venue_pairs",
        "no_trusted_probability_provenance",
        "fee_provenance_not_ready",
        "quote_book_freshness_not_ready",
        "execution_replay_no_fill_qualified_rows",
        "no_positive_after_cost_ev",
    ]
    assert review["recommended_next_action"] == "fix_evidence_blockers_before_threshold_tuning"


def test_money_readiness_snapshot_reports_edge_funnel_and_overcaution_audit(tmp_path) -> None:
    (tmp_path / "cross-venue-outcome-arbitrage-cycle-10.json").write_text(
        json.dumps(
            {
                "candidate_pair_count": 12,
                "pair_count": 3,
                "prefiltered_pair_count": 9,
                "exact_pair_count": 0,
                "non_exact_reason_counts": {"missing_target_price": 2, "missing_underlying": 1},
                "fee_provenance_ready": False,
                "fee_provenance_blocked_count": 3,
                "rows": [
                    {
                        "equivalence_reasons": ["missing_target_price", "missing_underlying"],
                        "left": {"venue": "polymarket", "underlying": "BTC"},
                        "right": {"venue": "hyperliquid", "underlying": None},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cross-venue-ev-cycle-10.json").write_text(
        json.dumps({"ev_available_count": 0, "positive_after_cost_count": 0, "fee_provenance_blocked_count": 3}),
        encoding="utf-8",
    )
    (tmp_path / "hyperliquid-probability-cycle-10.json").write_text(
        json.dumps(
            {
                "available_count": 0,
                "probability_provenance_ready_count": 0,
                "unavailable_reason_counts": {"invalid_spot_price": 2},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cycle-10.json").write_text(
        json.dumps(
            {
                "scanned_hypotheses": 17,
                "proposed": 17,
                "rejected": 17,
                "scan_family_counts": {"outcome_parity_mispricing": 4, "spread_dislocation": 2},
                "polymarket_outcome_parity_scanned_row_count": 8,
                "polymarket_outcome_parity_scanned_market_count": 4,
                "polymarket_outcome_parity_no_edge_row_count": 4,
                "polymarket_outcome_parity_no_edge_reason_counts": {"below_min_edge_threshold": 3, "zero_executable_parity_gap": 1},
                "polymarket_outcome_parity_scan_max_abs_gap_bps": 140.0,
                "polymarket_outcome_parity_scan_total_book_depth_notional": 67.0,
                "polymarket_outcome_parity_scan_source_type_counts": {"gamma_recent_event": 6, "primary": 2},
                "quote_book_freshness_ready": False,
                "quote_book_freshness_row_issue_counts": {"stale_provider_book_timestamp": 4},
                "execution_replay_total_count": 0,
                "execution_replay_fill_qualified_count": 0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "polymarket-outcome-parity-cycle-10.json").write_text(
        json.dumps(
            {
                "schema": "polymarket_outcome_parity_v1",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "row_count": 4,
                "market_count": 3,
                "underround_count": 3,
                "overround_count": 1,
                "max_abs_gap_bps": 140.0,
                "total_book_depth_notional": 33.5,
                "max_book_depth_notional": 15.0,
                "source_type_counts": {"gamma_recent_event": 3, "primary": 1},
                "evidence_quality_ready": False,
                "evidence_quality_ready_count": 3,
                "evidence_quality_blocked_count": 1,
                "evidence_issue_counts": {"zero_or_missing_book_depth": 1},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "hyperliquid-parity-cycle-10.json").write_text(
        json.dumps(
            {
                "schema": "hyperliquid_parity_v1",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "pair_count": 2,
                "row_count": 2,
                "opportunity_count": 1,
                "opportunity_type_counts": {"buy_all_underround": 1},
                "max_after_cost_edge_bps": 123.4,
                "total_opportunity_capacity_notional": 17.5,
                "max_opportunity_capacity_notional": 17.5,
                "blocked_count": 1,
                "blocked_reason_counts": {"stale_quote": 1},
                "blocked_capacity_notional_min": 2.25,
                "blocked_capacity_notional_max": 2.25,
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    assert summary["edge_funnel"] == {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "scanned_hypotheses": 17,
        "proposed_candidates": 17,
        "rejected_candidates": 17,
        "single_venue_candidate_rows": 5,
        "polymarket_outcome_parity_rows": 4,
        "hyperliquid_parity_opportunity_rows": 1,
        "cross_venue_candidate_pairs": 12,
        "cross_venue_pairs_after_prefilter": 3,
        "cross_venue_prefiltered_pairs": 9,
        "exact_cross_venue_pairs": 0,
        "probability_available_rows": 0,
        "probability_provenance_ready_rows": 0,
        "fee_ready_rows": 0,
        "fee_blocked_rows": 3,
        "quote_book_freshness_ready": False,
        "execution_replay_total_rows": 0,
        "execution_replay_fill_qualified_rows": 0,
        "ev_available_rows": 0,
        "positive_after_cost_rows": 0,
    }
    assert summary["single_venue_inefficiency"] == {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_changed": False,
        "polymarket_outcome_parity_artifact_present": True,
        "polymarket_outcome_parity_rows": 4,
        "polymarket_outcome_parity_market_count": 3,
        "polymarket_outcome_parity_underround_count": 3,
        "polymarket_outcome_parity_overround_count": 1,
        "polymarket_outcome_parity_max_abs_gap_bps": 140.0,
        "polymarket_outcome_parity_total_book_depth_notional": 33.5,
        "polymarket_outcome_parity_max_book_depth_notional": 15.0,
        "polymarket_outcome_parity_source_type_counts": {"gamma_recent_event": 3, "primary": 1},
        "polymarket_outcome_parity_scanned_rows": 8,
        "polymarket_outcome_parity_scanned_market_count": 4,
        "polymarket_outcome_parity_no_edge_row_count": 4,
        "polymarket_outcome_parity_no_edge_reason_counts": {"below_min_edge_threshold": 3, "zero_executable_parity_gap": 1},
        "polymarket_outcome_parity_scan_max_abs_gap_bps": 140.0,
        "polymarket_outcome_parity_scan_total_book_depth_notional": 67.0,
        "polymarket_outcome_parity_scan_source_type_counts": {"gamma_recent_event": 6, "primary": 2},
        "polymarket_outcome_parity_evidence_quality_ready": False,
        "polymarket_outcome_parity_evidence_quality_ready_count": 3,
        "polymarket_outcome_parity_evidence_quality_blocked_count": 1,
        "polymarket_outcome_parity_evidence_issue_counts": {"zero_or_missing_book_depth": 1},
        "hyperliquid_parity_pair_count": 2,
        "hyperliquid_parity_row_count": 2,
        "hyperliquid_parity_opportunity_count": 1,
        "hyperliquid_parity_opportunity_type_counts": {"buy_all_underround": 1},
        "hyperliquid_parity_max_after_cost_edge_bps": 123.4,
        "hyperliquid_parity_total_opportunity_capacity_notional": 17.5,
        "hyperliquid_parity_max_opportunity_capacity_notional": 17.5,
        "hyperliquid_parity_blocked_count": 1,
        "hyperliquid_parity_blocked_reason_counts": {"stale_quote": 1},
        "hyperliquid_parity_blocked_capacity_notional_min": 2.25,
        "hyperliquid_parity_blocked_capacity_notional_max": 2.25,
        "candidate_rows": 5,
        "preferred_next_research_track": "single_venue_first",
        "cross_venue_still_required_for_locked_arbitrage": True,
    }
    review = summary["decision_review"]
    assert summary["cross_venue_outcome_arbitrage"]["non_exact_reason_samples"]["missing_underlying"][0]["right"]["underlying"] is None
    assert review["overcaution_audit_candidates"] == [
        "would_pass_if_exactness_parser_repaired",
        "would_pass_if_probability_provenance_available",
        "would_pass_if_fee_verified",
        "would_pass_if_fresh_reprobe_available",
        "would_pass_if_fill_replay_available",
    ]
    assert review["counterfactuals_not_for_runtime_policy"] is True
    assert review["can_tune_observe_thresholds"] is False
    single_venue_review = summary["single_venue_paper_review"]
    assert single_venue_review["status"] == "blocked_before_single_venue_paper_funnel_review"
    assert single_venue_review["can_review_single_venue_paper_funnel"] is False
    assert single_venue_review["live_execution_authorized"] is False
    assert single_venue_review["paper_execution_authorized"] is False
    assert single_venue_review["blockers"] == [
        "polymarket_outcome_parity_evidence_incomplete",
        "hyperliquid_parity_blockers_present",
        "single_venue_quote_book_freshness_not_ready",
        "single_venue_execution_replay_no_fill_qualified_rows",
    ]
    assert single_venue_review["recommended_next_action"] == "fix_single_venue_book_quality"
    assert single_venue_review["blocker_details"]["polymarket_outcome_parity_evidence_incomplete"] == {
        "artifact_present": True,
        "evidence_quality_ready": False,
        "evidence_quality_blocked_count": 1,
        "evidence_issue_counts": {"zero_or_missing_book_depth": 1},
    }
    assert single_venue_review["blocker_details"]["single_venue_quote_book_freshness_not_ready"] == {
        "quote_book_freshness_ready": False,
        "quote_book_freshness_row_issue_counts": {"stale_provider_book_timestamp": 4},
        "shadow_quote_freshness_blocked_count": 0,
    }
    assert summary["single_venue_evidence_quality"] == {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "polymarket_outcome_parity_artifact_present": True,
        "polymarket_outcome_parity_rows": 4,
        "polymarket_outcome_parity_market_count": 3,
        "polymarket_outcome_parity_underround_count": 3,
        "polymarket_outcome_parity_overround_count": 1,
        "polymarket_outcome_parity_max_abs_gap_bps": 140.0,
        "polymarket_outcome_parity_total_book_depth_notional": 33.5,
        "polymarket_outcome_parity_max_book_depth_notional": 15.0,
        "polymarket_outcome_parity_source_type_counts": {"gamma_recent_event": 3, "primary": 1},
        "polymarket_outcome_parity_scanned_rows": 8,
        "polymarket_outcome_parity_scanned_market_count": 4,
        "polymarket_outcome_parity_no_edge_row_count": 4,
        "polymarket_outcome_parity_no_edge_reason_counts": {"below_min_edge_threshold": 3, "zero_executable_parity_gap": 1},
        "polymarket_outcome_parity_scan_max_abs_gap_bps": 140.0,
        "polymarket_outcome_parity_scan_total_book_depth_notional": 67.0,
        "polymarket_outcome_parity_scan_source_type_counts": {"gamma_recent_event": 6, "primary": 2},
        "polymarket_outcome_parity_evidence_quality_ready": False,
        "polymarket_outcome_parity_evidence_quality_ready_count": 3,
        "polymarket_outcome_parity_evidence_quality_blocked_count": 1,
        "polymarket_outcome_parity_evidence_issue_counts": {"zero_or_missing_book_depth": 1},
        "hyperliquid_parity_opportunity_count": 1,
        "hyperliquid_parity_opportunity_type_counts": {"buy_all_underround": 1},
        "hyperliquid_parity_max_after_cost_edge_bps": 123.4,
        "hyperliquid_parity_total_opportunity_capacity_notional": 17.5,
        "hyperliquid_parity_max_opportunity_capacity_notional": 17.5,
        "hyperliquid_parity_blocked_reason_counts": {"stale_quote": 1},
        "hyperliquid_parity_blocked_capacity_notional_min": 2.25,
        "hyperliquid_parity_blocked_capacity_notional_max": 2.25,
        "candidate_rows": 5,
        "paper_trade_authorized": False,
        "live_execution_authorized": False,
    }


def test_single_venue_paper_review_handles_no_candidates_and_ready_cases(tmp_path) -> None:
    module = _load_module()

    blocked = module.build_summary(tmp_path)["single_venue_paper_review"]
    assert blocked["status"] == "blocked_before_single_venue_paper_funnel_review"
    assert blocked["blockers"] == [
        "no_single_venue_candidates",
        "single_venue_quote_book_freshness_not_ready",
        "single_venue_execution_replay_no_fill_qualified_rows",
    ]
    assert blocked["recommended_next_action"] == "expand_single_venue_discovery"
    assert blocked["blocker_details"] == {
        "no_single_venue_candidates": {
            "candidate_rows": 0,
            "polymarket_outcome_parity_rows": 0,
            "hyperliquid_parity_opportunity_count": 0,
        },
        "single_venue_quote_book_freshness_not_ready": {
            "quote_book_freshness_ready": False,
            "quote_book_freshness_row_issue_counts": {},
            "shadow_quote_freshness_blocked_count": 0,
        },
        "single_venue_execution_replay_no_fill_qualified_rows": {
            "execution_replay_total_count": 0,
            "execution_replay_fill_qualified_count": 0,
        },
    }

    (tmp_path / "cycle-8.json").write_text(
        json.dumps(
            {
                "polymarket_outcome_parity_scanned_row_count": 2,
                "polymarket_outcome_parity_scanned_market_count": 1,
                "polymarket_outcome_parity_no_edge_row_count": 2,
                "polymarket_outcome_parity_no_edge_reason_counts": {"zero_executable_parity_gap": 2},
                "polymarket_outcome_parity_scan_max_abs_gap_bps": 0.0,
                "quote_book_freshness_ready": True,
                "proposed": 3,
                "rejected": 3,
                "promoted": 0,
                "scan_family_counts": {"orderbook_imbalance_reversion": 2, "spread_dislocation_mean_reversion": 1},
                "rejection_diagnostics_governance_reason_counts": {"regime_halt": 3, "robustness_failed": 2},
                "rejection_diagnostics_promotion_block_reason_counts": {"forecast_global_shadow_not_accepted": 3},
                "advisory_forecast_probability_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 3},
                "phase4_ev_blocker_counts": {"missing_fee_model": 3, "missing_quote_freshness": 2},
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )
    no_edge_summary = module.build_summary(tmp_path)
    no_edge = no_edge_summary["single_venue_paper_review"]
    assert no_edge_summary["single_venue_inefficiency"]["polymarket_outcome_parity_no_edge_reason_counts"] == {
        "zero_executable_parity_gap": 2
    }
    assert no_edge["blockers"] == [
        "no_single_venue_candidates",
        "polymarket_outcome_parity_scan_no_edge",
    ]
    assert no_edge["recommended_next_action"] == "expand_or_recalibrate_polymarket_parity_discovery"
    assert no_edge["blocker_details"]["polymarket_outcome_parity_scan_no_edge"] == {
        "scanned_rows": 2,
        "scanned_market_count": 1,
        "no_edge_row_count": 2,
        "no_edge_reason_counts": {"zero_executable_parity_gap": 2},
        "scan_max_abs_gap_bps": 0.0,
        "scan_total_book_depth_notional": 0.0,
    }
    profit_research = no_edge_summary["profit_blocker_research"]
    assert profit_research["advisory_only"] is True
    assert profit_research["not_for_runtime_policy"] is True
    fresh_analysis = no_edge_summary["fresh_cycle_analysis"]
    assert fresh_analysis["advisory_only"] is True
    assert fresh_analysis["not_for_runtime_policy"] is True
    assert fresh_analysis["single_venue"]["pm_no_edge_reason_counts"] == {"zero_executable_parity_gap": 2}
    assert "stop_tuning_pm_outcome_parity_thresholds_until_nonzero_gap_seen" in fresh_analysis[
        "recommended_next_actions"
    ]
    assert "expand_same_venue_discovery_beyond_binary_complement_parity" in fresh_analysis[
        "recommended_next_actions"
    ]
    same_venue_audit = no_edge_summary["same_venue_candidate_audit"]
    assert same_venue_audit["advisory_only"] is True
    assert same_venue_audit["not_for_runtime_policy"] is True
    assert same_venue_audit["candidate_counts"] == {"proposed": 3, "rejected": 3, "promoted": 0}
    assert same_venue_audit["family_counts"] == {
        "orderbook_imbalance_reversion": 2,
        "spread_dislocation_mean_reversion": 1,
    }
    assert same_venue_audit["governance_blocker_counts"] == {"regime_halt": 3, "robustness_failed": 2}
    assert same_venue_audit["economics_blocker_counts"] == {"missing_fee_model": 3, "missing_quote_freshness": 2}
    assert same_venue_audit["monetization_next_action"] == "audit_candidate_governance_and_economics_before_paper_funnel"
    assert profit_research["blocker_assessments"]["no_single_venue_candidates"]["verdict"] == (
        "real_profit_blocker"
    )
    assert profit_research["blocker_assessments"]["polymarket_outcome_parity_scan_no_edge"]["verdict"] == (
        "real_for_current_pm_parity_definition"
    )
    assert "cross_venue_decision_review_blockers" in profit_research["likely_overcautious_for_single_venue_first"]
    (tmp_path / "cycle-8.json").unlink()

    (tmp_path / "cycle-8-legacy.json").write_text(
        json.dumps(
            {
                "polymarket_outcome_parity_scanned_row_count": 2,
                "polymarket_outcome_parity_scanned_market_count": 1,
                "polymarket_outcome_parity_no_edge_row_count": 2,
                "polymarket_outcome_parity_scan_max_abs_gap_bps": 0.0,
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )
    legacy_no_edge_summary = module.build_summary(tmp_path)
    assert legacy_no_edge_summary["cycle_summary"]["polymarket_outcome_parity_no_edge_reason_counts"] == {
        "legacy_zero_executable_parity_gap": 2
    }
    assert legacy_no_edge_summary["single_venue_paper_review"]["recommended_next_action"] == (
        "expand_or_recalibrate_polymarket_parity_discovery"
    )
    (tmp_path / "cycle-8-legacy.json").unlink()

    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "scan_family_counts": {"outcome_parity_mispricing": 1},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )
    missing_artifact = module.build_summary(tmp_path)["single_venue_paper_review"]
    assert missing_artifact["blockers"] == ["polymarket_outcome_parity_evidence_incomplete"]
    assert missing_artifact["recommended_next_action"] == "fix_single_venue_book_quality"

    (tmp_path / "polymarket-outcome-parity-cycle-10.json").write_text(
        json.dumps({"schema": "polymarket_outcome_parity_v1_legacy"}),
        encoding="utf-8",
    )
    legacy_artifact_missing_quality = module.build_summary(tmp_path)["single_venue_paper_review"]
    assert legacy_artifact_missing_quality["blockers"] == ["polymarket_outcome_parity_evidence_incomplete"]
    assert legacy_artifact_missing_quality["recommended_next_action"] == "fix_single_venue_book_quality"

    (tmp_path / "polymarket-outcome-parity-cycle-11.json").write_text(
        json.dumps(
            {
                "row_count": 1,
                "market_count": 1,
                "underround_count": 1,
                "overround_count": 0,
                "max_abs_gap_bps": 42.0,
                "evidence_quality_ready": True,
                "evidence_quality_ready_count": 1,
                "evidence_quality_blocked_count": 0,
                "evidence_issue_counts": {},
            }
        ),
        encoding="utf-8",
    )
    ready = module.build_summary(tmp_path)["single_venue_paper_review"]
    assert ready["status"] == "ready_for_single_venue_paper_funnel_review"
    assert ready["can_review_single_venue_paper_funnel"] is True
    assert ready["paper_execution_authorized"] is False
    assert ready["blockers"] == []
    assert ready["recommended_next_action"] == "review_single_venue_paper_funnel_advisory_only"

    (tmp_path / "cycle-12.json").write_text(
        json.dumps(
            {
                "scan_family_counts": {"outcome_parity_mispricing": 1},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 1,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )
    unexpected_live = module.build_summary(tmp_path)["single_venue_paper_review"]
    assert unexpected_live["blockers"] == ["unexpected_live_execution_activity"]
    assert unexpected_live["recommended_next_action"] == "investigate_unexpected_live_execution_activity"


def test_money_readiness_snapshot_decision_review_allows_observe_tuning_only_when_evidence_ready(tmp_path) -> None:
    (tmp_path / "cross-venue-outcome-arbitrage-cycle-9.json").write_text(
        json.dumps({"exact_pair_count": 7, "fee_provenance_ready": True, "fee_provenance_blocked_count": 0}),
        encoding="utf-8",
    )
    (tmp_path / "cross-venue-ev-cycle-9.json").write_text(
        json.dumps({"ev_available_count": 5, "positive_after_cost_count": 2, "requires_fee_provenance": True}),
        encoding="utf-8",
    )
    (tmp_path / "hyperliquid-probability-cycle-9.json").write_text(
        json.dumps({"available_count": 5, "probability_provenance_ready_count": 5}),
        encoding="utf-8",
    )
    (tmp_path / "cycle-9.json").write_text(
        json.dumps(
            {
                "quote_book_freshness_ready": True,
                "execution_replay_total_count": 5,
                "execution_replay_fill_qualified_count": 5,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-9.json").write_text(
        json.dumps({"summary": {"execution_replay_quote_freshness_blocked_count": 0}}),
        encoding="utf-8",
    )

    review = _load_module().build_summary(tmp_path)["decision_review"]

    assert review["status"] == "ready_for_observe_tuning_review"
    assert review["can_tune_observe_thresholds"] is True
    assert review["can_review_for_paper_monetization"] is True
    assert review["live_execution_authorized"] is False
    assert review["blockers"] == []
    assert review["recommended_next_action"] == "review_thresholds_in_advisory_mode_only"


def test_single_venue_economics_governance_funnel_blocks_reprobe_until_skeleton_complete(tmp_path) -> None:
    (tmp_path / "cycle-13.json").write_text(
        json.dumps(
            {
                "cycle_id": 13,
                "proposed": 5,
                "rejected": 5,
                "promoted": 0,
                "scan_family_counts": {
                    "orderbook_imbalance_reversion": 3,
                    "spread_dislocation_mean_reversion": 2,
                },
                "rejection_diagnostics_governance_reason_counts": {
                    "regime_halt": 5,
                    "robustness_failed": 4,
                },
                "rejection_diagnostics_promotion_block_reason_counts": {
                    "forecast_global_shadow_not_accepted": 5,
                },
                "advisory_forecast_probability_unavailable_reason_counts": {
                    "no_accepted_forecast_scorecard_segments": 5,
                },
                "phase4_ev_blocker_counts": {
                    "missing_fee_model": 5,
                    "missing_capacity": 4,
                    "missing_probability": 5,
                    "missing_adverse_selection_cost": 3,
                    "missing_quote_freshness": 5,
                },
                "quote_book_freshness_ready": False,
                "quote_book_freshness_row_issue_counts": {"stale_quote_book_timestamp": 2},
                "execution_replay_fill_qualified_count": 0,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["advisory_only"] is True
    assert funnel["not_for_runtime_policy"] is True
    assert funnel["paper_execution_authorized"] is False
    assert funnel["live_execution_authorized"] is False
    assert funnel["candidate_counts"] == {"proposed": 5, "rejected": 5, "promoted": 0}
    assert funnel["paper_review_candidate_limit"] == 3
    assert funnel["candidate_level_economics_completeness"] == {
        "fee_model": {"complete": False, "missing_count": 5},
        "capacity": {"complete": False, "missing_count": 4},
        "probability": {"complete": False, "missing_count": 5},
        "adverse_selection_cost": {"complete": False, "missing_count": 3},
        "quote_freshness": {"complete": False, "missing_count": 5},
        "fill_replay_eligibility": {"complete": False, "missing_count": 5},
    }
    assert funnel["fresh_quote_reprobe_eligible"] is False
    assert funnel["fill_replay_eligible"] is False
    assert funnel["paper_review_ready"] is False
    assert funnel["top_blocker_groups"] == {
        "governance": {"regime_halt": 5, "robustness_failed": 4},
        "promotion": {"forecast_global_shadow_not_accepted": 5},
        "forecast_probability": {"no_accepted_forecast_scorecard_segments": 5},
        "economics": {
            "missing_fee_model": 5,
            "missing_probability": 5,
            "missing_quote_freshness": 5,
            "missing_capacity": 4,
            "missing_adverse_selection_cost": 3,
        },
        "freshness": {"stale_quote_book_timestamp": 2},
        "replay": {"missing_fill_qualified_replay": 5},
    }
    assert funnel["family_readiness_rows"] == [
        {
            "family": "orderbook_imbalance_reversion",
            "candidate_count": 3,
            "paper_review_candidate": False,
            "primary_blocker": "governance:regime_halt",
            "economics_skeleton_complete": False,
        },
        {
            "family": "spread_dislocation_mean_reversion",
            "candidate_count": 2,
            "paper_review_candidate": False,
            "primary_blocker": "governance:regime_halt",
            "economics_skeleton_complete": False,
        },
    ]
    assert funnel["recommended_next_action"] == "classify_governance_and_economics_blockers_before_reprobe"


def test_single_venue_economics_governance_funnel_fails_closed_on_safety_and_freshness_anomalies(
    tmp_path,
) -> None:
    (tmp_path / "cycle-14.json").write_text(
        json.dumps(
            {
                "cycle_id": 14,
                "proposed": 2,
                "rejected": 0,
                "promoted": 2,
                "scan_family_counts": {"orderbook_imbalance_reversion": 2},
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "quote_book_freshness_row_issue_counts": {"stale_quote_book_timestamp": 1},
                "execution_replay_fill_qualified_count": 2,
                "live_submit_attempts_in_cycle": 1,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["candidate_level_economics_completeness"]["quote_freshness"] == {
        "complete": False,
        "missing_count": 2,
    }
    assert funnel["top_blocker_groups"]["safety"] == {"unexpected_live_execution_activity": 1}
    assert funnel["fresh_quote_reprobe_eligible"] is False
    assert funnel["fill_replay_eligible"] is False
    assert funnel["paper_review_ready"] is False
    assert funnel["recommended_next_action"] == "investigate_unexpected_live_execution_activity"


def test_single_venue_economics_governance_funnel_completeness_uses_full_blocker_counts(tmp_path) -> None:
    (tmp_path / "cycle-15.json").write_text(
        json.dumps(
            {
                "cycle_id": 15,
                "proposed": 2,
                "rejected": 0,
                "promoted": 2,
                "scan_family_counts": {"orderbook_imbalance_reversion": 2},
                "phase4_ev_blocker_counts": {
                    "other_blocker_a": 10,
                    "other_blocker_b": 9,
                    "other_blocker_c": 8,
                    "other_blocker_d": 7,
                    "other_blocker_e": 6,
                    "missing_fee_model": 1,
                },
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 2,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert "missing_fee_model" not in funnel["top_blocker_groups"]["economics"]
    assert funnel["candidate_level_economics_completeness"]["fee_model"] == {
        "complete": False,
        "missing_count": 1,
    }
    assert funnel["fresh_quote_reprobe_eligible"] is False
    assert funnel["recommended_next_action"] == "classify_governance_and_economics_blockers_before_reprobe"


def test_single_venue_economics_governance_funnel_exposes_candidate_readiness_rows(tmp_path) -> None:
    (tmp_path / "cycle-16.json").write_text(
        json.dumps(
            {
                "cycle_id": 16,
                "proposed": 2,
                "rejected": 2,
                "promoted": 0,
                "scan_family_counts": {"orderbook_imbalance_reversion": 2},
                "candidate_evidence_available": True,
                "candidate_evidence_count": 2,
                "candidate_evidence_truncated": False,
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-a",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "decision": "reject",
                        "governance_reasons": ["regime_halt"],
                        "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
                        "adjusted_validation_score": 0.73,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": ["missing_fee_model", "missing_capacity"],
                            "economics_evidence_complete": False,
                            "quote_freshness_ready": False,
                            "net_ev_bps": None,
                            "capacity_notional": None,
                        },
                    },
                    {
                        "candidate_key": "candidate-b",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m2",
                        "token_id": "t2",
                        "trade_side": "sell",
                        "decision": "reject",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.81,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": ["missing_probability"],
                            "economics_evidence_complete": False,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 12.5,
                            "capacity_notional": 100.0,
                        },
                    },
                ],
                "phase4_ev_blocker_counts": {"missing_probability": 1, "missing_fee_model": 1, "missing_capacity": 1},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 0,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["candidate_identity"] == {
        "available": True,
        "row_count": 2,
        "truncated": False,
        "source": "cycle.candidate_evidence",
    }
    assert funnel["candidate_readiness_rows"] == [
        {
            "candidate_key": "candidate-b",
            "family": "orderbook_imbalance_reversion",
            "market_id": "m2",
            "token_id": "t2",
            "trade_side": "sell",
            "paper_review_candidate": False,
            "primary_blocker": "economics:missing_probability",
            "economics_skeleton_complete": False,
            "quote_freshness_ready": True,
            "fresh_quote_reprobe_candidate": False,
            "fill_replay_eligible": False,
            "evidence_lineage_complete": False,
            "adjusted_validation_score": 0.81,
            "net_ev_bps": 12.5,
            "capacity_notional": 100.0,
        },
        {
            "candidate_key": "candidate-a",
            "family": "orderbook_imbalance_reversion",
            "market_id": "m1",
            "token_id": "t1",
            "trade_side": "buy",
            "paper_review_candidate": False,
            "primary_blocker": "governance:regime_halt",
            "economics_skeleton_complete": False,
            "quote_freshness_ready": False,
            "fresh_quote_reprobe_candidate": False,
            "fill_replay_eligible": False,
            "evidence_lineage_complete": False,
            "adjusted_validation_score": 0.73,
            "net_ev_bps": None,
            "capacity_notional": None,
        },
    ]


def test_single_venue_economics_governance_funnel_requires_explicit_candidate_economics_complete(
    tmp_path,
) -> None:
    (tmp_path / "cycle-17.json").write_text(
        json.dumps(
            {
                "cycle_id": 17,
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "candidate_evidence_available": True,
                "candidate_evidence_count": 1,
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-missing-explicit-economics",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "adjusted_validation_score": 0.9,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": [],
                            "economics_evidence_complete": False,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 20.0,
                            "capacity_notional": 50.0,
                        },
                    }
                ],
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    row = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"][
        "candidate_readiness_rows"
    ][0]

    assert row["economics_skeleton_complete"] is False
    assert row["primary_blocker"] == "economics:economics_evidence_incomplete"
    assert row["paper_review_candidate"] is False


def test_single_venue_economics_governance_funnel_allows_reprobe_for_complete_stale_candidate(
    tmp_path,
) -> None:
    (tmp_path / "cycle-18.json").write_text(
        json.dumps(
            {
                "cycle_id": 18,
                "proposed": 2,
                "rejected": 2,
                "promoted": 0,
                "scan_family_counts": {"orderbook_imbalance_reversion": 2},
                "candidate_evidence_available": True,
                "candidate_evidence_count": 2,
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-ready-for-reprobe",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.93,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": ["stale_quote_freshness"],
                            "economics_evidence_complete": True,
                            "quote_freshness_ready": False,
                            "net_ev_bps": 31.5,
                            "capacity_notional": 75.0,
                        },
                    },
                    {
                        "candidate_key": "candidate-incomplete-economics",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m2",
                        "token_id": "t2",
                        "trade_side": "sell",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.91,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": ["missing_probability"],
                            "economics_evidence_complete": False,
                            "quote_freshness_ready": False,
                            "net_ev_bps": None,
                            "capacity_notional": None,
                        },
                    },
                ],
                "phase4_ev_blocker_counts": {"missing_quote_freshness": 1, "missing_probability": 1},
                "quote_book_freshness_ready": False,
                "execution_replay_fill_qualified_count": 0,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["fresh_quote_reprobe_eligible"] is True
    assert funnel["fill_replay_eligible"] is False
    assert funnel["recommended_next_action"] == "run_fresh_quote_reprobe_for_complete_economics_candidates"
    assert funnel["fresh_quote_reprobe_gate"] == {
        "eligible": True,
        "candidate_count": 1,
        "candidate_limit": 3,
        "candidate_keys": ["candidate-ready-for-reprobe"],
        "blocked_reason_counts": {"incomplete_economics": 1},
    }
    ready_row = funnel["candidate_readiness_rows"][0]
    assert ready_row["candidate_key"] == "candidate-ready-for-reprobe"
    assert ready_row["fresh_quote_reprobe_candidate"] is True
    assert ready_row["primary_blocker"] == "freshness:quote_freshness_not_ready"
    assert ready_row["paper_review_candidate"] is False



def test_single_venue_economics_governance_funnel_requires_fill_replay_before_paper_shortlist(
    tmp_path,
) -> None:
    (tmp_path / "cycle-19.json").write_text(
        json.dumps(
            {
                "cycle_id": 19,
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "candidate_evidence_available": True,
                "candidate_evidence_count": 1,
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-fresh-no-replay",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.94,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": [],
                            "economics_evidence_complete": True,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 25.0,
                            "capacity_notional": 80.0,
                        },
                    }
                ],
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 0,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["fresh_quote_reprobe_eligible"] is False
    assert funnel["fill_replay_gate"] == {
        "eligible": False,
        "fill_qualified_count": 0,
        "candidate_limit": 3,
        "candidate_keys": [],
        "blocked_reason_counts": {"missing_fill_qualified_replay": 1},
    }
    assert funnel["fill_replay_eligible"] is False
    assert funnel["paper_review_ready"] is False
    assert funnel["paper_review_shortlist"] == {
        "ready": False,
        "candidate_limit": 3,
        "candidate_count": 0,
        "candidates": [],
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    assert funnel["candidate_readiness_rows"][0]["primary_blocker"] == "replay:fill_qualified_replay_missing"
    assert funnel["recommended_next_action"] == "add_fill_qualified_replay_for_fresh_candidates"



def test_single_venue_economics_governance_funnel_requires_candidate_identity_for_paper_shortlist(
    tmp_path,
) -> None:
    (tmp_path / "cycle-21.json").write_text(
        json.dumps(
            {
                "cycle_id": 21,
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "candidate_evidence_available": True,
                "candidate_evidence_count": 1,
                "candidate_evidence": [
                    {
                        "candidate_key": {"bad": "key"},
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.94,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": [],
                            "economics_evidence_complete": True,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 25.0,
                            "capacity_notional": 80.0,
                        },
                    }
                ],
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["candidate_readiness_rows"][0]["primary_blocker"] == "identity:missing_candidate_key"
    assert funnel["candidate_readiness_rows"][0]["paper_review_candidate"] is False
    assert funnel["paper_review_shortlist"]["candidates"] == []
    assert funnel["paper_review_ready"] is False


def test_single_venue_economics_governance_funnel_builds_paper_only_shortlist_when_fill_ready(
    tmp_path,
) -> None:
    candidates = []
    for index, score in enumerate((0.91, 0.95, 0.93, 0.89), start=1):
        candidates.append(
            {
                "candidate_key": f"candidate-ready-{index}",
                "family": "orderbook_imbalance_reversion",
                "market_id": f"m{index}",
                "token_id": f"t{index}",
                "trade_side": "buy",
                "governance_reasons": [],
                "promotion_block_reasons": [],
                "adjusted_validation_score": score,
                "paper_funnel_authorized": True,
                "expected_value_diagnostics": {
                    "economic_input_blockers": [],
                    "economics_evidence_complete": True,
                    "quote_freshness_ready": True,
                    "net_ev_bps": 20.0 + index,
                    "capacity_notional": 100.0 + index,
                },
            }
        )
    (tmp_path / "cycle-20.json").write_text(
        json.dumps(
            {
                "cycle_id": 20,
                "proposed": 4,
                "rejected": 0,
                "promoted": 4,
                "scan_family_counts": {"orderbook_imbalance_reversion": 4},
                "candidate_evidence_available": True,
                "candidate_evidence_count": 4,
                "candidate_evidence": candidates,
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 4,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
            }
        ),
        encoding="utf-8",
    )

    funnel = _load_module().build_summary(tmp_path)["single_venue_economics_governance_funnel"]

    assert funnel["fill_replay_gate"] == {
        "eligible": True,
        "fill_qualified_count": 4,
        "candidate_limit": 3,
        "candidate_keys": ["candidate-ready-2", "candidate-ready-3", "candidate-ready-1"],
        "blocked_reason_counts": {},
    }
    assert funnel["paper_review_ready"] is True
    assert funnel["paper_review_shortlist"] == {
        "ready": True,
        "candidate_limit": 3,
        "candidate_count": 3,
        "candidates": [
            {
                "candidate_key": "candidate-ready-2",
                "family": "orderbook_imbalance_reversion",
                "market_id": "m2",
                "token_id": "t2",
                "trade_side": "buy",
                "net_ev_bps": 22.0,
                "capacity_notional": 102.0,
                "adjusted_validation_score": 0.95,
            },
            {
                "candidate_key": "candidate-ready-3",
                "family": "orderbook_imbalance_reversion",
                "market_id": "m3",
                "token_id": "t3",
                "trade_side": "buy",
                "net_ev_bps": 23.0,
                "capacity_notional": 103.0,
                "adjusted_validation_score": 0.93,
            },
            {
                "candidate_key": "candidate-ready-1",
                "family": "orderbook_imbalance_reversion",
                "market_id": "m1",
                "token_id": "t1",
                "trade_side": "buy",
                "net_ev_bps": 21.0,
                "capacity_notional": 101.0,
                "adjusted_validation_score": 0.91,
            },
        ],
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    assert funnel["recommended_next_action"] == "build_paper_only_shortlist_review_package"


def test_paper_only_monetization_shortlist_package_requires_a1_a5_complete_evidence(tmp_path) -> None:
    candidates = []
    for index, score in enumerate((0.91, 0.95, 0.93, 0.89), start=1):
        candidates.append(
            {
                "candidate_key": f"candidate-ready-{index}",
                "family": "orderbook_imbalance_reversion",
                "market_id": f"m{index}",
                "token_id": f"t{index}",
                "trade_side": "buy",
                "governance_reasons": [],
                "promotion_block_reasons": [],
                "adjusted_validation_score": score,
                "paper_funnel_authorized": True,
                "evidence_lineage_complete": True,
                "expected_value_diagnostics": {
                    "economic_input_blockers": [],
                    "economics_evidence_complete": True,
                    "quote_freshness_ready": True,
                    "net_ev_bps": 20.0 + index,
                    "capacity_notional": 100.0 + index,
                },
            }
        )
    (tmp_path / "cycle-61.json").write_text(
        json.dumps(
            {
                "cycle_id": 61,
                "proposed": 4,
                "rejected": 0,
                "promoted": 4,
                "scan_family_counts": {"orderbook_imbalance_reversion": 4},
                "candidate_evidence": candidates,
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 4,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "oos_window_stability": {
                    "schema_version": "oos_window_stability_v1",
                    "rows": [
                        {
                            "segment": "orderbook_imbalance_reversion",
                            "horizon": "30m",
                            "stability_label": "stable_positive",
                            "paper_execution_authorized": True,
                            "live_execution_authorized": True,
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "broad-same-venue-reprobe-cycle-61.json").write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "candidate_key": f"candidate-ready-{index}",
                        "fair_value_probability_provenance_ready": True,
                        "fair_value_probability": 0.55,
                        "after_cost_edge_positive": True,
                        "net_after_cost_edge_bps": 10.0 + index,
                        "fill_realism_label": "capacity_supported",
                        "capacity_depth_notional": 200.0 + index,
                        "fill_ratio": 1.0,
                        "depth_utilization": 0.25,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                    for index in range(1, 5)
                ],
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            }
        ),
        encoding="utf-8",
    )

    package = _load_module().build_summary(tmp_path)["paper_only_monetization_shortlist_package"]

    assert package["ready"] is True
    assert package["candidate_limit"] == 3
    assert package["candidate_count"] == 3
    assert [row["candidate_key"] for row in package["candidates"]] == [
        "candidate-ready-2",
        "candidate-ready-3",
        "candidate-ready-1",
    ]
    assert package["blocker_counts"] == {}
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["candidates"][0]["paper_execution_authorized"] is False
    assert package["candidates"][0]["live_execution_authorized"] is False
    assert "explicit_user_approval_required_for_separate_tiny_live_canary_package" in package["why_not_live"]


def test_paper_only_monetization_shortlist_package_blocks_incomplete_evidence(tmp_path) -> None:
    (tmp_path / "cycle-62.json").write_text(
        json.dumps(
            {
                "cycle_id": 62,
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-blocked",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.9,
                        "paper_funnel_authorized": True,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": [],
                            "economics_evidence_complete": True,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 20.0,
                            "capacity_notional": 100.0,
                        },
                    }
                ],
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "oos_window_stability": {"rows": []},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "broad-same-venue-reprobe-cycle-62.json").write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "candidate_key": "candidate-blocked",
                        "after_cost_edge_positive": True,
                        "net_after_cost_edge_bps": 25.0,
                        "fill_realism_label": "capacity_constrained",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    package = _load_module().build_summary(tmp_path)["paper_only_monetization_shortlist_package"]

    assert package["ready"] is False
    assert package["candidate_count"] == 0
    assert package["blocker_counts"] == {
        "evidence_lineage_incomplete": 1,
        "fill_capacity_proof_missing": 1,
        "oos_stability_missing": 1,
        "strict_probability_fv_missing": 1,
    }
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_paper_only_monetization_shortlist_package_blocks_malformed_capacity_proof(tmp_path) -> None:
    (tmp_path / "cycle-63.json").write_text(
        json.dumps(
            {
                "cycle_id": 63,
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-malformed-capacity",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.9,
                        "paper_funnel_authorized": True,
                        "evidence_lineage_complete": True,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": [],
                            "economics_evidence_complete": True,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 20.0,
                            "capacity_notional": 100.0,
                        },
                    }
                ],
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "oos_window_stability": {
                    "rows": [
                        {
                            "segment": "orderbook_imbalance_reversion",
                            "horizon": "30m",
                            "stability_label": "stable_positive",
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "broad-same-venue-reprobe-cycle-63.json").write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "candidate_key": "candidate-malformed-capacity",
                        "fair_value_probability_provenance_ready": True,
                        "fair_value_probability": 0.55,
                        "after_cost_edge_positive": True,
                        "net_after_cost_edge_bps": 25.0,
                        "fill_realism_label": "capacity_supported",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    package = _load_module().build_summary(tmp_path)["paper_only_monetization_shortlist_package"]

    assert package["ready"] is False
    assert package["candidate_count"] == 0
    assert package["blocker_counts"] == {"fill_capacity_proof_missing": 1}
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_paper_only_monetization_shortlist_package_blocks_non_finite_numeric_proof(tmp_path) -> None:
    (tmp_path / "cycle-64.json").write_text(
        json.dumps(
            {
                "cycle_id": 64,
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "candidate_evidence": [
                    {
                        "candidate_key": "candidate-non-finite",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "adjusted_validation_score": 0.9,
                        "paper_funnel_authorized": True,
                        "evidence_lineage_complete": True,
                        "expected_value_diagnostics": {
                            "economic_input_blockers": [],
                            "economics_evidence_complete": True,
                            "quote_freshness_ready": True,
                            "net_ev_bps": 20.0,
                            "capacity_notional": 100.0,
                        },
                    }
                ],
                "phase4_ev_blocker_counts": {},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "oos_window_stability": {
                    "rows": [{"segment": "orderbook_imbalance_reversion", "stability_label": "stable_positive"}]
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "broad-same-venue-reprobe-cycle-64.json").write_text(
        json.dumps(
            {
                "rows": [
                    {
                        "candidate_key": "candidate-non-finite",
                        "fair_value_probability_provenance_ready": True,
                        "fair_value_probability": float("nan"),
                        "after_cost_edge_positive": True,
                        "net_after_cost_edge_bps": 25.0,
                        "fill_realism_label": "capacity_supported",
                        "capacity_depth_notional": 100.0,
                        "fill_ratio": float("inf"),
                        "depth_utilization": 0.5,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    package = _load_module().build_summary(tmp_path)["paper_only_monetization_shortlist_package"]

    assert package["ready"] is False
    assert package["candidate_count"] == 0
    assert package["blocker_counts"] == {
        "fill_capacity_proof_missing": 1,
        "strict_probability_fv_missing": 1,
    }


def test_money_readiness_snapshot_surfaces_prediction_market_alpha_map_shortlist(tmp_path) -> None:
    (tmp_path / "prediction-market-alpha-map-cycle-42.json").write_text(
        json.dumps(
            {
                "candidate_count": 2,
                "paper_review_candidate_count": 1,
                "blocked_candidate_count": 1,
                "top_alpha_score": 3.42,
                "blocker_counts": {"missing_risk_terms": 1},
                "paper_review_shortlist": {
                    "ready": True,
                    "candidate_limit": 3,
                    "candidate_count": 1,
                    "candidates": [
                        {
                            "candidate_key": "top",
                            "alpha_score": 3.42,
                            "paper_execution_authorized": False,
                            "live_execution_authorized": True,
                        }
                    ],
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                },
                "falsified_no_edge_state": {
                    "no_edge_count": 2,
                    "no_edge_reason_counts": {"true_no_model_edge_after_costs": 2},
                },
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    alpha_map = summary["prediction_market_alpha_map"]
    assert summary["latest_artifacts"]["prediction_market_alpha_map"] == "prediction-market-alpha-map-cycle-42.json"
    assert alpha_map["candidate_count"] == 2
    assert alpha_map["paper_review_shortlist"]["ready"] is True
    assert alpha_map["paper_review_shortlist"]["candidates"][0]["candidate_key"] == "top"
    assert alpha_map["paper_review_shortlist"]["candidates"][0]["paper_execution_authorized"] is False
    assert alpha_map["paper_review_shortlist"]["candidates"][0]["live_execution_authorized"] is False
    assert alpha_map["paper_review_shortlist"]["paper_execution_authorized"] is False
    assert alpha_map["paper_review_shortlist"]["live_execution_authorized"] is False
    assert alpha_map["falsified_no_edge_state"]["no_edge_count"] == 2


def test_money_readiness_snapshot_surfaces_broad_same_venue_candidates_without_paper_authorization(tmp_path) -> None:
    (tmp_path / "cycle-51.json").write_text(
        json.dumps(
            {
                "proposed_candidates": 4,
                "rejected_candidates": 4,
                "promoted_candidates": 0,
                "scan_family_counts": {"liquidity_vacuum_dislocation": 2, "orderbook_imbalance_reversion": 1},
                "quote_book_freshness_ready": False,
                "execution_replay_fill_qualified_count": 0,
                "candidate_evidence": [
                    {
                        "candidate_key": "stable-2",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m2",
                        "token_id": "t2",
                        "trade_side": "buy",
                        "source_type": "platform",
                        "adjusted_validation_score": 0.92,
                        "governance_reasons": ["regime_halt"],
                        "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
                        "expected_value_diagnostics": {
                            "economics_evidence_complete": False,
                            "economic_input_blockers": ["missing_probability", "missing_quote_freshness"],
                            "price": 0.42,
                            "spread_cost_bps": 9.0,
                        },
                    },
                    {
                        "candidate_key": "stable-1",
                        "family": "liquidity_vacuum_dislocation",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "sell",
                        "source_type": "official",
                        "adjusted_validation_score": 0.81,
                        "governance_reasons": ["robustness_failed"],
                        "promotion_block_reasons": [],
                        "expected_value_diagnostics": {
                            "economics_evidence_complete": False,
                            "economic_input_blockers": ["missing_capacity"],
                            "price": 0.12,
                            "spread_cost_bps": 12.0,
                        },
                    },
                    {
                        "candidate_key": 123,
                        "family": "liquidity_vacuum_dislocation",
                        "market_id": "bad",
                        "token_id": "bad-token",
                        "source_type": "official",
                        "adjusted_validation_score": 0.99,
                    },
                    {
                        "candidate_key": "media-row",
                        "family": "semantic_resolution_risk_monitor",
                        "market_id": "m3",
                        "token_id": "t3",
                        "source_type": "media_or_other",
                        "adjusted_validation_score": 0.95,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    broad = summary["broad_same_venue_discovery"]
    assert broad["candidate_count"] == 2
    assert broad["candidate_limit"] == 3
    assert broad["paper_execution_authorized"] is False
    assert broad["live_execution_authorized"] is False
    assert broad["source_type_counts"] == {"official": 1, "platform": 1}
    assert broad["blocked_reason_counts"] == {"missing_stable_identity": 1, "non_primary_public_source": 1}
    assert broad["reprobe_shortlist"]["ready"] is True
    assert broad["reprobe_shortlist"]["candidates"][0]["candidate_key"] == "stable-2"
    assert broad["reprobe_shortlist"]["candidates"][0]["paper_execution_authorized"] is False
    assert broad["reprobe_shortlist"]["candidates"][0]["live_execution_authorized"] is False
    assert summary["single_venue_inefficiency"]["candidate_rows"] == 0
    assert "no_single_venue_candidates" in summary["single_venue_paper_review"]["blockers"]
    assert summary["single_venue_paper_review"]["can_review_single_venue_paper_funnel"] is False


def test_broad_same_venue_discovery_complete_rows_do_not_enter_paper_funnel_without_authorization(tmp_path) -> None:
    (tmp_path / "cycle-52.json").write_text(
        json.dumps(
            {
                "proposed": 1,
                "rejected": 0,
                "promoted": 1,
                "scan_family_counts": {"orderbook_imbalance_reversion": 1},
                "quote_book_freshness_ready": True,
                "execution_replay_fill_qualified_count": 1,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "candidate_evidence": [
                    {
                        "candidate_key": "complete-broad-row",
                        "family": "orderbook_imbalance_reversion",
                        "market_id": "m1",
                        "token_id": "t1",
                        "trade_side": "buy",
                        "source_type": "official",
                        "adjusted_validation_score": 0.99,
                        "governance_reasons": [],
                        "promotion_block_reasons": [],
                        "expected_value_diagnostics": {
                            "economics_evidence_complete": True,
                            "economic_input_blockers": [],
                            "quote_freshness_ready": True,
                            "net_ev_bps": 25.0,
                            "capacity_notional": 200.0,
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)
    funnel = summary["single_venue_economics_governance_funnel"]

    assert summary["broad_same_venue_discovery"]["candidate_count"] == 1
    assert summary["broad_same_venue_discovery"]["reprobe_shortlist"]["ready"] is True
    assert funnel["paper_review_ready"] is False
    assert funnel["paper_review_shortlist"]["candidates"] == []
    assert funnel["candidate_readiness_rows"][0]["primary_blocker"] == "paper:paper_funnel_authorization_missing"
    assert funnel["paper_review_shortlist"]["paper_execution_authorized"] is False
    assert funnel["paper_review_shortlist"]["live_execution_authorized"] is False


def test_money_readiness_snapshot_surfaces_broad_same_venue_reprobe_artifact_fail_closed(tmp_path) -> None:
    (tmp_path / "broad-same-venue-reprobe-cycle-53.json").write_text(
        json.dumps(
            {
                "candidate_count": 2,
                "fresh_quote_candidate_count": 1,
                "blocked_candidate_count": 1,
                "fill_capacity_ready_count": 1,
                "fair_value_available_count": 1,
                "after_cost_edge_available_count": 1,
                "positive_after_cost_edge_count": 1,
                "capacity_supported_count": 1,
                "capacity_constrained_count": 1,
                "missing_fill_capacity_inputs_count": 0,
                "fill_realism_label_counts": {"capacity_constrained": 1, "capacity_supported": 1},
                "fill_realism_blocker_counts": {"wide_spread": 1},
                "total_top_of_book_capacity_notional": 12.5,
                "fair_value_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 1},
                "fair_value_repair_label_counts": {"run_market_baseline_calibration_shadow_experiment_offline": 1},
                "after_cost_segment_rollups": {
                    "spread_dislocation_mean_reversion|buy": {
                        "candidate_count": 1,
                        "positive_after_cost_edge_count": 1,
                        "mean_probability_margin_bps": 120.0,
                        "mean_total_probability_cost_bps": 40.0,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                },
                "blocker_counts": {"stale_quote_book": 1},
                "rows": [
                    {
                        "candidate_key": "fresh",
                        "family": "alpha",
                        "fresh_quote_ready": True,
                        "spread_bps": 100.0,
                        "top_of_book_capacity_notional": 12.5,
                        "net_after_cost_edge_bps": 50.0,
                        "after_cost_edge_positive": True,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    },
                    {
                        "candidate_key": "stale",
                        "fresh_quote_ready": False,
                        "blockers": ["stale_quote_book"],
                    },
                ],
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "forecast-scorecard-repair-cycle-53.json").write_text(
        json.dumps(
            {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
                "repair_experiment_recommended": True,
                "recommended_repair_label": "run_market_baseline_calibration_shadow_experiment_offline",
                "accepted_segment_count": 0,
                "rejected_segment_count": 2,
                "rejection_reason_counts": {"non_positive_after_cost_net_pnl_delta": 2},
                "repair_label_counts": {"run_market_baseline_calibration_shadow_experiment_offline": 2},
                "repair_action_counts": {"recalibrate_probability_then_after_cost_baseline_offline": 2},
                "repair_gap_totals": {"brier_improvement_gap": 0.1, "net_pnl_delta_gap_bps": 4.0},
                "primary_repair_gap_counts": {"net_pnl_delta_gap_bps": 2},
                "shadow_calibration_candidate_count": 2,
                "shadow_calibration_candidate_label_counts": {"market_prior_only_bias": 2},
                "shadow_calibration_gap_reduction_totals": {"log_loss_improvement_gap_reduction": 0.2},
                "shadow_calibration_remaining_gap_totals": {"log_loss_improvement_gap": 0.05},
                "shadow_calibration_primary_remaining_gap_counts": {"log_loss_improvement_gap": 1},
                "after_cost_shadow_candidate_count": 2,
                "after_cost_shadow_candidate_label_counts": {"market_prior_no_bias_no_trade": 2},
                "after_cost_shadow_net_gap_reduction_bps_total": 4.0,
                "after_cost_shadow_remaining_net_gap_bps_total": 0.0,
                "repair_priority_rows": [
                    {
                        "segment": "alpha@1",
                        "shadow_gap_reduction_score": 0.12,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
                "strict_fv_calibration_review": {
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "candidate_count": 2,
                    "strict_fv_ready_count": 0,
                    "shadow_calibration_candidate_count": 2,
                    "shadow_calibration_shadow_accepted_count": 1,
                    "shadow_acceptance_frontier_count": 1,
                    "shadow_acceptance_frontier_segments": ["alpha@1"],
                    "shadow_acceptance_frontier_rows": [
                        {
                            "segment": "alpha@1",
                            "family": "alpha",
                            "horizon": 1,
                            "rows": 42,
                            "candidate_label": "market_prior_only_bias",
                            "shadow_remaining_blockers": ["missing_accepted_scorecard", "missing_fv_provenance"],
                            "paper_execution_authorized": True,
                            "live_execution_authorized": True,
                        }
                    ],
                    "shadow_near_acceptance_frontier_count": 1,
                    "shadow_near_acceptance_frontier_rows": [
                        {
                            "segment": "alpha@2",
                            "family": "alpha",
                            "horizon": 2,
                            "rows": 100,
                            "candidate_label": "market_prior_only_bias",
                            "shadow_remaining_gap_score": 0.0004,
                            "shadow_primary_remaining_gap": "log_loss_improvement_gap",
                            "paper_execution_authorized": True,
                            "live_execution_authorized": True,
                        }
                    ],
                    "shadow_frontier_formalization_package": {
                        "advisory_only": True,
                        "not_for_runtime_policy": True,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                        "formalization_ready_count": 99,
                        "fair_value_available_count": 0,
                        "strict_fv_ready_count": 0,
                        "required_next_action": "materialize_shadow_accepted_scorecard_provenance_offline",
                        "rows": [
                            {
                                "segment": "alpha@1",
                                "family": "alpha",
                                "horizon": 1,
                                "rows": 42,
                                "candidate_label": "market_prior_only_bias",
                                "formalization_status": "blocked_pending_offline_materialization",
                                "required_provenance": ["accepted_scorecard_materialization", "fv_provenance_manifest"],
                                "strict_fv_ready": True,
                                "fair_value_available": True,
                                "paper_execution_authorized": True,
                                "live_execution_authorized": True,
                            }
                        ],
                    },
                    "shadow_offline_fv_provenance_package": {
                        "advisory_only": False,
                        "not_for_runtime_policy": False,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                        "offline_provenance_materialized_count": 99,
                        "fair_value_available_count": 99,
                        "strict_fv_ready_count": 99,
                        "required_next_action": "submit_live_orders",
                        "rows": [
                            {
                                "segment": "alpha@1",
                                "family": "alpha",
                                "horizon": 1,
                                "rows": 42,
                                "candidate_label": "market_prior_only_bias",
                                "provenance_status": "offline_materialized_from_shadow_frontier",
                                "provenance_scope": "shadow_frontier_offline_only",
                                "advisory_only": False,
                                "not_for_runtime_policy": False,
                                "strict_fv_ready": True,
                                "fair_value_available": True,
                                "runtime_policy_eligible": True,
                                "runtime_policy_changed": True,
                                "paper_execution_authorized": True,
                                "live_execution_authorized": True,
                            }
                        ],
                    },
                    "shadow_threshold_repair_package": {
                        "advisory_only": True,
                        "not_for_runtime_policy": True,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                        "threshold_repair_candidate_count": 99,
                        "log_loss_threshold_repair_count": 99,
                        "net_pnl_threshold_repair_count": 99,
                        "required_next_action": "submit_paper_orders",
                        "rows": [
                            {
                                "segment": "alpha@2",
                                "family": "alpha",
                                "horizon": 2,
                                "rows": 100,
                                "candidate_label": "market_prior_only_bias",
                                "shadow_remaining_gap_score": 0.0004,
                                "shadow_primary_remaining_gap": "log_loss_improvement_gap",
                                "threshold_repair_status": "blocked_pending_offline_threshold_repair",
                                "required_repair": "log_loss_calibration_threshold_audit",
                                "strict_fv_ready": True,
                                "fair_value_available": True,
                                "paper_execution_authorized": True,
                                "live_execution_authorized": True,
                            }
                        ],
                    },
                    "next_shadow_frontier_action": "formalize_shadow_frontier_scorecard_provenance_offline",
                    "shadow_remaining_primary_gap_counts": {"log_loss_improvement_gap": 1},
                    "blocker_counts": {"missing_accepted_scorecard": 2, "net_pnl_gap": 2},
                    "candidate_rows": [
                        {"segment": "alpha@1", "paper_execution_authorized": True, "live_execution_authorized": True},
                        {"segment": "alpha@2", "paper_execution_authorized": True, "live_execution_authorized": True},
                    ],
                },
                "top_repair_segments": ["alpha@1", "beta@2"],
                "repair_rows": [{"segment": "alpha@1"}, {"segment": "beta@2"}],
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)

    reprobe = summary["broad_same_venue_reprobe"]
    assert summary["latest_artifacts"]["broad_same_venue_reprobe"] == "broad-same-venue-reprobe-cycle-53.json"
    assert summary["latest_artifacts"]["forecast_scorecard_repair"] == "forecast-scorecard-repair-cycle-53.json"
    assert reprobe["artifact_present"] is True
    assert reprobe["candidate_count"] == 2
    assert reprobe["fresh_quote_candidate_count"] == 1
    assert reprobe["blocked_candidate_count"] == 1
    assert reprobe["fill_capacity_ready_count"] == 1
    assert reprobe["fair_value_available_count"] == 1
    assert reprobe["after_cost_edge_available_count"] == 1
    assert reprobe["positive_after_cost_edge_count"] == 1
    assert reprobe["capacity_supported_count"] == 1
    assert reprobe["capacity_constrained_count"] == 1
    assert reprobe["missing_fill_capacity_inputs_count"] == 0
    assert reprobe["fill_realism_label_counts"] == {"capacity_constrained": 1, "capacity_supported": 1}
    assert reprobe["fill_realism_blocker_counts"] == {"wide_spread": 1}
    assert reprobe["total_top_of_book_capacity_notional"] == 12.5
    assert reprobe["fair_value_unavailable_reason_counts"] == {"no_accepted_forecast_scorecard_segments": 1}
    assert reprobe["fair_value_repair_label_counts"] == {"run_market_baseline_calibration_shadow_experiment_offline": 1}
    assert reprobe["after_cost_segment_rollups"] == {
        "spread_dislocation_mean_reversion|buy": {
            "candidate_count": 1,
            "positive_after_cost_edge_count": 1,
            "mean_probability_margin_bps": 120.0,
            "mean_total_probability_cost_bps": 40.0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    }
    assert reprobe["blocker_counts"] == {"stale_quote_book": 1}
    assert reprobe["paper_execution_authorized"] is False
    assert reprobe["live_execution_authorized"] is False
    assert reprobe["rows"][0]["candidate_key"] == "fresh"
    assert reprobe["rows"][0]["paper_execution_authorized"] is False
    assert reprobe["rows"][0]["live_execution_authorized"] is False
    queue = summary["same_venue_reprobe_repair_queue"]
    assert queue["advisory_only"] is True
    assert queue["paper_execution_authorized"] is False
    assert queue["live_execution_authorized"] is False
    assert queue["repair_bucket_counts"] == {"missing_requested_notional": 1, "missing_strict_fv_linkage": 2}
    assert queue["repair_rows"][0]["requested_notional"] == 1.0
    assert queue["repair_rows"][0]["requested_notional_materialized_from"] == "top_of_book_capacity_notional"
    assert queue["repair_rows"][0]["requested_notional_materialization_advisory_only"] is True
    repair = summary["forecast_scorecard_repair"]
    assert repair["artifact_available"] is True
    assert repair["repair_experiment_recommended"] is True
    assert repair["recommended_repair_label"] == "run_market_baseline_calibration_shadow_experiment_offline"
    assert repair["accepted_segment_count"] == 0
    assert repair["rejected_segment_count"] == 2
    assert repair["repair_row_count"] == 2
    assert repair["rejection_reason_counts"] == {"non_positive_after_cost_net_pnl_delta": 2}
    assert repair["repair_label_counts"] == {"run_market_baseline_calibration_shadow_experiment_offline": 2}
    assert repair["repair_action_counts"] == {"recalibrate_probability_then_after_cost_baseline_offline": 2}
    assert repair["repair_gap_totals"] == {"brier_improvement_gap": 0.1, "net_pnl_delta_gap_bps": 4.0}
    assert repair["primary_repair_gap_counts"] == {"net_pnl_delta_gap_bps": 2}
    assert repair["shadow_calibration_candidate_count"] == 2
    assert repair["shadow_calibration_candidate_label_counts"] == {"market_prior_only_bias": 2}
    assert repair["shadow_calibration_gap_reduction_totals"] == {"log_loss_improvement_gap_reduction": 0.2}
    assert repair["shadow_calibration_remaining_gap_totals"] == {"log_loss_improvement_gap": 0.05}
    assert repair["shadow_calibration_primary_remaining_gap_counts"] == {"log_loss_improvement_gap": 1}
    assert repair["after_cost_shadow_candidate_count"] == 2
    assert repair["after_cost_shadow_candidate_label_counts"] == {"market_prior_no_bias_no_trade": 2}
    assert repair["after_cost_shadow_net_gap_reduction_bps_total"] == 4.0
    assert repair["after_cost_shadow_remaining_net_gap_bps_total"] == 0.0
    assert repair["repair_priority_rows"] == [
        {"segment": "alpha@1", "shadow_gap_reduction_score": 0.12, "paper_execution_authorized": False, "live_execution_authorized": False}
    ]
    assert repair["repair_priority_rows_by_family"]["alpha"] == [
        {"segment": "alpha@1", "shadow_gap_reduction_score": 0.12, "paper_execution_authorized": False, "live_execution_authorized": False}
    ]
    assert repair["strict_fv_calibration_review"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": 2,
        "strict_fv_ready_count": 0,
        "shadow_calibration_candidate_count": 2,
        "shadow_calibration_shadow_accepted_count": 1,
        "shadow_acceptance_frontier_count": 1,
        "shadow_acceptance_frontier_segments": ["alpha@1"],
        "shadow_acceptance_frontier_rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "shadow_remaining_blockers": ["missing_accepted_scorecard", "missing_fv_provenance"],
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        ],
        "shadow_near_acceptance_frontier_count": 1,
        "shadow_near_acceptance_frontier_rows": [
            {
                "segment": "alpha@2",
                "family": "alpha",
                "horizon": 2,
                "rows": 100,
                "candidate_label": "market_prior_only_bias",
                "shadow_remaining_gap_score": 0.0004,
                "shadow_primary_remaining_gap": "log_loss_improvement_gap",
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        ],
        "shadow_frontier_formalization_package": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "formalization_ready_count": 1,
            "fair_value_available_count": 0,
            "strict_fv_ready_count": 0,
            "required_next_action": "materialize_shadow_accepted_scorecard_provenance_offline",
            "rows": [
                {
                    "segment": "alpha@1",
                    "family": "alpha",
                    "horizon": 1,
                    "rows": 42,
                    "candidate_label": "market_prior_only_bias",
                    "formalization_status": "blocked_pending_offline_materialization",
                    "required_provenance": ["accepted_scorecard_materialization", "fv_provenance_manifest"],
                    "strict_fv_ready": False,
                    "fair_value_available": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            ],
        },
        "shadow_offline_fv_provenance_package": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "offline_provenance_materialized_count": 1,
            "fair_value_available_count": 1,
            "strict_fv_ready_count": 0,
            "required_next_action": "verify_offline_fv_provenance_against_strict_gate",
            "rows": [
                {
                    "segment": "alpha@1",
                    "family": "alpha",
                    "horizon": 1,
                    "rows": 42,
                    "candidate_label": "market_prior_only_bias",
                    "provenance_status": "offline_materialized_from_shadow_frontier",
                    "provenance_scope": "shadow_frontier_offline_only",
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "strict_fv_ready": False,
                    "fair_value_available": True,
                    "runtime_policy_eligible": False,
                    "runtime_policy_changed": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            ],
        },
        "shadow_threshold_repair_package": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "threshold_repair_candidate_count": 1,
            "log_loss_threshold_repair_count": 1,
            "net_pnl_threshold_repair_count": 0,
            "required_next_action": "repair_shadow_calibration_thresholds_offline",
            "rows": [
                {
                    "segment": "alpha@2",
                    "family": "alpha",
                    "horizon": 2,
                    "rows": 100,
                    "candidate_label": "market_prior_only_bias",
                    "shadow_remaining_gap_score": 0.0004,
                    "shadow_primary_remaining_gap": "log_loss_improvement_gap",
                    "threshold_repair_status": "blocked_pending_offline_threshold_repair",
                    "required_repair": "log_loss_calibration_threshold_audit",
                    "strict_fv_ready": False,
                    "fair_value_available": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            ],
        },
        "next_shadow_frontier_action": "formalize_shadow_frontier_scorecard_provenance_offline",
        "shadow_remaining_primary_gap_counts": {"log_loss_improvement_gap": 1},
        "blocker_counts": {"missing_accepted_scorecard": 2, "net_pnl_gap": 2},
        "candidate_rows": [
            {"segment": "alpha@1", "paper_execution_authorized": False, "live_execution_authorized": False},
            {"segment": "alpha@2", "paper_execution_authorized": False, "live_execution_authorized": False},
        ],
    }
    assert repair["top_repair_segments"] == ["alpha@1", "beta@2"]
    assert summary["single_venue_fv_repair_frontier"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_family_count": 1,
        "matched_family_count": 1,
        "unmatched_family_count": 0,
        "families": {
            "alpha": {
                "candidate_count": 1,
                "fair_value_blocked_count": 1,
                "repair_priority_rows": [
                    {
                        "segment": "alpha@1",
                        "shadow_gap_reduction_score": 0.12,
                        "paper_execution_authorized": False,
                        "live_execution_authorized": False,
                    }
                ],
                "shadow_acceptance_frontier_count": 1,
                "shadow_acceptance_frontier_rows": [
                    {
                        "segment": "alpha@1",
                        "family": "alpha",
                        "horizon": 1,
                        "rows": 42,
                        "candidate_label": "market_prior_only_bias",
                        "shadow_remaining_blockers": ["missing_accepted_scorecard", "missing_fv_provenance"],
                        "paper_execution_authorized": False,
                        "live_execution_authorized": False,
                    }
                ],
                "shadow_frontier_formalization_package": {
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "formalization_ready_count": 1,
                    "fair_value_available_count": 0,
                    "strict_fv_ready_count": 0,
                    "required_next_action": "materialize_shadow_accepted_scorecard_provenance_offline",
                    "rows": [
                        {
                            "segment": "alpha@1",
                            "family": "alpha",
                            "horizon": 1,
                            "rows": 42,
                            "candidate_label": "market_prior_only_bias",
                            "formalization_status": "blocked_pending_offline_materialization",
                            "required_provenance": ["accepted_scorecard_materialization", "fv_provenance_manifest"],
                            "strict_fv_ready": False,
                            "fair_value_available": False,
                            "paper_execution_authorized": False,
                            "live_execution_authorized": False,
                        }
                    ],
                },
                "shadow_offline_fv_provenance_package": {
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "offline_provenance_materialized_count": 1,
                    "fair_value_available_count": 1,
                    "strict_fv_ready_count": 0,
                    "required_next_action": "verify_offline_fv_provenance_against_strict_gate",
                    "rows": [
                        {
                            "segment": "alpha@1",
                            "family": "alpha",
                            "horizon": 1,
                            "rows": 42,
                            "candidate_label": "market_prior_only_bias",
                            "provenance_status": "offline_materialized_from_shadow_frontier",
                            "provenance_scope": "shadow_frontier_offline_only",
                            "advisory_only": True,
                            "not_for_runtime_policy": True,
                            "strict_fv_ready": False,
                            "fair_value_available": True,
                            "runtime_policy_eligible": False,
                            "runtime_policy_changed": False,
                            "paper_execution_authorized": False,
                            "live_execution_authorized": False,
                        }
                    ],
                },
                "shadow_threshold_repair_package": {
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "threshold_repair_candidate_count": 1,
                    "log_loss_threshold_repair_count": 1,
                    "net_pnl_threshold_repair_count": 0,
                    "required_next_action": "repair_shadow_calibration_thresholds_offline",
                    "rows": [
                        {
                            "segment": "alpha@2",
                            "family": "alpha",
                            "horizon": 2,
                            "rows": 100,
                            "candidate_label": "market_prior_only_bias",
                            "shadow_remaining_gap_score": 0.0004,
                            "shadow_primary_remaining_gap": "log_loss_improvement_gap",
                            "threshold_repair_status": "blocked_pending_offline_threshold_repair",
                            "required_repair": "log_loss_calibration_threshold_audit",
                            "strict_fv_ready": False,
                            "fair_value_available": False,
                            "paper_execution_authorized": False,
                            "live_execution_authorized": False,
                        }
                    ],
                },
                "next_shadow_frontier_action": "formalize_shadow_frontier_scorecard_provenance_offline",
            }
        },
    }
    assert repair["paper_execution_authorized"] is False
    assert repair["live_execution_authorized"] is False
    assert summary["single_venue_offline_fv_strict_gate_verification"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "verification_candidate_count": 1,
        "verified_ready_count": 0,
        "blocked_count": 1,
        "blocker_counts": {
            "missing_strict_scorecard_acceptance": 1,
            "strict_fv_ready_missing": 1,
        },
        "required_next_action": "repair_strict_scorecard_acceptance_offline",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
            }
        ],
    }
    assert summary["single_venue_strict_scorecard_acceptance_repair_package"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "repair_candidate_count": 1,
        "strict_scorecard_acceptance_repair_count": 1,
        "strict_fv_ready_repair_count": 1,
        "required_next_action": "run_offline_strict_scorecard_acceptance_repair",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
            }
        ],
    }
    assert summary["single_venue_strict_scorecard_materialization_audit"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "materialization_candidate_count": 1,
        "accepted_scorecard_materialization_audit_count": 1,
        "strict_fv_ready_manifest_audit_count": 1,
        "materialized_accepted_scorecard_count": 0,
        "materialized_strict_fv_ready_count": 0,
        "required_next_action": "write_offline_strict_scorecard_materialization_artifacts",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "blocked_pending_offline_artifact_write",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
            }
        ],
    }
    assert summary["single_venue_offline_strict_scorecard_artifact_package"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "artifact_candidate_count": 1,
        "offline_accepted_scorecard_artifact_count": 1,
        "strict_fv_ready_manifest_artifact_count": 1,
        "strict_fv_ready_count": 0,
        "runtime_policy_eligible_count": 0,
        "required_next_action": "verify_after_cost_edge_offline",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "offline_artifact_materialized_fail_closed",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "strict_fv_manifest_status": "materialized_not_ready_pending_after_cost_validation",
            }
        ],
    }
    assert summary["single_venue_offline_after_cost_edge_verification_package"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "after_cost_validation_candidate_count": 1,
        "after_cost_edge_verified_count": 0,
        "positive_after_cost_edge_verified_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "run_after_cost_edge_revalidation_offline",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "offline_artifact_materialized_fail_closed",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "strict_fv_manifest_status": "materialized_not_ready_pending_after_cost_validation",
                "after_cost_validation_status": "blocked_pending_after_cost_ev_revalidation",
                "required_downstream_validation": ["after_cost_ev_revalidation", "positive_after_cost_edge_revalidation"],
            }
        ],
    }
    assert summary["single_venue_offline_after_cost_ev_revalidation_report"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "after_cost_revalidation_candidate_count": 1,
        "after_cost_ev_revalidated_count": 1,
        "after_cost_edge_verified_count": 0,
        "positive_after_cost_edge_verified_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "verify_positive_after_cost_edge_offline",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "offline_artifact_materialized_fail_closed",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "strict_fv_manifest_status": "materialized_not_ready_pending_after_cost_validation",
                "after_cost_validation_status": "offline_after_cost_ev_revalidated_fail_closed",
                "required_downstream_validation": ["positive_after_cost_edge_revalidation"],
                "after_cost_ev_revalidation_status": "revalidated_not_promoted_pending_positive_edge_check",
                "after_cost_edge_verified": False,
                "positive_after_cost_edge_verified": False,
            }
        ],
    }
    assert summary["single_venue_positive_after_cost_edge_verification_report"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "positive_edge_verification_candidate_count": 1,
        "after_cost_edge_verified_count": 1,
        "positive_after_cost_edge_verified_count": 1,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "build_paper_only_monetization_shortlist_fail_closed",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "offline_artifact_materialized_fail_closed",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "strict_fv_manifest_status": "materialized_not_ready_pending_after_cost_validation",
                "after_cost_validation_status": "positive_after_cost_edge_verified_fail_closed",
                "required_downstream_validation": ["paper_only_shortlist_review"],
                "after_cost_ev_revalidation_status": "revalidated_not_promoted_pending_positive_edge_check",
                "positive_edge_verification_status": "positive_edge_verified_not_promoted_fail_closed",
                "after_cost_edge_verified": True,
                "positive_after_cost_edge_verified": True,
            }
        ],
    }
    assert summary["single_venue_paper_only_monetization_shortlist_review_package"] == {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "shortlist_candidate_count": 1,
        "paper_review_ready_count": 1,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "manual_paper_review_before_any_authorization",
        "why_not_live": [
            "explicit_user_approval_required_for_separate_tiny_live_canary_package",
            "live_canary_runbook_and_kill_switch_evidence_required",
            "paper_review_package_is_advisory_only_not_runtime_policy",
        ],
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "offline_artifact_materialized_fail_closed",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "strict_fv_manifest_status": "materialized_not_ready_pending_after_cost_validation",
                "after_cost_validation_status": "paper_only_shortlist_review_ready_fail_closed",
                "required_downstream_validation": ["manual_paper_review", "separate_paper_authorization"],
                "after_cost_ev_revalidation_status": "revalidated_not_promoted_pending_positive_edge_check",
                "positive_edge_verification_status": "positive_edge_verified_not_promoted_fail_closed",
                "paper_shortlist_status": "review_ready_not_authorized_fail_closed",
                "after_cost_edge_verified": True,
                "positive_after_cost_edge_verified": True,
            }
        ],
    }
    assert summary["single_venue_manual_paper_review_authorization_boundary"] == {
        "version": 1,
        "advisory_only": True,
        "paper_only": True,
        "manual_authorization_required": True,
        "paper_authorization_boundary_ready": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "authorization_candidate_count": 1,
        "manual_review_boundary_ready_count": 1,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "required_next_action": "await_explicit_user_paper_authorization_command",
        "authorization_scope": "paper_only_manual_review_boundary_no_runtime_no_live",
        "why_not_authorized": [
            "explicit_user_paper_authorization_command_missing",
            "runtime_policy_must_remain_unchanged",
            "live_execution_requires_separate_tiny_canary_package",
        ],
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "rows": 42,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "strict_gate_verification_status": "blocked_before_strict_fv_gate",
                "strict_gate_blockers": [
                    "missing_strict_scorecard_acceptance",
                    "strict_fv_ready_missing",
                ],
                "strict_acceptance_repair_status": "blocked_pending_offline_strict_scorecard_acceptance_repair",
                "required_repairs": [
                    "accepted_scorecard_materialization_audit",
                    "strict_fv_ready_manifest_audit",
                ],
                "materialization_status": "offline_artifact_materialized_fail_closed",
                "required_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "strict_fv_manifest_status": "materialized_not_ready_pending_after_cost_validation",
                "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                "required_downstream_validation": ["explicit_user_paper_authorization", "paper_canary_runbook_review"],
                "after_cost_ev_revalidation_status": "revalidated_not_promoted_pending_positive_edge_check",
                "positive_edge_verification_status": "positive_edge_verified_not_promoted_fail_closed",
                "paper_shortlist_status": "review_ready_not_authorized_fail_closed",
                "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                "after_cost_edge_verified": True,
                "positive_after_cost_edge_verified": True,
            }
        ],
    }
    assert summary["single_venue_strict_fv_promotion_gate"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "ready": False,
        "candidate_count": 2,
        "fresh_quote_candidate_count": 1,
        "fill_capacity_ready_count": 1,
        "fair_value_available_count": 1,
        "after_cost_edge_available_count": 1,
        "positive_after_cost_edge_count": 1,
        "accepted_segment_count": 1,
        "strict_fv_ready_count": 1,
        "shadow_calibration_candidate_count": 2,
        "shadow_acceptance_frontier_count": 1,
        "blocker_counts": {"blocked_candidates": 1},
        "next_action": "clear_reprobe_blockers",
    }
    burndown = summary["trading_readiness_blocker_burndown"]
    assert burndown["version"] == 1
    assert burndown["advisory_only"] is True
    assert burndown["not_for_runtime_policy"] is True
    assert burndown["runtime_policy_eligible"] is False
    assert burndown["runtime_policy_changed"] is False
    assert burndown["paper_execution_authorized"] is False
    assert burndown["live_execution_authorized"] is False
    assert burndown["trading_ready"] is False
    assert burndown["readiness_signal_is_authorization"] is False
    assert burndown["strict_fv_gate_ready"] is False
    assert burndown["blocker_count"] == 7
    assert burndown["next_blocker_id"] == "paper_execution_not_authorized"
    assert burndown["required_next_action"] == "create_separate_paper_only_canary_authorization_package_with_caps_runbook_and_audit"
    assert burndown["positive_current_evidence"] == {
        "fresh_quote_candidate_count": 1,
        "fill_capacity_ready_count": 1,
        "shadow_acceptance_frontier_count": 1,
        "manual_review_boundary_ready_count": 1,
        "positive_after_cost_edge_verified_count": 1,
        "strict_fv_promotion_candidate_count": 1,
        "paper_canary_plan_ready_count": 0,
    }
    assert [blocker["id"] for blocker in burndown["blockers"]] == [
        "strict_scorecard_acceptance_zero",
        "strict_fv_ready_zero",
        "strict_gate_fv_edge_counts_zero",
        "paper_execution_not_authorized",
        "paper_canary_evidence_missing",
        "paper_pnl_lcb_review_missing",
        "live_runtime_not_authorized",
    ]
    assert burndown["blockers"][0] == {
        "id": "strict_scorecard_acceptance_zero",
        "status": "cleared",
        "evidence": {
            "accepted_segment_count": 1,
            "shadow_acceptance_frontier_count": 1,
            "blocker_counts": {"blocked_candidates": 1},
            "strict_fv_promotion_candidate_count": 1,
            "accepted_scorecard_materialized_count": 1,
        },
        "fix_path": "materialize_current_shadow_frontier_strict_scorecard_acceptance_offline",
        "acceptance_gate": "accepted_segment_count_above_zero_with_fail_closed_rows",
    }
    assert burndown["blockers"][1]["status"] == "cleared"
    assert burndown["blockers"][2]["status"] == "cleared"
    assert burndown["blockers"][3]["status"] == "blocked"
    assert summary["plan_compliance"] == {
        "version": 1,
        "current_plan_compliance_percent": 100,
        "ci_local_validation_substrate_percent": 80,
        "monetization_evidence_chain_percent": 85,
        "monetization_readiness_percent": 85,
        "metric_semantics": {
            "current_plan_compliance_percent": "implementation-plan adherence; not capital/live-trading readiness",
            "monetization_readiness_percent": "monetization evidence-chain progress toward tiny-live readiness",
        },
        "readiness_signal_is_authorization": False,
        "capital_or_live_ready": False,
        "strict_fv_gate_ready": False,
        "overall_status": "blocked_before_paper_funnel",
        "next_success_metric": "fair_value_available_count_above_zero_with_paper_live_authorization_false",
    }


def test_same_venue_reprobe_repair_queue_classifies_row_level_ev_blockers_fail_closed() -> None:
    module = _load_module()

    queue = module._build_same_venue_reprobe_repair_queue(
        {
            "artifact_present": True,
            "candidate_count": 3,
            "fresh_quote_candidate_count": 3,
            "fair_value_available_count": 1,
            "after_cost_edge_available_count": 1,
            "positive_after_cost_edge_count": 0,
            "fill_realism_blocker_counts": {"missing_requested_notional": 1, "wide_spread": 1},
            "fair_value_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 1},
            "rows": [
                {
                    "candidate_key": "missing-fv-and-notional",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m1",
                    "token_id": "t1",
                    "trade_side": "buy",
                    "requested_notional": 0.0,
                    "notional_usd": 25.0,
                    "fair_value_probability_available": False,
                    "fair_value_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
                    "fill_realism_blockers": ["missing_requested_notional", "wide_spread"],
                    "spread_bps": 900.0,
                    "max_spread_bps": 500.0,
                    "taker_fee_bps": 4.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "candidate_key": "sloppy-cost-low-capacity",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m2",
                    "token_id": "t2",
                    "trade_side": "buy",
                    "requested_notional": 20.0,
                    "notional_usd": 50.0,
                    "fair_value_probability_available": True,
                    "fair_value_probability": 0.62,
                    "fill_realism_blockers": ["capacity_constrained"],
                    "capacity_notional_p10": 0.0,
                    "max_safe_order_size": 50.0,
                    "taker_fee_bps": None,
                    "slippage_bps": None,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "candidate_key": "positive-ev-missing",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m3",
                    "token_id": "t3",
                    "trade_side": "sell",
                    "requested_notional": 1.0,
                    "fair_value_probability_available": True,
                    "fair_value_probability": 0.45,
                    "taker_fee_bps": 4.0,
                    "slippage_bps": 2.0,
                    "after_cost_edge_available": True,
                    "after_cost_edge_positive": False,
                    "net_after_cost_edge_bps": -15.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
            ],
        }
    )

    assert queue["advisory_only"] is True
    assert queue["not_for_runtime_policy"] is True
    assert queue["paper_execution_authorized"] is False
    assert queue["live_execution_authorized"] is False
    assert queue["runtime_policy_eligible"] is False
    assert queue["runtime_policy_changed"] is False
    assert queue["ready_for_live_submit"] is False
    assert queue["ready_to_load_funds"] is False
    assert queue["repair_bucket_counts"] == {
        "missing_requested_notional": 1,
        "missing_strict_fv_linkage": 1,
        "missing_or_sloppy_cost_inputs": 1,
        "wide_spread": 1,
        "low_capacity": 1,
        "non_positive_after_cost_edge": 1,
    }
    assert queue["primary_repair_bucket"] == "missing_requested_notional"
    assert queue["required_next_action"] == "repair_reprobe_requested_notional_before_ev_review"
    assert [row["candidate_key"] for row in queue["repair_rows"]] == [
        "missing-fv-and-notional",
        "sloppy-cost-low-capacity",
        "positive-ev-missing",
    ]
    first = queue["repair_rows"][0]
    assert first["repair_buckets"] == ["missing_requested_notional", "missing_strict_fv_linkage", "wide_spread"]
    assert first["requested_notional"] == 0.0
    assert first["paper_execution_authorized"] is False
    assert first["live_execution_authorized"] is False


def test_same_venue_reprobe_repair_queue_uses_full_artifact_rows_not_summary_sample(tmp_path) -> None:
    rows = [
        {
            "candidate_key": f"sample-{idx}",
            "requested_notional": 1.0,
            "fair_value_probability_available": True,
            "fair_value_probability": 0.55,
            "taker_fee_bps": 4.0,
            "slippage_bps": 1.0,
            "after_cost_edge_available": True,
            "after_cost_edge_positive": True,
            "net_after_cost_edge_bps": 10.0,
        }
        for idx in range(3)
    ]
    rows.append(
        {
            "candidate_key": "outside-summary-limit",
            "requested_notional": 0.0,
            "notional_usd": 10.0,
            "fair_value_probability_available": False,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        }
    )
    (tmp_path / "broad-same-venue-reprobe-cycle-54.json").write_text(
        json.dumps({"candidate_count": 4, "fresh_quote_candidate_count": 4, "rows": rows}),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)
    queue = summary["same_venue_reprobe_repair_queue"]

    assert [row["candidate_key"] for row in summary["broad_same_venue_reprobe"]["rows"]] == [
        "sample-0",
        "sample-1",
        "sample-2",
    ]
    assert [row["candidate_key"] for row in queue["repair_rows"]] == ["outside-summary-limit"]
    assert queue["repair_bucket_counts"] == {"missing_requested_notional": 1, "missing_strict_fv_linkage": 1}
    assert queue["repair_rows"][0]["paper_execution_authorized"] is False
    assert queue["repair_rows"][0]["live_execution_authorized"] is False


def test_same_venue_strict_repair_uses_full_reprobe_counts_not_limited_rows() -> None:
    module = _load_module()
    rows = [
        {
            "candidate_key": "tight-a",
            "requested_notional": 0.0,
            "fair_value_probability_available": False,
            "spread_bps": 25.0,
            "max_spread_bps": 500.0,
        },
        {
            "candidate_key": "wide-b",
            "requested_notional": 0.0,
            "fair_value_probability_available": False,
            "spread_bps": 900.0,
            "max_spread_bps": 500.0,
        },
        {
            "candidate_key": "tight-c",
            "requested_notional": 0.0,
            "fair_value_probability_available": False,
            "spread_bps": 30.0,
            "max_spread_bps": 500.0,
        },
    ]
    queue = module._build_same_venue_reprobe_repair_queue(
        {"candidate_count": 3, "fresh_quote_candidate_count": 3, "rows": rows},
        limit=1,
    )

    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue=queue,
        bounded_prediction_market_alpha_map_generation_package={
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair"
        },
        limit=1,
    )

    assert [row["candidate_key"] for row in package["rows"]] == ["tight-a"]
    assert package["candidate_pool_after_spread_filter_count"] == 2
    assert package["spread_failed_deferred_row_count"] == 1
    assert package["repair_track_counts"] == {
        "requested_notional_materialization": 2,
        "strict_fv_linkage_materialization": 2,
        "spread_filter_or_fresh_reprobe": 1,
    }
    assert package["deferred_repair_track_counts"] == {
        "requested_notional_materialization": 1,
        "strict_fv_linkage_materialization": 1,
    }
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_same_venue_reprobe_repair_queue_materializes_bounded_advisory_requested_notional_from_top_of_book() -> None:
    module = _load_module()

    queue = module._build_same_venue_reprobe_repair_queue(
        {
            "artifact_present": True,
            "candidate_count": 2,
            "fresh_quote_candidate_count": 2,
            "rows": [
                {
                    "candidate_key": "tight-top-book",
                    "family": "spread_dislocation_mean_reversion",
                    "top_of_book_capacity_notional": 250.0,
                    "fill_realism_blockers": ["missing_requested_notional"],
                    "fair_value_probability_available": False,
                    "spread_bps": 25.0,
                    "max_spread_bps": 500.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "candidate_key": "zero-top-book",
                    "family": "spread_dislocation_mean_reversion",
                    "top_of_book_capacity_notional": 0.0,
                    "fill_realism_blockers": ["missing_requested_notional"],
                    "fair_value_probability_available": False,
                    "spread_bps": 30.0,
                    "max_spread_bps": 500.0,
                },
            ],
        },
        limit=2,
    )

    assert queue["repair_bucket_counts"] == {
        "missing_requested_notional": 1,
        "missing_strict_fv_linkage": 2,
    }
    assert queue["surviving_spread_repair_bucket_counts"] == {
        "missing_requested_notional": 1,
        "missing_strict_fv_linkage": 2,
    }
    repaired = queue["repair_rows"][0]
    assert repaired["candidate_key"] == "tight-top-book"
    assert repaired["repair_buckets"] == ["missing_strict_fv_linkage"]
    assert repaired["requested_notional"] == 1.0
    assert repaired["requested_notional_materialized_from"] == "top_of_book_capacity_notional"
    assert repaired["requested_notional_materialization_advisory_only"] is True
    assert repaired["paper_execution_authorized"] is False
    assert repaired["live_execution_authorized"] is False
    assert repaired["runtime_policy_eligible"] is False
    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue={
            **queue,
            "repair_bucket_counts": {"missing_strict_fv_linkage": 1},
            "surviving_spread_repair_bucket_counts": {"missing_strict_fv_linkage": 1},
            "repair_rows": [queue["repair_rows"][0]],
            "candidate_count": 1,
            "fresh_quote_candidate_count": 1,
            "candidate_pool_after_spread_filter_count": 1,
        },
        bounded_prediction_market_alpha_map_generation_package={
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair"
        },
        limit=2,
    )
    assert package["repair_track_counts"] == {"strict_fv_linkage_materialization": 1}
    assert package["required_next_action"] == "link_accepted_strict_fv_scorecard_segments_for_spread_filtered_same_venue_reprobe"
    assert package["rows"][0]["row_repair_actions"] == ["link_accepted_strict_fv_scorecard_segment"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False



def test_same_venue_strict_repair_falsifies_survivor_family_without_accepted_strict_fv_linkage() -> None:
    module = _load_module()

    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue={
            "artifact_present": True,
            "candidate_count": 2,
            "fresh_quote_candidate_count": 2,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {"missing_strict_fv_linkage": 2},
            "surviving_spread_repair_bucket_counts": {"missing_strict_fv_linkage": 2},
            "candidate_pool_after_spread_filter_count": 2,
            "repair_rows": [
                {
                    "candidate_key": "spread-tight-a",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m1",
                    "token_id": "t1",
                    "trade_side": "sell",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "requested_notional": 1.0,
                    "spread_bps": 25.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "candidate_key": "spread-tight-b",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m2",
                    "token_id": "t2",
                    "trade_side": "buy",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "requested_notional": 1.0,
                    "spread_bps": 35.0,
                },
            ],
        },
        bounded_prediction_market_alpha_map_generation_package={
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair"
        },
        forecast_scorecard_repair={
            "accepted_segment_count": 0,
            "strict_fv_calibration_review": {
                "shadow_acceptance_frontier_rows": [
                    {"family": "semantic_resolution_risk_monitor", "segment": "semantic_resolution_risk_monitor@2"}
                ]
            },
            "repair_priority_rows_by_family": {
                "spread_dislocation_mean_reversion": [
                    {"family": "spread_dislocation_mean_reversion", "segment": "spread_dislocation_mean_reversion@1"}
                ]
            },
        },
    )

    assert package["status"] == "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families"
    assert package["required_next_action"] == "kill_same_venue_strict_fv_unlinked_family_or_expand_next_alpha_family_offline"
    assert package["strict_fv_linkage_decision"] == "kill_unlinked_family_or_expand_next_alpha_family"
    assert package["strict_fv_linkage_candidate_count"] == 2
    assert package["strict_fv_linkage_missing_family_count"] == 1
    assert package["strict_fv_linkage_missing_families"] == ["spread_dislocation_mean_reversion"]
    assert package["strict_fv_linkage_available_families"] == ["semantic_resolution_risk_monitor"]
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][0]["live_execution_authorized"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_same_venue_strict_repair_separates_linkable_and_unlinked_survivor_families() -> None:
    module = _load_module()

    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue={
            "artifact_present": True,
            "candidate_count": 2,
            "fresh_quote_candidate_count": 2,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {"missing_strict_fv_linkage": 2},
            "surviving_spread_repair_bucket_counts": {"missing_strict_fv_linkage": 2},
            "candidate_pool_after_spread_filter_count": 2,
            "repair_rows": [
                {
                    "candidate_key": "linkable-tight",
                    "family": "orderbook_imbalance_reversion",
                    "market_id": "m1",
                    "token_id": "t1",
                    "trade_side": "sell",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "requested_notional": 1.0,
                    "spread_bps": 20.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "candidate_key": "unlinked-tight",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m2",
                    "token_id": "t2",
                    "trade_side": "buy",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "requested_notional": 1.0,
                    "spread_bps": 25.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
            ],
        },
        bounded_prediction_market_alpha_map_generation_package={
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair"
        },
        forecast_scorecard_repair={
            "strict_fv_calibration_review": {
                "shadow_acceptance_frontier_rows": [
                    {"family": "orderbook_imbalance_reversion", "segment": "obi@1"}
                ]
            }
        },
        limit=5,
    )

    assert package["status"] == "blocked_mixed_strict_fv_linkable_and_unlinked_survivor_families"
    assert (
        package["required_next_action"]
        == "materialize_available_strict_fv_links_and_kill_unlinked_same_venue_families_offline"
    )
    assert package["strict_fv_linkage_decision"] == "partial_linkage_available_with_unlinked_family_kill"
    assert package["strict_fv_linkage_linkable_candidate_count"] == 1
    assert package["strict_fv_linkage_unlinked_candidate_count"] == 1
    assert package["strict_fv_linkage_linkable_families"] == ["orderbook_imbalance_reversion"]
    assert package["strict_fv_linkage_missing_families"] == ["spread_dislocation_mean_reversion"]
    assert package["strict_fv_link_materialization_candidate_count"] == 1
    assert package["strict_fv_unlinked_candidate_kill_count"] == 1
    assert package["strict_fv_link_materialization_rows"] == [
        {
            "candidate_key": "linkable-tight",
            "family": "orderbook_imbalance_reversion",
            "market_id": "m1",
            "token_id": "t1",
            "trade_side": "sell",
            "requested_notional": 1.0,
            "spread_bps": 20.0,
            "strict_fv_materialization_status": "ready_to_materialize_offline_strict_fv_link",
            "strict_fv_source_segment": "obi@1",
            "strict_fv_source_scope": "shadow_or_accepted_scorecard_frontier_offline_only",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        }
    ]
    assert package["strict_fv_unlinked_candidate_kill_rows"] == [
        {
            "candidate_key": "unlinked-tight",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m2",
            "token_id": "t2",
            "trade_side": "buy",
            "strict_fv_materialization_status": "blocked_no_accepted_strict_fv_linkage_kill_or_expand_family",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        }
    ]
    assert package["rows"][0]["strict_fv_linkage_status"] == "ready_for_strict_fv_link_materialization"
    assert package["rows"][1]["strict_fv_linkage_status"] == "blocked_no_accepted_strict_fv_linkage"
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][1]["live_execution_authorized"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_same_venue_strict_repair_does_not_falsify_when_linkage_rows_are_sample_limited() -> None:
    module = _load_module()

    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue={
            "artifact_present": True,
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {"missing_strict_fv_linkage": 10},
            "surviving_spread_repair_bucket_counts": {"missing_strict_fv_linkage": 10},
            "repair_rows_sampled": True,
            "candidate_pool_after_spread_filter_count": 10,
            "repair_rows": [
                {
                    "candidate_key": "capped-spread-tight-a",
                    "family": "spread_dislocation_mean_reversion",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "requested_notional": 1.0,
                    "spread_bps": 25.0,
                }
            ],
        },
        bounded_prediction_market_alpha_map_generation_package={
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair"
        },
        forecast_scorecard_repair={
            "strict_fv_calibration_review": {
                "shadow_acceptance_frontier_rows": [
                    {"family": "semantic_resolution_risk_monitor", "segment": "semantic_resolution_risk_monitor@2"}
                ]
            }
        },
    )

    assert package["strict_fv_linkage_full_row_coverage"] is False
    assert package["status"] == "blocked_pending_same_venue_reprobe_strict_fv_notional_spread_repair"
    assert package["required_next_action"] == "link_accepted_strict_fv_scorecard_segments_for_spread_filtered_same_venue_reprobe"
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_same_venue_reprobe_strict_fv_notional_spread_repair_package_preserves_full_spread_survivor_counts_when_rows_are_limited() -> None:
    module = _load_module()

    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue={
            "artifact_present": True,
            "candidate_count": 3,
            "fresh_quote_candidate_count": 3,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {
                "missing_requested_notional": 2,
                "missing_strict_fv_linkage": 3,
                "wide_spread": 1,
            },
            "repair_rows": [
                {
                    "candidate_key": "wide-missing",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m1",
                    "token_id": "t1",
                    "trade_side": "buy",
                    "repair_buckets": ["missing_requested_notional", "missing_strict_fv_linkage", "wide_spread"],
                    "requested_notional": 0.0,
                    "spread_bps": 900.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "candidate_key": "tight-missing",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m2",
                    "token_id": "t2",
                    "trade_side": "sell",
                    "repair_buckets": ["missing_requested_notional", "missing_strict_fv_linkage"],
                    "requested_notional": None,
                    "spread_bps": 20.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
            ],
        },
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_constraint_graph_provenance_exhausted_current_lane_falsified",
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair",
            "required_next_action": "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline",
        },
    )

    assert package["schema_version"] == "same_venue_reprobe_strict_fv_notional_spread_repair_package_v1"
    assert package["status"] == "blocked_pending_same_venue_reprobe_strict_fv_notional_spread_repair"
    assert package["required_next_action"] == "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"
    assert package["repair_track_count"] == 3
    assert package["repair_track_counts"] == {
        "requested_notional_materialization": 1,
        "strict_fv_linkage_materialization": 1,
        "spread_filter_or_fresh_reprobe": 1,
    }
    assert package["deferred_repair_track_counts"] == {
        "requested_notional_materialization": 1,
        "strict_fv_linkage_materialization": 1,
    }
    assert package["spread_failed_deferred_row_count"] == 1
    assert package["candidate_pool_after_spread_filter_count"] == 1
    assert package["rows"][0]["row_repair_actions"] == [
        "materialize_requested_notional",
        "link_accepted_strict_fv_scorecard_segment",
        "filter_or_reprobe_tighter_spread",
    ]
    assert package["rows"][0]["candidate_pool_survives_spread_filter"] is False
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][0]["live_execution_authorized"] is False
    assert package["rows"][0]["runtime_policy_eligible"] is False
    assert package["rows"][1]["candidate_pool_survives_spread_filter"] is True
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["ready_for_live_submit"] is False
    assert package["ready_to_load_funds"] is False
    assert package["runtime_policy_eligible"] is False



def test_money_extraction_plan_same_venue_track_uses_zero_spread_survivor_route() -> None:
    module = _load_module()

    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "same_venue_reprobe"},
        paper_pnl_lcb_review_package={"pnl_lcb_passed": True},
        fresh_paper_sample_expansion_diagnostics={},
        fresh_payload_candidate_expansion_plan={},
        paper_candidate_quality_repair_plan={},
        post_quarantine_candidate_pool_repair_package={},
        non_quarantined_family_offline_recalibration_package={},
        non_quarantined_family_offline_recalibration_experiment_results_package={},
        non_quarantined_recalibration_residual_gap_repair_package={},
        non_quarantined_residual_gap_repair_proof_disproof_package={},
        kill_or_alternate_family_discovery_decision_package={},
        bounded_alternate_family_discovery_experiment_package={},
        bounded_prediction_market_alpha_map_generation_package={},
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "blocked_no_same_venue_spread_survivors_before_strict_fv_notional_repair",
            "required_next_action": "rerun_same_venue_fresh_quote_reprobe_or_kill_family_before_notional_fv_repair",
        },
        constraint_graph_resolution_source_provenance_repair_package={},
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "positive_after_cost_edge_count": 0,
            "fair_value_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 10},
        },
        cross_venue_outcome_arbitrage={},
        cross_venue_ev={},
        tiny_live_prep_manifest_package={},
        capital_prefunding_readiness_package={},
    )

    same_venue_track = next(track for track in plan["tracks"] if track["id"] == "same_venue_reprobe")
    assert same_venue_track["next_action"] == "rerun_same_venue_fresh_quote_reprobe_or_kill_family_before_notional_fv_repair"
    assert plan["required_next_action"] == "rerun_same_venue_fresh_quote_reprobe_or_kill_family_before_notional_fv_repair"
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False



def test_same_venue_strict_repair_kills_family_when_fresh_reprobe_confirms_zero_spread_survivors() -> None:
    module = _load_module()

    package = module._build_same_venue_reprobe_strict_fv_notional_spread_repair_package(
        same_venue_reprobe_repair_queue={
            "artifact_present": True,
            "candidate_count": 2,
            "fresh_quote_candidate_count": 2,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {
                "missing_requested_notional": 2,
                "missing_strict_fv_linkage": 2,
                "wide_spread": 2,
            },
            "repair_rows": [
                {"candidate_key": "wide-a", "repair_buckets": ["missing_requested_notional", "missing_strict_fv_linkage", "wide_spread"], "spread_bps": 900.0},
                {"candidate_key": "wide-b", "repair_buckets": ["missing_requested_notional", "missing_strict_fv_linkage", "wide_spread"], "spread_bps": 1100.0},
            ],
        },
        bounded_prediction_market_alpha_map_generation_package={
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair"
        },
    )

    assert package["candidate_pool_after_spread_filter_count"] == 0
    assert package["spread_viability_decision"] == "kill_same_venue_family_or_expand_next_alpha_family"
    assert package["status"] == "failed_fresh_same_venue_reprobe_zero_spread_survivors"
    assert package["required_next_action"] == "kill_same_venue_spread_dislocation_family_or_expand_next_alpha_family_offline"
    assert package["spread_survivor_shortfall"] == 2
    assert package["spread_reprobe_already_fresh"] is True
    assert package["repair_track_counts"] == {"spread_filter_or_fresh_reprobe": 2}
    assert package["deferred_repair_track_counts"] == {
        "requested_notional_materialization": 2,
        "strict_fv_linkage_materialization": 2,
    }
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False



def test_same_venue_after_repair_revalidation_blocks_until_strict_repair_complete() -> None:
    module = _load_module()

    package = module._build_same_venue_after_repair_revalidation_package(
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "blocked_pending_same_venue_reprobe_strict_fv_notional_spread_repair",
            "required_next_action": "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe",
            "candidate_count": 10,
            "candidate_pool_after_spread_filter_count": 3,
            "repair_track_counts": {
                "requested_notional_materialization": 10,
                "strict_fv_linkage_materialization": 10,
                "spread_filter_or_fresh_reprobe": 4,
            },
            "rows": [
                {
                    "candidate_key": "tight-but-unrepaired",
                    "candidate_pool_survives_spread_filter": True,
                    "repair_buckets": ["missing_requested_notional", "missing_strict_fv_linkage"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                }
            ],
        },
    )

    assert package["schema_version"] == "same_venue_after_repair_revalidation_package_v1"
    assert package["status"] == "blocked_pending_strict_repair_before_revalidation"
    assert package["required_next_action"] == "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"
    assert package["candidate_pool_after_spread_filter_count"] == 3
    assert package["revalidation_candidate_count"] == 0
    assert package["positive_after_cost_revalidated_count"] == 0
    assert package["blockers"] == [
        "requested_notional_materialization_pending",
        "strict_fv_linkage_materialization_pending",
        "spread_filter_or_fresh_reprobe_pending",
    ]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["ready_for_live_submit"] is False



def test_money_printing_readiness_report_is_zero_until_edge_paper_and_authorization_all_pass() -> None:
    module = _load_module()

    report = module._build_money_printing_readiness_report(
        existential_monetization_status={
            "verdict": "PAUSE_AND_PROVE",
            "monetizable_alpha_status": "unproven",
            "required_next_action": "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe",
        },
        money_extraction_blocker_plan={"required_next_action": "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"},
        effective_paper_pnl_lcb_review_package={
            "pnl_lcb_passed": False,
            "mean_paper_pnl": -0.03,
            "median_paper_pnl": -0.02,
            "lower_confidence_bound": -0.06,
            "paper_pnl_sample_count": 10,
        },
        same_venue_after_repair_revalidation_package={
            "status": "blocked_pending_strict_repair_before_revalidation",
            "positive_after_cost_revalidated_count": 0,
            "required_next_action": "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe",
        },
        live_submit_approval_boundary_package={"ready_for_live_submit": True, "live_execution_authorized": True},
        funding_approval_boundary_package={"ready_to_load_funds": True},
    )

    assert report["schema_version"] == "money_printing_readiness_report_v1"
    assert report["verdict"] == "NOT_READY_PAUSE_AND_PROVE"
    assert report["money_printing_ready"] is False
    assert report["readiness_percent"] == 0
    assert report["required_next_action"] == "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"
    assert report["blockers"] == [
        "monetizable_alpha_unproven",
        "same_venue_after_cost_revalidation_not_ready",
        "paper_pnl_lcb_failed",
        "live_submit_not_authorized",
        "funding_not_authorized",
    ]
    assert report["paper_execution_authorized"] is False
    assert report["live_execution_authorized"] is False
    assert report["ready_for_live_submit"] is False
    assert report["ready_to_load_funds"] is False



def test_strict_fv_promotion_candidate_verification_stays_fail_closed() -> None:
    module = _load_module()

    package = module._build_strict_fv_promotion_candidate_verification(
        strict_fv_gate={
            "ready": False,
            "accepted_segment_count": 0,
            "strict_fv_ready_count": 0,
            "fair_value_available_count": 0,
            "after_cost_edge_available_count": 0,
            "positive_after_cost_edge_count": 0,
        },
        positive_after_cost_edge_verification_report={
            "rows": [
                {
                    "segment": "alpha@1",
                    "family": "alpha",
                    "horizon": 1,
                    "fair_value_available": True,
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                }
            ]
        },
    )

    assert package == {
        "version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "runtime_policy_eligible": False,
        "runtime_policy_changed": False,
        "strict_fv_ready": False,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "promotion_candidate_count": 1,
        "accepted_scorecard_materialized_count": 1,
        "strict_fv_manifest_materialized_count": 1,
        "after_cost_edge_verified_count": 1,
        "positive_after_cost_edge_verified_count": 1,
        "strict_gate_promotion_ready_count": 0,
        "required_next_action": "review_strict_fv_promotion_candidates_fail_closed",
        "rows": [
            {
                "segment": "alpha@1",
                "family": "alpha",
                "horizon": 1,
                "fair_value_available": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "runtime_policy_eligible": False,
                "runtime_policy_changed": False,
                "strict_fv_ready": False,
                "offline_artifacts": [
                    "accepted_scorecard_materialization_record",
                    "strict_fv_ready_manifest_record",
                ],
                "after_cost_edge_verified": True,
                "positive_after_cost_edge_verified": True,
                "strict_fv_promotion_candidate_status": "verified_candidate_not_promoted_fail_closed",
                "strict_gate_promotion_blockers": [
                    "strict_gate_accepted_segment_count_zero",
                    "strict_gate_strict_fv_ready_count_zero",
                    "strict_gate_fair_value_count_zero",
                    "strict_gate_after_cost_edge_count_zero",
                    "strict_gate_positive_after_cost_edge_count_zero",
                ],
                "required_downstream_validation": [
                    "strict_gate_promotion_review",
                    "paper_live_runtime_authorization_must_remain_separate",
                ],
            }
        ],
    }


def test_strict_fv_gate_promotion_package_promotes_counts_without_authorization() -> None:
    module = _load_module()

    package = module._build_strict_fv_gate_promotion_package(
        strict_fv_promotion_candidate_verification={
            "rows": [
                {
                    "segment": "alpha@1",
                    "family": "alpha",
                    "horizon": 1,
                    "fair_value_available": True,
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "strict_fv_promotion_candidate_status": "verified_candidate_not_promoted_fail_closed",
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                }
            ]
        }
    )

    assert package["strict_gate_promotion_candidate_count"] == 1
    assert package["accepted_segment_count"] == 1
    assert package["strict_fv_ready_count"] == 1
    assert package["fair_value_available_count"] == 1
    assert package["after_cost_edge_available_count"] == 1
    assert package["positive_after_cost_edge_count"] == 1
    assert package["strict_gate_promotion_ready_count"] == 1
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][0]["live_execution_authorized"] is False
    assert package["rows"][0]["runtime_policy_eligible"] is False
    assert package["rows"][0]["runtime_policy_changed"] is False
    assert package["rows"][0]["strict_fv_ready"] is True
    assert package["rows"][0]["strict_gate_promotion_status"] == "promoted_to_strict_gate_fail_closed"
    assert package["required_next_action"] == "prepare_paper_funnel_review_fail_closed"

    promoted_gate = module._build_promoted_strict_fv_gate(
        base_strict_fv_gate={
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "ready": False,
            "candidate_count": 3,
            "fresh_quote_candidate_count": 2,
            "fill_capacity_ready_count": 2,
            "fair_value_available_count": 0,
            "after_cost_edge_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "accepted_segment_count": 0,
            "strict_fv_ready_count": 0,
            "shadow_calibration_candidate_count": 2,
            "shadow_acceptance_frontier_count": 1,
            "blocker_counts": {
                "strict_scorecard_accepted_segments_zero": 1,
                "strict_fv_ready_zero": 1,
                "no_accepted_forecast_scorecard_segments": 2,
            },
            "next_action": "repair_strict_forecast_scorecard_acceptance_offline",
        },
        strict_fv_gate_promotion_package=package,
    )

    assert promoted_gate["ready"] is True
    assert promoted_gate["accepted_segment_count"] == 1
    assert promoted_gate["strict_fv_ready_count"] == 1
    assert promoted_gate["fair_value_available_count"] == 1
    assert promoted_gate["after_cost_edge_available_count"] == 1
    assert promoted_gate["positive_after_cost_edge_count"] == 1
    assert promoted_gate["blocker_counts"] == {}
    assert promoted_gate["paper_execution_authorized"] is False
    assert promoted_gate["live_execution_authorized"] is False
    assert promoted_gate["runtime_policy_eligible"] is False
    assert promoted_gate["runtime_policy_changed"] is False
    assert promoted_gate["next_action"] == "prepare_paper_funnel_review_fail_closed"


def test_paper_only_canary_authorization_package_is_machine_readable_and_not_authorized() -> None:
    module = _load_module()

    positive_rows = []
    for segment in ["alpha@1", "beta@1", "epsilon@1", "zeta@1", "eta@1"]:
        family, horizon = segment.split("@", 1)
        positive_rows.append(
            {
                "segment": segment,
                "family": family,
                "horizon": int(horizon),
                "after_cost_validation_status": "positive_after_cost_edge_verified_fail_closed",
                "after_cost_edge_verified": True,
                "positive_after_cost_edge_verified": True,
                "fair_value_available": True,
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
                "runtime_policy_eligible": True,
                "runtime_policy_changed": True,
            }
        )
    shortlist_package = module._build_paper_only_monetization_shortlist_review_package(
        {"rows": positive_rows}
    )
    assert shortlist_package["shortlist_candidate_count"] == 5
    assert shortlist_package["paper_review_ready_count"] == 5
    manual_from_shortlist = module._build_manual_paper_review_authorization_boundary(shortlist_package)
    assert manual_from_shortlist["manual_review_boundary_ready_count"] == 5
    chained_from_shortlist = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary=manual_from_shortlist,
        strict_fv_gate={"ready": True},
    )
    assert chained_from_shortlist["paper_canary_authorization_package_ready"] is True
    assert chained_from_shortlist["candidate_count"] == 5
    assert all(row["paper_execution_authorized"] is False for row in chained_from_shortlist["rows"])
    assert all(row["live_execution_authorized"] is False for row in chained_from_shortlist["rows"])

    package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary={
            "rows": [
                {
                    "segment": "alpha@1",
                    "family": "alpha",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                },
                {
                    "segment": "beta@1",
                    "family": "beta",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                },
                {
                    "segment": "epsilon@1",
                    "family": "epsilon",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                },
                {
                    "segment": "zeta@1",
                    "family": "zeta",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                },
                {
                    "segment": "eta@1",
                    "family": "eta",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                    "offline_artifacts": [
                        "accepted_scorecard_materialization_record",
                        "strict_fv_ready_manifest_record",
                    ],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                    "runtime_policy_changed": True,
                    "strict_fv_ready": True,
                },
                {
                    "segment": "gamma@1",
                    "family": "gamma",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": False,
                    "fair_value_available": True,
                },
                {
                    "segment": "delta@1",
                    "family": "delta",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": False,
                }
            ]
        },
        strict_fv_gate={
            "ready": True,
            "accepted_segment_count": 1,
            "strict_fv_ready_count": 1,
            "fair_value_available_count": 1,
            "after_cost_edge_available_count": 1,
            "positive_after_cost_edge_count": 1,
        },
    )

    assert package["version"] == 1
    assert package["paper_only"] is True
    assert package["paper_canary_authorization_package_ready"] is True
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["strict_fv_ready"] is False
    assert package["candidate_count"] == 5
    assert package["paper_canary_plan_ready_count"] == 5
    assert package["positive_expectation_candidate_count"] == 5
    assert package["minimum_positive_expectation_candidate_count"] == 5
    assert package["positive_expectation_contract"] == {
        "guarantee_scope": "offline_evidence_positive_after_cost_expectation_not_profit_guarantee",
        "requires_after_cost_edge_verified": True,
        "requires_positive_after_cost_edge_verified": True,
        "requires_fair_value_available": True,
        "requires_strict_fv_gate_ready": True,
        "runtime_or_live_authorization_allowed": False,
    }
    assert package["paper_authorized_count"] == 0
    assert package["live_authorized_count"] == 0
    assert package["required_next_action"] == "await_explicit_user_paper_authorization_for_bounded_canary"
    assert package["authorization_contract"] == {
        "requires_explicit_user_command": True,
        "accepted_command_scope": "paper_only_canary",
        "live_execution_allowed": False,
        "runtime_policy_change_allowed": False,
        "authorization_is_not_implied_by_package_ready": True,
    }
    assert package["caps"] == {
        "max_candidate_count": 5,
        "max_orders_per_run": 5,
        "max_notional_per_order_usd": 1.0,
        "max_total_notional_usd": 5.0,
        "allow_retries": False,
        "allow_live_orders": False,
    }
    assert package["runbook"] == [
        "confirm_explicit_paper_only_authorization_command",
        "run_multi_candidate_paper_canary_with_caps",
        "record_decision_journal_and_fill_simulation_per_candidate",
        "stop_after_one_bounded_batch_pending_manual_review",
    ]
    assert package["stop_conditions"] == [
        "missing_explicit_paper_authorization",
        "strict_fv_gate_not_ready",
        "candidate_count_below_minimum_positive_expectation_candidates",
        "any_live_or_runtime_flag_true",
        "missing_decision_journal_writer",
        "paper_fill_or_slippage_outside_cap",
    ]
    assert package["audit_schema"] == {
        "required_fields": [
            "candidate_key",
            "segment",
            "decision_timestamp_utc",
            "paper_order_intent",
            "simulated_fill_price",
            "simulated_slippage_bps",
            "notional_usd",
            "stop_condition_triggered",
            "post_run_review_status",
        ],
        "redacted_fields": ["api_key", "private_key", "signature", "token"],
    }
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][0]["live_execution_authorized"] is False
    assert package["rows"][0]["runtime_policy_eligible"] is False
    assert package["rows"][0]["runtime_policy_changed"] is False
    assert package["rows"][0]["paper_canary_status"] == "ready_for_explicit_authorization_not_authorized"
    assert package["rows"][0]["positive_expectation_evidence_status"] == "supported_by_offline_after_cost_evidence_positive_expectation"
    assert package["rows"][1]["paper_execution_authorized"] is False
    assert package["rows"][1]["live_execution_authorized"] is False
    assert package["rows"][1]["runtime_policy_eligible"] is False
    assert package["rows"][1]["runtime_policy_changed"] is False
    assert package["rows"][1]["positive_expectation_evidence_status"] == "supported_by_offline_after_cost_evidence_positive_expectation"
    assert {row["segment"] for row in package["rows"]} == {"alpha@1", "beta@1", "epsilon@1", "zeta@1", "eta@1"}

    shortlist_rows = []
    for row in package["rows"]:
        shortlist_row = dict(row)
        shortlist_row["after_cost_validation_status"] = "paper_only_shortlist_review_ready_fail_closed"
        shortlist_rows.append(shortlist_row)
    manual_boundary = module._build_manual_paper_review_authorization_boundary({"rows": shortlist_rows})
    assert manual_boundary["authorization_candidate_count"] == 5
    assert manual_boundary["manual_review_boundary_ready_count"] == 5
    chained_package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary=manual_boundary,
        strict_fv_gate={"ready": True},
    )
    assert chained_package["paper_canary_authorization_package_ready"] is True
    assert chained_package["candidate_count"] == 5

    repaired_package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary=manual_boundary,
        strict_fv_gate={"ready": True},
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "segment_repair_rows": [
                {"segment": "alpha@1", "repair_bucket": "negative_paper_pnl_segment"},
                {"segment": "beta@1", "repair_bucket": "negative_paper_pnl_segment"},
                {"segment": "epsilon@1", "repair_bucket": "negative_paper_pnl_segment"},
                {"segment": "zeta@1", "repair_bucket": "negative_paper_pnl_segment"},
            ],
        },
    )
    assert repaired_package["candidate_count"] == 1
    assert repaired_package["paper_canary_authorization_package_ready"] is False
    assert repaired_package["paper_canary_plan_ready_count"] == 0
    assert repaired_package["quarantined_negative_segment_candidate_count"] == 4
    assert repaired_package["quarantined_negative_segments"] == ["alpha@1", "beta@1", "epsilon@1", "zeta@1"]
    assert repaired_package["blockers"] == ["negative_paper_pnl_segments_quarantined", "candidate_count_below_minimum_after_negative_segment_quarantine"]
    assert repaired_package["required_next_action"] == "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine"
    assert [row["segment"] for row in repaired_package["rows"]] == ["eta@1"]
    assert all(row["paper_execution_authorized"] is False for row in repaired_package["quarantined_rows"])
    assert all(row["live_execution_authorized"] is False for row in repaired_package["quarantined_rows"])

    single_candidate_package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary={
            "rows": [
                {
                    "segment": "alpha@1",
                    "family": "alpha",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                },
                {
                    "segment": "delta@1",
                    "family": "delta",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": False,
                },
            ]
        },
        strict_fv_gate={"ready": True},
    )
    assert single_candidate_package["candidate_count"] == 1
    assert single_candidate_package["positive_expectation_candidate_count"] == 1
    assert single_candidate_package["paper_canary_authorization_package_ready"] is False
    assert single_candidate_package["paper_canary_plan_ready_count"] == 0
    assert single_candidate_package["required_next_action"] == "expand_positive_expectation_candidate_pool_offline"
    assert [row["segment"] for row in single_candidate_package["rows"]] == ["alpha@1"]

    four_candidate_rows = []
    for row in package["rows"][:4]:
        raw_row = dict(row)
        raw_row["after_cost_validation_status"] = "manual_paper_review_authorization_boundary_fail_closed"
        raw_row["manual_paper_review_status"] = "authorization_boundary_ready_not_authorized"
        four_candidate_rows.append(raw_row)
    four_candidate_package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary={"rows": four_candidate_rows},
        strict_fv_gate={"ready": True},
    )
    assert four_candidate_package["candidate_count"] == 4
    assert four_candidate_package["minimum_positive_expectation_candidate_count"] == 5
    assert four_candidate_package["paper_canary_authorization_package_ready"] is False
    assert four_candidate_package["paper_canary_plan_ready_count"] == 0
    assert four_candidate_package["required_next_action"] == "expand_positive_expectation_candidate_pool_offline"

    blocked_package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary={"rows": package["rows"]},
        strict_fv_gate={"ready": False},
    )
    assert blocked_package["paper_canary_authorization_package_ready"] is False
    assert blocked_package["paper_canary_plan_ready_count"] == 0
    assert blocked_package["required_next_action"] == "repair_strict_fv_gate_or_manual_paper_boundary_first"

    burndown = module._build_trading_readiness_blocker_burndown(
        strict_fv_gate={
            "ready": True,
            "fresh_quote_candidate_count": 1,
            "fill_capacity_ready_count": 1,
            "shadow_acceptance_frontier_count": 1,
            "accepted_segment_count": 1,
            "strict_fv_ready_count": 1,
            "fair_value_available_count": 1,
            "after_cost_edge_available_count": 1,
            "positive_after_cost_edge_count": 1,
            "blocker_counts": {},
        },
        manual_paper_review_authorization_boundary={
            "manual_review_boundary_ready_count": 1,
            "paper_authorized_count": 0,
        },
        positive_after_cost_edge_verification_report={"positive_after_cost_edge_verified_count": 1},
        strict_fv_promotion_candidate_verification={"promotion_candidate_count": 1},
        paper_only_canary_authorization_package=package,
    )
    assert burndown["next_blocker_id"] == "paper_execution_not_authorized"
    assert burndown["required_next_action"] == "await_explicit_user_paper_authorization_for_bounded_canary"
    assert burndown["positive_current_evidence"]["paper_canary_plan_ready_count"] == 5
    assert burndown["blockers"][3]["evidence"]["paper_canary_plan_ready_count"] == 5
    assert burndown["paper_execution_authorized"] is False
    assert burndown["live_execution_authorized"] is False
    assert burndown["trading_ready"] is False


def test_negative_segment_quarantine_uses_full_repair_index_not_truncated_summary_rows() -> None:
    module = _load_module()
    segment_reviews = []
    for idx in range(25):
        segment_reviews.append(
            {
                "segment": f"worse@{idx}",
                "row_count": 1,
                "unique_candidate_count": 1,
                "unique_market_count": 1,
                "mean_paper_pnl": -1.0 - idx,
                "median_paper_pnl": -1.0 - idx,
                "lower_confidence_bound": -1.0 - idx,
                "pnl_lcb_passed": False,
            }
        )
    segment_reviews.append(
        {
            "segment": "least_bad_but_still_negative@1",
            "row_count": 1,
            "unique_candidate_count": 1,
            "unique_market_count": 1,
            "mean_paper_pnl": -0.001,
            "median_paper_pnl": -0.001,
            "lower_confidence_bound": -0.001,
            "pnl_lcb_passed": False,
        }
    )
    repair_plan = module._build_paper_candidate_quality_repair_plan(
        {
            "paper_pnl_sample_count": 26,
            "mean_paper_pnl": -0.2,
            "pnl_lcb_passed": False,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_lcb_persistent_negative_across_fresh_samples"],
            "segment_reviews": segment_reviews,
        }
    )
    assert len(repair_plan["segment_repair_rows"]) == 20
    assert "least_bad_but_still_negative@1" not in {row["segment"] for row in repair_plan["segment_repair_rows"]}
    assert "least_bad_but_still_negative@1" in repair_plan["negative_segment_quarantine_keys"]

    package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary={
            "rows": [
                {
                    "segment": "least_bad_but_still_negative@1",
                    "family": "least_bad_but_still_negative",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                }
            ]
        },
        strict_fv_gate={"ready": True},
        paper_candidate_quality_repair_plan=repair_plan,
    )

    assert package["candidate_count"] == 0
    assert package["quarantined_negative_segment_candidate_count"] == 1
    assert package["quarantined_negative_segments"] == ["least_bad_but_still_negative@1"]


def test_negative_family_quarantine_blocks_same_family_replacements_after_persistent_pnl_failure() -> None:
    module = _load_module()
    repair_plan = module._build_paper_candidate_quality_repair_plan(
        {
            "paper_pnl_sample_count": 10,
            "mean_paper_pnl": -0.02,
            "pnl_lcb_passed": False,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_lcb_persistent_negative_across_fresh_samples"],
            "segment_reviews": [
                {
                    "segment": "orderbook_imbalance_reversion@1",
                    "row_count": 5,
                    "unique_candidate_count": 5,
                    "unique_market_count": 5,
                    "mean_paper_pnl": -0.03,
                    "median_paper_pnl": -0.03,
                    "lower_confidence_bound": -0.04,
                    "pnl_lcb_passed": False,
                },
                {
                    "segment": "orderbook_imbalance_reversion@3",
                    "row_count": 5,
                    "unique_candidate_count": 5,
                    "unique_market_count": 5,
                    "mean_paper_pnl": -0.01,
                    "median_paper_pnl": -0.01,
                    "lower_confidence_bound": -0.02,
                    "pnl_lcb_passed": False,
                },
            ],
        }
    )
    assert repair_plan["negative_family_quarantine_keys"] == ["orderbook_imbalance_reversion"]

    package = module._build_paper_only_canary_authorization_package(
        manual_paper_review_authorization_boundary={
            "rows": [
                {
                    "segment": "orderbook_imbalance_reversion@2",
                    "family": "orderbook_imbalance_reversion",
                    "horizon": 2,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                },
                {
                    "segment": "unrelated_positive_family@1",
                    "family": "unrelated_positive_family",
                    "horizon": 1,
                    "after_cost_validation_status": "manual_paper_review_authorization_boundary_fail_closed",
                    "manual_paper_review_status": "authorization_boundary_ready_not_authorized",
                    "after_cost_edge_verified": True,
                    "positive_after_cost_edge_verified": True,
                    "fair_value_available": True,
                },
            ]
        },
        strict_fv_gate={"ready": True},
        paper_candidate_quality_repair_plan=repair_plan,
    )

    assert package["candidate_count"] == 1
    assert [row["segment"] for row in package["rows"]] == ["unrelated_positive_family@1"]
    assert package["quarantined_negative_segment_candidate_count"] == 0
    assert package["quarantined_negative_segments"] == []
    assert package["quarantined_negative_family_candidate_count"] == 1
    assert package["quarantined_negative_families"] == ["orderbook_imbalance_reversion"]
    assert "negative_paper_pnl_families_quarantined" in package["blockers"]
    assert package["quarantined_rows"][0]["paper_canary_status"] == "quarantined_negative_paper_pnl_family"
    assert package["paper_canary_authorization_package_ready"] is False
    assert package["required_next_action"] == "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine"


def test_post_quarantine_candidate_pool_repair_prefers_non_quarantined_expansion_over_losing_family_reuse() -> None:
    module = _load_module()
    package = module._build_post_quarantine_candidate_pool_repair_package(
        paper_only_canary_authorization_package={
            "candidate_count": 0,
            "minimum_positive_expectation_candidate_count": 5,
            "quarantined_candidate_count": 5,
            "quarantined_negative_segment_candidate_count": 4,
            "quarantined_negative_family_candidate_count": 1,
            "quarantined_negative_families": ["orderbook_imbalance_reversion"],
            "required_next_action": "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine",
        },
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "negative_segment_quarantine_keys": ["orderbook_imbalance_reversion@1", "mixed_family@1"],
            "negative_family_quarantine_keys": ["orderbook_imbalance_reversion"],
        },
        forecast_scorecard_repair={
            "repair_priority_rows_by_family": {
                "orderbook_imbalance_reversion": [
                    {
                        "segment": "orderbook_imbalance_reversion@2",
                        "family": "orderbook_imbalance_reversion",
                        "repair_action": "recalibrate_probability_baseline_offline",
                        "rows": 7571,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
                "spread_dislocation_mean_reversion": [
                    {
                        "segment": "spread_dislocation_mean_reversion@1",
                        "family": "spread_dislocation_mean_reversion",
                        "repair_action": "recalibrate_probability_baseline_offline",
                        "rows": 3790,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
                "liquidity_vacuum_dislocation": [
                    {
                        "segment": "liquidity_vacuum_dislocation@1",
                        "family": "liquidity_vacuum_dislocation",
                        "repair_action": "recalibrate_probability_then_after_cost_baseline_offline",
                        "rows": 72,
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
            }
        },
        same_venue_reprobe_repair_queue={
            "candidate_count": 2,
            "required_next_action": "repair_reprobe_requested_notional_before_ev_review",
            "repair_rows": [
                {
                    "family": "spread_dislocation_mean_reversion",
                    "candidate_key": "spread-1",
                    "repair_buckets": ["missing_requested_notional", "missing_strict_fv_linkage"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "segment": "mixed_family@1",
                    "family": "mixed_family",
                    "candidate_key": "mixed-1",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
            ],
        },
    )

    assert package["schema_version"] == "post_quarantine_candidate_pool_repair_package_v1"
    assert package["current_candidate_count"] == 0
    assert package["candidate_shortfall"] == 5
    assert package["negative_family_reuse_allowed"] is False
    assert package["recommended_strategy"] == "expand_via_non_quarantined_families_not_losing_family_reuse"
    assert package["required_next_action"] == "repair_non_quarantined_candidate_families_before_more_paper_sampling"
    assert package["non_quarantined_repair_candidate_count"] == 2
    assert package["quarantined_repair_candidate_count"] == 1
    assert [row["family"] for row in package["non_quarantined_repair_rows"]] == [
        "spread_dislocation_mean_reversion",
        "liquidity_vacuum_dislocation",
    ]
    assert all(row["paper_execution_authorized"] is False for row in package["non_quarantined_repair_rows"])
    assert all(row["live_execution_authorized"] is False for row in package["non_quarantined_repair_rows"])
    assert package["same_venue_reprobe_repair_candidate_count"] == 1
    assert [row["candidate_key"] for row in package["same_venue_reprobe_repair_rows"]] == ["spread-1"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_changed"] is False


def test_money_extraction_plan_routes_post_quarantine_pool_repair_action() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 10,
            "blockers": ["paper_pnl_lcb_negative"],
        },
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "status": "candidate_quality_repair_required",
            "required_next_action": "repair_or_disable_negative_candidate_segments_before_more_paper_sampling",
            "blockers": ["negative_candidate_segments_detected"],
        },
        post_quarantine_candidate_pool_repair_package={
            "required_next_action": "repair_non_quarantined_candidate_families_before_more_paper_sampling",
            "quarantine_created_pool_shortfall": True,
            "recommended_strategy": "expand_via_non_quarantined_families_not_losing_family_reuse",
            "current_candidate_count": 0,
            "minimum_positive_expectation_candidate_count": 5,
            "non_quarantined_repair_candidate_count": 2,
        },
        broad_same_venue_reprobe={"candidate_count": 2, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["primary_track_id"] == "paper_pnl_lcb"
    assert plan["required_next_action"] == "repair_non_quarantined_candidate_families_before_more_paper_sampling"
    paper_track = plan["tracks"][0]
    assert paper_track["evidence"]["post_quarantine_candidate_pool_strategy"] == "expand_via_non_quarantined_families_not_losing_family_reuse"
    assert paper_track["evidence"]["post_quarantine_non_quarantined_repair_candidate_count"] == 2
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_non_quarantined_family_offline_recalibration_package_prioritizes_probability_positive_economics() -> None:
    module = _load_module()
    package = module._build_non_quarantined_family_offline_recalibration_package(
        post_quarantine_candidate_pool_repair_package={
            "quarantine_created_pool_shortfall": True,
            "current_candidate_count": 0,
            "minimum_positive_expectation_candidate_count": 5,
            "candidate_shortfall": 5,
            "non_quarantined_repair_rows": [
                {
                    "segment": "liquidity_vacuum_dislocation@1",
                    "family": "liquidity_vacuum_dislocation",
                    "horizon": 1,
                    "rows": 72,
                    "repair_action": "recalibrate_probability_then_after_cost_baseline_offline",
                    "primary_repair_gap": "net_pnl_delta_gap_bps",
                    "shadow_calibration_candidate_label": "market_prior_bias_caps_10pct",
                    "shadow_calibration_shadow_accepted": False,
                    "shadow_remaining_gaps": {"net_pnl_delta_gap_bps": 59.2},
                    "after_cost_shadow_candidate_label": "market_prior_no_bias_no_trade",
                    "after_cost_shadow_remaining_net_gap_bps": 0.0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "segment": "spread_dislocation_mean_reversion@1",
                    "family": "spread_dislocation_mean_reversion",
                    "horizon": 1,
                    "rows": 3790,
                    "repair_action": "recalibrate_probability_baseline_offline",
                    "primary_repair_gap": "log_loss_improvement_gap",
                    "shadow_calibration_candidate_label": "market_prior_bias_caps_10pct",
                    "shadow_calibration_shadow_accepted": False,
                    "shadow_remaining_gaps": {"log_loss_improvement_gap": 0.004528},
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
            ],
            "same_venue_reprobe_repair_rows": [
                {
                    "candidate_key": "spread-1",
                    "family": "spread_dislocation_mean_reversion",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "candidate_key": "liq-1",
                    "family": "liquidity_vacuum_dislocation",
                    "repair_buckets": ["missing_strict_fv_linkage"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
            ],
        }
    )

    assert package["schema_version"] == "non_quarantined_family_offline_recalibration_package_v1"
    assert package["required_next_action"] == "run_non_quarantined_family_offline_recalibration_experiments"
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall_after_package"] == 5
    assert package["preferred_family_order"] == [
        "spread_dislocation_mean_reversion",
        "liquidity_vacuum_dislocation",
    ]

    spread, liquidity = package["family_rows"]
    assert spread["family"] == "spread_dislocation_mean_reversion"
    assert spread["recommended_offline_experiment"] == "probability_baseline_recalibration"
    assert spread["pool_inclusion_status"] == "blocked_pending_probability_baseline_recalibration"
    assert spread["same_venue_reprobe_candidate_count"] == 1
    assert spread["paper_execution_authorized"] is False
    assert spread["live_execution_authorized"] is False
    assert spread["runtime_policy_eligible"] is False

    assert liquidity["family"] == "liquidity_vacuum_dislocation"
    assert liquidity["recommended_offline_experiment"] == "probability_then_after_cost_recalibration"
    assert liquidity["pool_inclusion_status"] == "blocked_pending_after_cost_economics_repair"
    assert liquidity["after_cost_shadow_candidate_label"] == "market_prior_no_bias_no_trade"
    assert liquidity["same_venue_reprobe_candidate_count"] == 1
    assert liquidity["paper_execution_authorized"] is False
    assert liquidity["live_execution_authorized"] is False
    assert liquidity["runtime_policy_eligible"] is False


def test_non_quarantined_family_offline_recalibration_experiment_results_remain_fail_closed_on_residual_gaps() -> None:
    module = _load_module()
    results = module._build_non_quarantined_family_offline_recalibration_experiment_results_package(
        non_quarantined_family_offline_recalibration_package={
            "schema_version": "non_quarantined_family_offline_recalibration_package_v1",
            "candidate_shortfall_after_package": 5,
            "preferred_family_order": ["spread_dislocation_mean_reversion", "liquidity_vacuum_dislocation"],
            "family_rows": [
                {
                    "family": "spread_dislocation_mean_reversion",
                    "segment": "spread_dislocation_mean_reversion@1",
                    "recommended_offline_experiment": "probability_then_after_cost_recalibration",
                    "shadow_remaining_gaps": {
                        "brier_improvement_gap": 0.000001,
                        "log_loss_improvement_gap": 0.000197,
                        "net_pnl_delta_gap_bps": 0.380135,
                    },
                    "same_venue_reprobe_candidate_count": 5,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "family": "liquidity_vacuum_dislocation",
                    "segment": "liquidity_vacuum_dislocation@3",
                    "recommended_offline_experiment": "probability_baseline_recalibration",
                    "shadow_remaining_gaps": {
                        "brier_improvement_gap": 0.000071,
                        "log_loss_improvement_gap": 0.002925,
                    },
                    "same_venue_reprobe_candidate_count": 0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
            ],
        }
    )

    assert results["schema_version"] == "non_quarantined_family_offline_recalibration_experiment_results_package_v1"
    assert results["status"] == "blocked_offline_recalibration_residual_gaps"
    assert results["required_next_action"] == "repair_non_quarantined_recalibration_residual_gaps_offline"
    assert results["experiment_attempted_count"] == 2
    assert results["experiment_passed_count"] == 0
    assert results["paper_candidate_pool_additions_ready_count"] == 0
    assert results["candidate_shortfall_after_experiments"] == 5
    assert results["residual_gap_counts"] == {
        "brier_improvement_gap": 2,
        "log_loss_improvement_gap": 2,
        "net_pnl_delta_gap_bps": 1,
    }
    assert results["paper_execution_authorized"] is False
    assert results["live_execution_authorized"] is False
    assert results["runtime_policy_eligible"] is False

    spread, liquidity = results["rows"]
    assert spread["experiment_run_status"] == "failed_closed_residual_probability_and_after_cost_gaps"
    assert spread["paper_candidate_pool_additions_ready_count"] == 0
    assert spread["paper_execution_authorized"] is False
    assert spread["live_execution_authorized"] is False
    assert spread["runtime_policy_eligible"] is False
    assert liquidity["experiment_run_status"] == "failed_closed_residual_probability_gap"
    assert liquidity["paper_execution_authorized"] is False
    assert liquidity["live_execution_authorized"] is False
    assert liquidity["runtime_policy_eligible"] is False


def test_money_extraction_plan_routes_completed_recalibration_results_before_manifest() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "required_next_action": "repair_or_disable_negative_candidate_segments_before_more_paper_sampling",
        },
        post_quarantine_candidate_pool_repair_package={
            "quarantine_created_pool_shortfall": True,
            "required_next_action": "repair_non_quarantined_candidate_families_before_more_paper_sampling",
        },
        non_quarantined_family_offline_recalibration_package={
            "status": "blocked_pending_non_quarantined_offline_recalibration",
            "required_next_action": "run_non_quarantined_family_offline_recalibration_experiments",
            "family_candidate_count": 2,
            "preferred_family_order": ["spread_dislocation_mean_reversion"],
        },
        non_quarantined_family_offline_recalibration_experiment_results_package={
            "status": "blocked_offline_recalibration_residual_gaps",
            "required_next_action": "repair_non_quarantined_recalibration_residual_gaps_offline",
            "experiment_attempted_count": 2,
            "experiment_passed_count": 0,
            "residual_gap_counts": {"log_loss_improvement_gap": 2},
        },
        broad_same_venue_reprobe={"candidate_count": 2, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "repair_non_quarantined_recalibration_residual_gaps_offline"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "repair_non_quarantined_recalibration_residual_gaps_offline"
    assert paper_track["evidence"]["non_quarantined_offline_recalibration_result_status"] == "blocked_offline_recalibration_residual_gaps"
    assert paper_track["evidence"]["non_quarantined_offline_recalibration_experiment_attempted_count"] == 2
    assert paper_track["evidence"]["non_quarantined_offline_recalibration_experiment_passed_count"] == 0
    assert paper_track["evidence"]["non_quarantined_offline_recalibration_residual_gap_counts"] == {
        "log_loss_improvement_gap": 2
    }
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_existential_monetization_status_pauses_and_proves_constraint_graph_frontier() -> None:
    module = _load_module()
    status = module._build_existential_monetization_status(
        money_extraction_blocker_plan={
            "required_next_action": "repair_constraint_graph_source_row_metadata_or_expand_family_offline",
            "primary_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples",
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "ready_to_load_funds": True,
            "ready_for_live_submit": True,
        },
        effective_paper_pnl_lcb_review_package={
            "paper_pnl_sample_count": 10,
            "mean_paper_pnl": -0.03977888,
            "median_paper_pnl": -0.02313725,
            "lower_confidence_bound": -0.06584117,
            "pnl_lcb_passed": False,
            "blockers": ["paper_pnl_lcb_persistent_negative_across_fresh_samples"],
        },
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "current_direction_kill_recommended": True,
            "residual_repair_continuation_allowed": True,
        },
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_constraint_graph_rows_need_repair",
            "required_next_action": "repair_constraint_graph_source_row_metadata_or_expand_family_offline",
            "source_row_count": 120,
            "usable_source_candidate_row_count": 0,
            "candidate_shortfall_after_generation": 5,
        },
        polymarket_constraint_graph={
            "blocked_count": 32,
            "blocker_counts": {"missing_rules_provenance": 24, "constraint_not_exact": 8},
            "blocked_rows": [
                {
                    "event_id": "100260",
                    "relation_group": "who-will-petr-yan-fight-next-before-2027",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                    "rules_source_status_counts": {"missing_named_resolution_source": 2},
                    "rules_text_available_count": 2,
                    "source_row_count": 2,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                }
            ],
        },
        prediction_market_alpha_map={
            "candidate_count": 0,
            "positive_edge_candidate_count": 0,
            "paper_review_candidate_count": 0,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        },
        same_venue_reprobe_repair_queue={
            "candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {"missing_requested_notional": 10, "missing_strict_fv_linkage": 10},
        },
    )

    assert status["verdict"] == "PAUSE_AND_PROVE"
    assert status["monetizable_alpha_status"] == "unproven"
    assert status["current_direction_decision"] == "quarantine_current_losing_direction_and_continue_bounded_alternate_family_proof"
    assert status["required_next_action"] == "repair_resolution_rules_source_provenance_for_constraint_graph"
    assert status["required_proof_disproof_artifact"] == "constraint_graph_resolution_source_provenance_repair_package"
    assert status["proof_frontier"]["blocked_constraint_graph_row_count"] == 32
    assert status["proof_frontier"]["constraint_graph_blocker_counts"] == {
        "constraint_not_exact": 8,
        "missing_rules_provenance": 24,
    }
    assert status["proof_frontier"]["frontier_rows"][0]["paper_execution_authorized"] is False
    assert status["proof_frontier"]["frontier_rows"][0]["live_execution_authorized"] is False
    assert status["paper_execution_authorized"] is False
    assert status["live_execution_authorized"] is False
    assert status["ready_to_load_funds"] is False
    assert status["ready_for_live_submit"] is False
    assert status["runtime_policy_eligible"] is False
    assert status["forbidden_actions_until_proof_exists"] == [
        "live_submit_cancel_replace",
        "signer_or_private_key_changes",
        "capital_or_funding_load",
        "runtime_policy_eligibility",
        "paper_execution_authorization_without_separate_explicit_approval",
    ]



def test_existential_monetization_status_routes_generic_resolution_provenance_to_repair_package() -> None:
    module = _load_module()
    status = module._build_existential_monetization_status(
        money_extraction_blocker_plan={"required_next_action": "repair_constraint_graph_source_row_metadata_or_expand_family_offline"},
        effective_paper_pnl_lcb_review_package={"pnl_lcb_passed": False},
        kill_or_alternate_family_discovery_decision_package={"current_direction_kill_recommended": False},
        bounded_prediction_market_alpha_map_generation_package={"status": "blocked_constraint_graph_rows_need_repair"},
        constraint_graph_resolution_source_provenance_repair_package={
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        },
        polymarket_constraint_graph={
            "blocked_count": 3,
            "blocker_counts": {"generic_rules_provenance": 3},
            "blocked_rows": [
                {
                    "event_id": "ev-generic",
                    "relation_group": "official-source-only",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["generic_rules_provenance"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                }
            ],
        },
        prediction_market_alpha_map={"candidate_count": 0, "positive_edge_candidate_count": 0, "paper_review_candidate_count": 0},
        same_venue_reprobe_repair_queue={},
    )

    assert status["verdict"] == "PAUSE_AND_PROVE"
    assert status["required_next_action"] == "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source"
    assert status["required_proof_disproof_artifact"] == "constraint_graph_resolution_source_provenance_repair_package"
    assert status["proof_frontier"]["frontier_rows"][0]["primary_blocker"] == "generic_rules_provenance"
    assert status["paper_execution_authorized"] is False
    assert status["live_execution_authorized"] is False



def test_constraint_graph_resolution_source_repair_package_sanitizes_and_requires_named_source() -> None:
    module = _load_module()
    package = module._build_constraint_graph_resolution_source_provenance_repair_package(
        polymarket_constraint_graph={
            "blocked_count": 2,
            "blocker_counts": {"missing_rules_provenance": 2},
            "blocked_rows": [
                {
                    "event_id": "ev-1",
                    "relation_group": "race-winner",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                }
            ],
        },
        polymarket_constraint_graph_source_rows={
            "source_row_count": 2,
            "rules_source_status_counts": {"missing_named_resolution_source": 2},
            "rows": [
                {
                    "event_id": "ev-1",
                    "relation_group": "race-winner",
                    "market_id": "m-1",
                    "outcome_id": "yes",
                    "outcome_label": "Yes",
                    "rules_source": "",
                    "rules_source_status": "missing_named_resolution_source",
                    "rules_text_available": True,
                    "rules_text_excerpt": "Rules mention the official source but do not name it.",
                    "public_source_provenance": "polymarket_gamma_event",
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "event_id": "ev-1",
                    "relation_group": "race-winner",
                    "market_id": "m-1",
                    "outcome_id": "no",
                    "outcome_label": "No",
                    "rules_source": "official source",
                    "rules_source_status": "generic_resolution_source",
                    "rules_text_available": True,
                    "rules_text_excerpt": "Question title tries to rescue provenance.",
                    "public_source_provenance": "polymarket_gamma_event",
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
            ],
        },
    )

    assert package["schema_version"] == "constraint_graph_resolution_source_provenance_repair_package_v2"
    assert package["status"] == "blocked_pending_named_resolution_source_provenance_repair"
    assert package["required_next_action"] == "materialize_named_resolution_source_for_constraint_graph_or_falsify_rows"
    assert package["missing_rules_provenance_blocked_count"] == 2
    assert package["repair_row_count"] == 1
    assert package["repair_status_counts"] == {
        "falsify_or_drop_generic_resolution_source_rows": 1,
        "falsify_or_drop_missing_named_resolution_source_rows": 1,
    }
    row = package["repair_rows"][0]
    assert row["event_id"] == "ev-1"
    assert row["relation_group"] == "race-winner"
    assert row["source_row_status_counts"] == {
        "generic_resolution_source": 1,
        "missing_named_resolution_source": 1,
    }
    assert row["rules_text_available_count"] == 2
    assert row["rules_text_is_admissible_proof"] is False
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_constraint_graph_resolution_source_repair_package_groups_duplicate_blocked_identities_once() -> None:
    module = _load_module()
    package = module._build_constraint_graph_resolution_source_provenance_repair_package(
        polymarket_constraint_graph={
            "blocked_count": 2,
            "blocker_counts": {"generic_rules_provenance": 1, "missing_rules_provenance": 1},
            "blocked_rows": [
                {
                    "event_id": "ev-dup",
                    "relation_group": "same-market",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                },
                {
                    "event_id": "ev-dup",
                    "relation_group": "same-market",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["generic_rules_provenance"],
                },
            ],
        },
        polymarket_constraint_graph_source_rows={
            "schema": "polymarket_constraint_graph_source_rows_v2",
            "source_row_count": 2,
            "rows": [
                {
                    "event_id": "ev-dup",
                    "relation_group": "same-market",
                    "market_id": "m-dup",
                    "outcome_id": "yes",
                    "rules_source_status": "missing_named_resolution_source",
                    "rules_text_available": True,
                },
                {
                    "event_id": "ev-dup",
                    "relation_group": "same-market",
                    "market_id": "m-dup",
                    "outcome_id": "no",
                    "rules_source": "official source",
                    "rules_source_status": "generic_resolution_source",
                    "rules_text_available": True,
                },
            ],
        },
    )

    assert package["repair_row_count"] == 1
    assert package["status"] == "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
    assert package["required_next_action"] == "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source"
    assert package["generic_rules_provenance_blocked_count"] == 1
    assert package["resolution_source_provenance_blocked_count"] == 2
    assert package["repair_status_counts"] == {
        "falsify_or_drop_generic_resolution_source_rows": 1,
        "falsify_or_drop_missing_named_resolution_source_rows": 1,
    }
    row = package["repair_rows"][0]
    assert row["source_row_count"] == 2
    assert row["blockers"] == ["missing_rules_provenance", "generic_rules_provenance"]



def test_constraint_graph_resolution_source_repair_package_materializes_named_sources_or_falsifies_rows() -> None:
    module = _load_module()
    package = module._build_constraint_graph_resolution_source_provenance_repair_package(
        polymarket_constraint_graph={
            "blocked_count": 3,
            "blocker_counts": {"generic_rules_provenance": 1, "missing_rules_provenance": 2},
            "blocked_rows": [
                {
                    "event_id": "ev-good",
                    "relation_group": "btc-up-down",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "event_id": "ev-generic",
                    "relation_group": "eth-up-down",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["generic_rules_provenance"],
                },
                {
                    "event_id": "ev-hostile",
                    "relation_group": "sol-up-down",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                },
            ],
        },
        polymarket_constraint_graph_source_rows={
            "source_row_count": 3,
            "source_materialization_counts": {"explicit_upstream_named_resolution_source": 1},
            "rows": [
                {
                    "event_id": "ev-good",
                    "relation_group": "btc-up-down",
                    "market_id": "m-good",
                    "outcome_id": "yes",
                    "resolution_source": "Chainlink BTC/USD oracle",
                    "rules_source_status": "missing_named_resolution_source",
                    "rules_text_available": True,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "event_id": "ev-generic",
                    "relation_group": "eth-up-down",
                    "market_id": "m-generic",
                    "outcome_id": "yes",
                    "rules_source": "official source",
                    "rules_source_status": "generic_resolution_source",
                    "rules_text_available": True,
                    "rules_text_excerpt": "Resolves according to the Chainlink ETH/USD feed.",
                },
                {
                    "event_id": "ev-hostile",
                    "relation_group": "sol-up-down",
                    "market_id": "m-hostile",
                    "outcome_id": "yes",
                    "rules_source": "",
                    "rules_source_status": "named_resolution_source",
                    "rules_text_available": True,
                    "rules_text_excerpt": "Official Binance API source named only in prose.",
                },
            ],
        },
    )

    assert package["schema_version"] == "constraint_graph_resolution_source_provenance_repair_package_v2"
    assert package["status"] == "partial_named_resolution_source_materialization_requires_falsification"
    assert package["required_next_action"] == "materialize_remaining_named_resolution_sources_or_falsify_unrepairable_constraint_graph_rows"
    assert package["materialized_named_source_group_count"] == 1
    assert package["falsification_required_group_count"] == 2
    assert package["materialized_source_row_count"] == 1
    assert package["falsified_source_row_count"] == 2
    assert package["materialization_status_counts"] == {
        "generic_resolution_source": 1,
        "missing_named_resolution_source": 1,
        "named_resolution_source": 1,
    }
    assert package["source_artifact_materialization_counts"] == {"explicit_upstream_named_resolution_source": 1}
    assert package["repair_status_counts"] == {
        "falsify_or_drop_generic_resolution_source_rows": 1,
        "falsify_or_drop_missing_named_resolution_source_rows": 1,
        "ready_for_constraint_graph_rebuild_after_named_resolution_source_materialization": 1,
    }
    rows = {row["event_id"]: row for row in package["repair_rows"]}
    assert rows["ev-good"]["repair_status"] == "ready_for_constraint_graph_rebuild_after_named_resolution_source_materialization"
    assert rows["ev-good"]["required_next_action"] == "rebuild_constraint_graph_with_materialized_named_resolution_sources"
    assert rows["ev-good"]["materialized_named_resolution_source_names"] == ["Chainlink BTC/USD oracle"]
    assert rows["ev-good"]["paper_execution_authorized"] is False
    assert rows["ev-good"]["live_execution_authorized"] is False
    assert rows["ev-generic"]["repair_status"] == "falsify_or_drop_generic_resolution_source_rows"
    assert rows["ev-generic"]["falsification_reasons"] == ["generic_resolution_source"]
    assert rows["ev-generic"]["rules_text_is_admissible_proof"] is False
    assert rows["ev-hostile"]["repair_status"] == "falsify_or_drop_missing_named_resolution_source_rows"
    assert rows["ev-hostile"]["falsification_reasons"] == ["missing_named_resolution_source"]
    assert rows["ev-hostile"]["materialized_named_resolution_source_names"] == []



def test_non_quarantined_residual_gap_repair_package_maps_gap_actions_fail_closed() -> None:
    module = _load_module()
    package = module._build_non_quarantined_recalibration_residual_gap_repair_package(
        non_quarantined_family_offline_recalibration_experiment_results_package={
            "schema_version": "non_quarantined_family_offline_recalibration_experiment_results_package_v1",
            "status": "blocked_offline_recalibration_residual_gaps",
            "candidate_shortfall_after_experiments": 5,
            "rows": [
                {
                    "family": "spread_dislocation_mean_reversion",
                    "segment": "spread_dislocation_mean_reversion@1",
                    "residual_gaps": {
                        "brier_improvement_gap": 0.000123,
                        "log_loss_improvement_gap": 0.005612,
                    },
                    "same_venue_reprobe_candidate_count": 5,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
                {
                    "family": "liquidity_vacuum_dislocation",
                    "segment": "liquidity_vacuum_dislocation@2",
                    "residual_gaps": {
                        "log_loss_improvement_gap": 0.000235,
                        "net_pnl_delta_gap_bps": 0.253743,
                    },
                    "same_venue_reprobe_candidate_count": 0,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                },
            ],
        }
    )

    assert package["schema_version"] == "non_quarantined_recalibration_residual_gap_repair_package_v1"
    assert package["status"] == "blocked_pending_non_quarantined_residual_gap_repair"
    assert package["required_next_action"] == "run_non_quarantined_residual_gap_repair_experiments_offline"
    assert package["repair_candidate_count"] == 2
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall_after_repair_package"] == 5
    assert package["gap_repair_counts"] == {
        "brier_probability_baseline_repair": 1,
        "log_loss_probability_tail_repair": 2,
        "after_cost_net_pnl_repair": 1,
    }
    assert package["preferred_family_order"] == [
        "spread_dislocation_mean_reversion",
        "liquidity_vacuum_dislocation",
    ]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False

    spread, liquidity = package["rows"]
    assert spread["family"] == "spread_dislocation_mean_reversion"
    assert spread["primary_residual_gap"] == "log_loss_improvement_gap"
    assert spread["required_residual_gap_repairs"] == [
        "brier_probability_baseline_repair",
        "log_loss_probability_tail_repair",
    ]
    assert spread["row_repair_action"] == "repair_probability_residual_gaps_offline"
    assert spread["paper_execution_authorized"] is False
    assert spread["live_execution_authorized"] is False
    assert spread["runtime_policy_eligible"] is False

    assert liquidity["required_residual_gap_repairs"] == [
        "log_loss_probability_tail_repair",
        "after_cost_net_pnl_repair",
    ]
    assert liquidity["row_repair_action"] == "repair_probability_and_after_cost_residual_gaps_offline"
    assert liquidity["paper_execution_authorized"] is False
    assert liquidity["live_execution_authorized"] is False
    assert liquidity["runtime_policy_eligible"] is False


def test_money_extraction_plan_routes_residual_gap_repair_package_over_raw_results() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        non_quarantined_family_offline_recalibration_experiment_results_package={
            "status": "blocked_offline_recalibration_residual_gaps",
            "required_next_action": "repair_non_quarantined_recalibration_residual_gaps_offline",
        },
        non_quarantined_recalibration_residual_gap_repair_package={
            "status": "blocked_pending_non_quarantined_residual_gap_repair",
            "required_next_action": "run_non_quarantined_residual_gap_repair_experiments_offline",
            "repair_candidate_count": 2,
            "gap_repair_counts": {"log_loss_probability_tail_repair": 2},
            "preferred_family_order": ["spread_dislocation_mean_reversion"],
        },
        broad_same_venue_reprobe={"candidate_count": 2, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "run_non_quarantined_residual_gap_repair_experiments_offline"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "run_non_quarantined_residual_gap_repair_experiments_offline"
    assert paper_track["evidence"]["non_quarantined_residual_gap_repair_status"] == "blocked_pending_non_quarantined_residual_gap_repair"
    assert paper_track["evidence"]["non_quarantined_residual_gap_repair_candidate_count"] == 2
    assert paper_track["evidence"]["non_quarantined_residual_gap_repair_counts"] == {
        "log_loss_probability_tail_repair": 2
    }
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_money_extraction_plan_does_not_route_empty_residual_repair_package_over_strict_gate_verification() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        non_quarantined_family_offline_recalibration_experiment_results_package={
            "status": "blocked_pending_strict_gate_verification_after_offline_recalibration",
            "required_next_action": "verify_non_quarantined_recalibration_against_strict_fv_after_cost_gates",
            "experiment_attempted_count": 1,
            "experiment_passed_count": 1,
            "residual_gap_counts": {},
        },
        non_quarantined_recalibration_residual_gap_repair_package={
            "status": "blocked_no_non_quarantined_residual_gap_repairs",
            "required_next_action": "discover_new_non_quarantined_candidate_families_offline",
            "repair_candidate_count": 0,
            "gap_repair_counts": {},
        },
        broad_same_venue_reprobe={"candidate_count": 1, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "verify_non_quarantined_recalibration_against_strict_fv_after_cost_gates"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "verify_non_quarantined_recalibration_against_strict_fv_after_cost_gates"
    assert paper_track["evidence"]["non_quarantined_residual_gap_repair_status"] == "blocked_no_non_quarantined_residual_gap_repairs"
    assert paper_track["evidence"]["non_quarantined_residual_gap_repair_candidate_count"] == 0
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_non_quarantined_residual_gap_repair_proof_disproof_fails_closed_without_strict_candidate_evidence() -> None:
    module = _load_module()
    package = module._build_non_quarantined_residual_gap_repair_proof_disproof_package(
        non_quarantined_recalibration_residual_gap_repair_package={
            "schema_version": "non_quarantined_recalibration_residual_gap_repair_package_v1",
            "candidate_shortfall_after_repair_package": 5,
            "rows": [
                {
                    "family": "spread_dislocation_mean_reversion",
                    "segment": "spread_dislocation_mean_reversion@1",
                    "required_residual_gap_repairs": ["log_loss_probability_tail_repair"],
                    "candidate_pool_addition_rows": [
                        {
                            "candidate_key": "spread-1",
                            "strict_fv_revalidated": True,
                            "after_cost_edge_revalidated": False,
                            "positive_after_cost_edge": True,
                            "executable_payload_ready": True,
                            "quote_freshness_ready": True,
                            "fee_provenance_ready": True,
                            "capacity_ready": True,
                            "paper_execution_authorized": True,
                            "live_execution_authorized": True,
                            "runtime_policy_eligible": True,
                        }
                    ],
                },
                {
                    "family": "liquidity_vacuum_dislocation",
                    "segment": "liquidity_vacuum_dislocation@2",
                    "required_residual_gap_repairs": ["after_cost_net_pnl_repair"],
                    "candidate_pool_addition_rows": [
                        {
                            "candidate_key": "liq-1",
                            "strict_fv_revalidated": False,
                            "after_cost_edge_revalidated": True,
                            "positive_after_cost_edge": True,
                            "executable_payload_ready": True,
                            "quote_freshness_ready": True,
                            "fee_provenance_ready": True,
                            "capacity_ready": True,
                        }
                    ],
                },
            ],
        }
    )

    assert package["schema_version"] == "non_quarantined_residual_gap_repair_proof_disproof_package_v1"
    assert package["experiment_status"] == "failed_proof_disproof_candidate_pool_shortfall"
    assert package["required_next_action"] == "kill_current_direction_or_run_alternate_family_discovery"
    assert package["repair_lane_count"] == 2
    assert package["candidate_addition_evaluated_count"] == 2
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall_after_proof_disproof"] == 5
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False

    spread_row = package["rows"][0]
    assert spread_row["candidate_pool_additions_ready_count"] == 0
    assert spread_row["candidate_addition_rows"][0]["candidate_pool_addition_ready"] is False
    assert spread_row["candidate_addition_rows"][0]["paper_execution_authorized"] is False
    assert spread_row["candidate_addition_rows"][0]["live_execution_authorized"] is False
    assert spread_row["candidate_addition_rows"][0]["runtime_policy_eligible"] is False
    assert "after_cost_edge_revalidated_missing" in spread_row["candidate_addition_rows"][0]["blockers"]


def test_non_quarantined_residual_gap_repair_proof_disproof_passes_only_after_five_strict_ready_additions() -> None:
    module = _load_module()
    ready_rows = [
        {
            "candidate_key": f"spread-{idx}",
            "market_id": f"market-{idx}",
            "token_id": f"token-{idx}",
            "side": "YES",
            "limit_price": 0.42,
            "notional_usd": 5,
            "strict_fv_revalidated": True,
            "after_cost_edge_revalidated": True,
            "positive_after_cost_edge": True,
            "executable_payload_ready": True,
            "quote_freshness_ready": True,
            "fee_provenance_ready": True,
            "capacity_ready": True,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        }
        for idx in range(5)
    ]

    package = module._build_non_quarantined_residual_gap_repair_proof_disproof_package(
        non_quarantined_recalibration_residual_gap_repair_package={
            "schema_version": "non_quarantined_recalibration_residual_gap_repair_package_v1",
            "candidate_shortfall_after_repair_package": 5,
            "rows": [
                {
                    "family": "spread_dislocation_mean_reversion",
                    "segment": "spread_dislocation_mean_reversion@1",
                    "candidate_pool_addition_rows": ready_rows,
                }
            ],
        }
    )

    assert package["experiment_status"] == "passed_pending_paper_only_review_boundary"
    assert package["required_next_action"] == "route_repaired_non_quarantined_candidates_to_paper_only_review"
    assert package["paper_candidate_pool_additions_ready_count"] == 5
    assert package["candidate_shortfall_after_proof_disproof"] == 0
    assert package["rows"][0]["candidate_pool_additions_ready_count"] == 5
    assert all(row["candidate_pool_addition_ready"] is True for row in package["rows"][0]["candidate_addition_rows"])
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["ready_for_live_submit"] is False
    assert package["ready_to_load_funds"] is False


def test_money_extraction_plan_routes_residual_gap_proof_disproof_over_repair_queue() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        non_quarantined_recalibration_residual_gap_repair_package={
            "status": "blocked_pending_non_quarantined_residual_gap_repair",
            "required_next_action": "run_non_quarantined_residual_gap_repair_experiments_offline",
            "repair_candidate_count": 2,
        },
        non_quarantined_residual_gap_repair_proof_disproof_package={
            "experiment_status": "failed_proof_disproof_candidate_pool_shortfall",
            "required_next_action": "kill_current_direction_or_run_alternate_family_discovery",
            "repair_lane_count": 2,
            "paper_candidate_pool_additions_ready_count": 0,
            "candidate_shortfall_after_proof_disproof": 5,
        },
        broad_same_venue_reprobe={"candidate_count": 2, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "kill_current_direction_or_run_alternate_family_discovery"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "kill_current_direction_or_run_alternate_family_discovery"
    assert paper_track["evidence"]["non_quarantined_residual_gap_proof_disproof_status"] == "failed_proof_disproof_candidate_pool_shortfall"
    assert paper_track["evidence"]["non_quarantined_residual_gap_proof_disproof_ready_count"] == 0
    assert paper_track["evidence"]["non_quarantined_residual_gap_proof_disproof_shortfall"] == 5
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_residual_gap_proof_disproof_rejects_hostile_shortfall_floor_and_invalid_side() -> None:
    module = _load_module()
    package = module._build_non_quarantined_residual_gap_repair_proof_disproof_package(
        non_quarantined_recalibration_residual_gap_repair_package={
            "schema_version": "non_quarantined_recalibration_residual_gap_repair_package_v1",
            "candidate_shortfall_after_repair_package": 1,
            "rows": [
                {
                    "family": "spread_dislocation_mean_reversion",
                    "segment": "spread_dislocation_mean_reversion@1",
                    "candidate_pool_addition_rows": [
                        {
                            "candidate_key": "hostile-shortfall-1",
                            "token_id": "token-1",
                            "side": "NOT_A_SIDE",
                            "limit_price": 0.42,
                            "notional_usd": 5,
                            "strict_fv_revalidated": True,
                            "after_cost_edge_revalidated": True,
                            "positive_after_cost_edge": True,
                            "executable_payload_ready": True,
                            "quote_freshness_ready": True,
                            "fee_provenance_ready": True,
                            "capacity_ready": True,
                        }
                    ],
                }
            ],
        }
    )

    assert package["experiment_status"] == "failed_proof_disproof_candidate_pool_shortfall"
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall_before_proof_disproof"] == 5
    assert package["candidate_shortfall_after_proof_disproof"] == 5
    addition = package["rows"][0]["candidate_addition_rows"][0]
    assert addition["candidate_pool_addition_ready"] is False
    assert "side_invalid" in addition["blockers"]


def test_money_extraction_plan_does_not_reopen_exhausted_constraint_graph_provenance_lane() -> None:
    module = _load_module()

    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"blocker_count": 1},
        paper_pnl_lcb_review_package={
            "pnl_lcb_passed": False,
            "blockers": ["paper_pnl_lcb_negative"],
            "paper_pnl_sample_count": 10,
        },
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "required_next_action": "repair_candidate_quality",
            "blockers": ["negative_candidate_segments_detected"],
        },
        post_quarantine_candidate_pool_repair_package={
            "quarantine_created_pool_shortfall": True,
            "required_next_action": "repair_post_quarantine_pool",
        },
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "required_next_action": "run_bounded_alternate_family_discovery_experiment",
        },
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_constraint_graph_provenance_exhausted_current_lane_falsified",
            "required_next_action": "expand_or_falsify_next_prediction_market_alpha_family_offline",
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
        },
        broad_same_venue_reprobe={"candidate_count": 10},
        cross_venue_outcome_arbitrage={},
        cross_venue_ev={},
        tiny_live_prep_manifest_package={},
        capital_prefunding_readiness_package={},
    )

    assert plan["required_next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert plan["tracks"][0]["next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert plan["tracks"][0]["evidence"]["constraint_graph_resolution_source_repair_status"] == "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False



def test_money_extraction_plan_routes_to_cross_venue_triage_refinement_when_alpha_family_selected() -> None:
    module = _load_module()

    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"blocker_count": 1},
        paper_pnl_lcb_review_package={"pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_current_candidate_lanes_falsified",
            "required_next_action": "expand_or_falsify_next_prediction_market_alpha_family_offline",
        },
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families",
            "required_next_action": "kill_same_venue_strict_fv_unlinked_family_or_expand_next_alpha_family_offline",
        },
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
        },
        cross_venue_alpha_family_repair_package={
            "status": "blocked_cross_venue_mixed_identity_triage_before_identity_repair",
            "required_next_action": "drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair",
            "primary_blocker": "mixed_polymarket_context_triage_before_contract_identity_repair",
            "contract_identity_triage_counts": {"non_crypto_polymarket_context": 28, "unknown_context": 32},
            "identity_triage_repair_actions": [
                "drop_or_narrow_non_crypto_polymarket_pairs",
                "classify_unknown_polymarket_context_before_identity_repair",
            ],
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        },
        broad_same_venue_reprobe={"candidate_count": 10},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={},
        capital_prefunding_readiness_package={},
    )

    assert plan["required_next_action"] == "drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair"
    assert paper_track["evidence"]["cross_venue_alpha_repair_status"] == "blocked_cross_venue_mixed_identity_triage_before_identity_repair"
    cross_track = plan["tracks"][2]
    assert cross_track["next_action"] == "drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair"
    assert cross_track["evidence"]["contract_identity_triage_counts"] == {
        "non_crypto_polymarket_context": 28,
        "unknown_context": 32,
    }
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_eligible"] is False



def test_kill_or_alternate_family_decision_blocks_more_residual_repair_after_failed_proof_disproof() -> None:
    module = _load_module()
    package = module._build_kill_or_alternate_family_discovery_decision_package(
        non_quarantined_residual_gap_repair_proof_disproof_package={
            "experiment_status": "failed_proof_disproof_candidate_pool_shortfall",
            "paper_candidate_pool_additions_ready_count": 0,
            "candidate_shortfall_after_proof_disproof": 5,
            "repair_lane_count": 2,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        },
        paper_candidate_quality_repair_plan={
            "negative_family_quarantine_keys": ["orderbook_imbalance_reversion"],
            "negative_segment_quarantine_keys": ["semantic_resolution_risk_monitor@1"],
        },
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
        },
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"positive_after_cost_count": 0},
    )

    assert package["schema_version"] == "kill_or_alternate_family_discovery_decision_package_v1"
    assert package["decision"] == "run_bounded_alternate_family_discovery_experiment"
    assert package["required_next_action"] == "run_bounded_alternate_family_discovery_experiment"
    assert package["residual_repair_continuation_allowed"] is False
    assert package["current_direction_kill_recommended"] is True
    assert package["minimum_new_family_candidate_count"] == 5
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall"] == 5
    assert package["blocked_reuse_family_keys"] == ["orderbook_imbalance_reversion"]
    assert package["blocked_reuse_segment_keys"] == ["semantic_resolution_risk_monitor@1"]
    assert "residual_gap_proof_disproof_failed_candidate_pool_shortfall" in package["kill_criteria_triggered"]
    assert "strict_fv_revalidation" in package["alternate_family_success_requirements"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["ready_to_load_funds"] is False


def test_alternate_family_discovery_package_blocks_without_new_alpha_map_artifact() -> None:
    module = _load_module()
    package = module._build_bounded_alternate_family_discovery_experiment_package(
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "blocked_reuse_family_keys": ["semantic_title_rules_divergence_monitor"],
            "blocked_reuse_segment_keys": ["semantic_title_rules_divergence_monitor@1"],
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        broad_same_venue_reprobe={"candidate_count": 10, "rows": []},
    )

    assert package["schema_version"] == "bounded_alternate_family_discovery_experiment_package_v1"
    assert package["status"] == "blocked_no_alternate_family_artifact"
    assert package["required_next_action"] == "generate_bounded_prediction_market_alpha_map_candidate_families_offline"
    assert package["alternate_family_candidate_count"] == 0
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall_after_alternate_discovery"] == 5
    assert "alternate_family_artifact_missing" in package["blockers"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["ready_to_load_funds"] is False


def test_alternate_family_discovery_requires_new_non_quarantined_strict_rows() -> None:
    module = _load_module()
    rows = [
        {
            "candidate_key": f"alt-{idx}",
            "family": "constraint_graph_timestamp_parity",
            "segment": f"constraint_graph_timestamp_parity@{idx}",
            "market_id": f"market-{idx}",
            "token_id": f"token-{idx}",
            "side": "YES",
            "limit_price": 0.41,
            "notional_usd": 5,
            "strict_fv_revalidated": True,
            "after_cost_edge_revalidated": True,
            "positive_after_cost_edge": True,
            "executable_payload_ready": True,
            "quote_freshness_ready": True,
            "fee_provenance_ready": True,
            "capacity_ready": True,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        }
        for idx in range(5)
    ]
    package = module._build_bounded_alternate_family_discovery_experiment_package(
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "blocked_reuse_family_keys": ["semantic_title_rules_divergence_monitor"],
            "blocked_reuse_segment_keys": ["semantic_title_rules_divergence_monitor@1"],
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": True, "candidate_rows": rows},
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["status"] == "passed_pending_paper_only_review_boundary"
    assert package["required_next_action"] == "route_alternate_family_candidates_to_paper_only_review_boundary"
    assert package["alternate_family_candidate_count"] == 5
    assert package["paper_candidate_pool_additions_ready_count"] == 5
    assert package["candidate_shortfall_after_alternate_discovery"] == 0
    assert package["rows"][0]["candidate_pool_addition_ready"] is True
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][0]["live_execution_authorized"] is False
    assert package["rows"][0]["runtime_policy_eligible"] is False

    blocked = module._build_bounded_alternate_family_discovery_experiment_package(
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "blocked_reuse_family_keys": ["semantic_title_rules_divergence_monitor"],
            "blocked_reuse_segment_keys": ["constraint_graph_timestamp_parity@0"],
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": True, "candidate_rows": rows[:1]},
        broad_same_venue_reprobe={"candidate_count": 10},
    )
    assert blocked["status"] == "blocked_alternate_family_candidate_pool_shortfall"
    assert blocked["paper_candidate_pool_additions_ready_count"] == 0
    assert "blocked_reuse_segment" in blocked["rows"][0]["blockers"]

    no_artifact_with_rows = module._build_bounded_alternate_family_discovery_experiment_package(
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_rows": rows},
        broad_same_venue_reprobe={"candidate_count": 10},
    )
    assert no_artifact_with_rows["status"] == "blocked_no_alternate_family_artifact"
    assert no_artifact_with_rows["alternate_family_candidate_count"] == 0
    assert no_artifact_with_rows["paper_candidate_pool_additions_ready_count"] == 0
    assert no_artifact_with_rows["candidate_shortfall_after_alternate_discovery"] == 5

    not_selected = module._build_bounded_alternate_family_discovery_experiment_package(
        kill_or_alternate_family_discovery_decision_package={
            "decision": "defer_to_paper_only_review_boundary",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": True, "candidate_rows": rows},
        broad_same_venue_reprobe={"candidate_count": 10},
    )
    assert not_selected["status"] == "blocked_alternate_family_discovery_not_selected"
    assert not_selected["paper_candidate_pool_additions_ready_count"] == 0
    assert "alternate_family_discovery_not_selected" in not_selected["blockers"]

    missing_context = module._build_bounded_alternate_family_discovery_experiment_package(
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": True, "candidate_rows": rows},
        broad_same_venue_reprobe={"candidate_count": 0},
    )
    assert missing_context["status"] == "blocked_same_venue_reprobe_candidate_context_missing"
    assert missing_context["paper_candidate_pool_additions_ready_count"] == 0
    assert "same_venue_reprobe_candidate_context_missing" in missing_context["blockers"]


def test_alpha_map_generation_package_routes_missing_artifact_to_constraint_graph_source_rows() -> None:
    module = _load_module()
    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={
            "schema": "cross_venue_ev_v1",
            "rows": [
                {"equivalence_class": "SOURCE_MISMATCH", "arbitrage_type": "blocked", "buy_price": None, "sell_price": None},
                {"equivalence_class": "SOURCE_MISMATCH", "arbitrage_type": "blocked", "buy_price": None, "sell_price": None},
            ],
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["schema_version"] == "bounded_prediction_market_alpha_map_generation_package_v1"
    assert package["status"] == "blocked_no_usable_alpha_source_rows"
    assert package["required_next_action"] == "materialize_constraint_graph_source_rows_from_polymarket_events_offline"
    assert package["source_artifact_count"] == 1
    assert package["source_row_count"] == 2
    assert package["usable_source_candidate_row_count"] == 0
    assert package["candidate_shortfall_after_generation"] == 5
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    missing_source = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        broad_same_venue_reprobe={"candidate_count": 10},
    )
    assert missing_source["status"] == "blocked_no_alpha_source_artifacts"
    assert missing_source["source_artifact_count"] == 0
    assert missing_source["source_row_count"] == 0
    assert "alpha_source_artifacts_missing" in missing_source["blockers"]
    malformed_prices = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={
            "schema": "cross_venue_ev_v1",
            "rows": [
                {"equivalence_class": "EXACT", "arbitrage_type": "buy_sell", "buy_price": "abc", "sell_price": 0.5},
                {"equivalence_class": "EXACT", "arbitrage_type": "buy_sell", "buy_price": -0.1, "sell_price": 0.5},
                {"equivalence_class": "EXACT", "arbitrage_type": "buy_sell", "buy_price": 0.4, "sell_price": 1.2},
            ],
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )
    assert malformed_prices["status"] == "blocked_no_usable_alpha_source_rows"
    assert malformed_prices["usable_source_candidate_row_count"] == 0
    assert "no_usable_alpha_source_rows" in malformed_prices["blockers"]
    empty_present_source = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={"schema": "cross_venue_ev_v1", "rows": []},
        broad_same_venue_reprobe={"candidate_count": 10},
    )
    assert empty_present_source["status"] == "blocked_no_usable_alpha_source_rows"
    assert empty_present_source["required_next_action"] == "materialize_constraint_graph_source_rows_from_polymarket_events_offline"
    assert empty_present_source["source_artifact_count"] == 1
    assert empty_present_source["source_row_count"] == 0


def test_prediction_market_alpha_family_expansion_package_routes_cross_venue_identity_repair_fail_closed() -> None:
    module = _load_module()

    package = module._build_prediction_market_alpha_family_expansion_package(
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_current_candidate_lanes_falsified",
            "required_next_action": "expand_or_falsify_next_prediction_market_alpha_family_offline",
            "next_candidate_family_lane": "prediction_market_alpha_family_expansion",
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 3204,
            "exact_pair_count": 0,
            "non_exact_reason_counts": {"missing_underlying": 120, "side_polarity_mismatch": 60},
            "fee_provenance_blocked_count": 120,
            "fee_state_counts": {"fallback_fee": 120},
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        },
        cross_venue_ev={
            "source_pair_count": 120,
            "source_exact_pair_count": 0,
            "ev_available_count": 0,
            "positive_after_cost_count": 0,
            "coverage_reason_counts": {"missing_underlying": 120, "side_polarity_mismatch": 120},
            "fee_provenance_blocked_count": 120,
            "fee_state_counts": {"fallback_fee": 120},
        },
        hyperliquid_probability={
            "available_count": 0,
            "probability_provenance_ready_count": 0,
            "unavailable_reason_counts": {"invalid_spot_price": 2, "invalid_annualized_volatility": 2},
        },
    )

    assert package["schema_version"] == "prediction_market_alpha_family_expansion_package_v1"
    assert package["status"] == "blocked_pending_cross_venue_identity_repair_or_falsification"
    assert package["required_next_action"] == "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline"
    assert package["primary_lane_id"] == "cross_venue_locked_arbitrage_identity_repair"
    assert package["candidate_family_lane_count"] == 2
    assert package["candidate_family_ready_count"] == 0
    assert package["blockers"] == [
        "cross_venue_exact_pairs_missing",
        "cross_venue_ev_unavailable",
        "cross_venue_positive_after_cost_missing",
        "cross_venue_fee_provenance_missing",
        "hyperliquid_probability_unavailable",
    ]
    primary = package["candidate_family_lanes"][0]
    assert primary["lane_id"] == "cross_venue_locked_arbitrage_identity_repair"
    assert primary["candidate_pair_count"] == 3204
    assert primary["exact_pair_count"] == 0
    assert primary["non_exact_reason_counts"] == {"missing_underlying": 120, "side_polarity_mismatch": 60}
    assert primary["ev_available_count"] == 0
    assert primary["fee_provenance_blocked_count"] == 120
    assert primary["paper_execution_authorized"] is False
    assert primary["live_execution_authorized"] is False
    assert primary["runtime_policy_eligible"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["ready_for_live_submit"] is False
    assert package["ready_to_load_funds"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["trading_ready"] is False


def test_cross_venue_alpha_family_repair_package_classifies_full_frontier_fail_closed() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 2072,
            "exact_pair_count": 0,
            "prefilter_blocker_counts": {"prefilter_expiry_mismatch": 2064},
            "non_exact_reason_counts": {
                "missing_expiry": 8,
                "missing_settlement_source": 8,
                "missing_target_price": 8,
                "missing_underlying": 8,
                "side_polarity_mismatch": 4,
            },
            "fee_provenance_blocked_count": 8,
            "fee_state_counts": {"fallback_fee": 8},
            "rows": [
                {
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": ["missing_underlying", "missing_expiry"],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-1",
                        "venue_token_id": "tok-1",
                        "underlying": None,
                        "expiry_ts_utc": None,
                        "target_price": None,
                        "settlement_source": None,
                        "side": "yes",
                        "question": "Will Bitcoin be above $76,885 on May 19?",
                    },
                    "right": {
                        "venue": "hyperliquid",
                        "venue_market_id": "hl-1",
                        "venue_token_id": "+600",
                        "underlying": "BTC",
                        "expiry_ts_utc": 1779170400,
                        "target_price": 76885.0,
                        "settlement_source": "hyperliquid_outcome_meta",
                        "side": "above",
                    },
                },
                {
                    "blocked_reason": "side_polarity_mismatch",
                    "equivalence_reasons": ["side_polarity_mismatch"],
                    "left": {"venue_market_id": "pm-2", "venue_token_id": "tok-2", "side": "no"},
                    "right": {"venue_market_id": "hl-2", "venue_token_id": "+700", "side": "above"},
                },
            ],
        },
        cross_venue_ev={
            "source_pair_count": 8,
            "source_exact_pair_count": 0,
            "ev_available_count": 0,
            "positive_after_cost_count": 0,
            "coverage_reason_counts": {"missing_underlying": 8, "side_polarity_mismatch": 8},
            "fee_provenance_blocked_count": 8,
            "fee_state_counts": {"fallback_fee": 8},
        },
        hyperliquid_probability={
            "available_count": 0,
            "probability_provenance_ready_count": 0,
            "unavailable_reason_counts": {"invalid_spot_price": 2, "invalid_annualized_volatility": 2},
            "runtime_policy_probability_bridge_enabled": True,
        },
    )

    assert package["schema_version"] == "cross_venue_alpha_family_repair_package_v1"
    assert package["status"] == "blocked_contract_identity_repair_before_fee_ev_revalidation"
    assert package["required_next_action"] == "repair_or_falsify_polymarket_contract_identity_terms_before_cross_venue_fee_ev_revalidation"
    assert package["source_pair_count"] == 8
    assert package["candidate_pair_count"] == 2072
    assert package["primary_blocker"] == "missing_contract_identity_terms"
    assert package["contract_identity_blocker_count"] == 32
    assert package["side_polarity_blocker_count"] == 12
    assert package["fee_provenance_blocked_count"] == 8
    assert package["hyperliquid_probability_blocked_count"] == 2
    assert package["sample_limited_counts"] is False
    assert package["frontier_rows"][0]["left_market_id"] == "pm-1"
    assert package["frontier_rows"][0]["paper_execution_authorized"] is False
    assert package["frontier_rows"][0]["live_execution_authorized"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["ready_for_live_submit"] is False
    assert package["ready_to_load_funds"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["trading_ready"] is False



def test_cross_venue_alpha_family_repair_package_routes_non_crypto_polymarket_pairs_to_discovery_narrowing() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 1,
            "exact_pair_count": 0,
            "non_exact_reason_counts": {
                "missing_expiry": 1,
                "missing_settlement_source": 1,
                "missing_target_price": 1,
                "missing_underlying": 1,
            },
            "rows": [
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": [
                        "missing_underlying",
                        "missing_expiry",
                        "missing_target_price",
                        "missing_settlement_source",
                    ],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-election",
                        "venue_token_id": "tok-election",
                        "rules_text": (
                            "This market resolves according to the candidate who wins a UK parliamentary "
                            "by-election. The resolution source is Wigan Council. Any disputed official "
                            "filing price will be reported in USD."
                        ),
                        "side": "yes",
                        "paper_execution_authorized": True,
                        "runtime_policy_eligible": True,
                    },
                    "right": {
                        "venue": "hyperliquid",
                        "venue_market_id": "hl-btc",
                        "venue_token_id": "+600",
                        "underlying": "BTC",
                        "expiry_ts_utc": 1779170400,
                        "target_price": 76885.0,
                        "settlement_source": "hyperliquid_outcome_meta",
                        "side": "above",
                    },
                }
            ],
        },
        cross_venue_ev={"source_pair_count": 1, "ev_available_count": 0, "positive_after_cost_count": 0},
        hyperliquid_probability={"available_count": 0, "unavailable_reason_counts": {}},
    )

    assert package["status"] == "blocked_cross_venue_discovery_narrowing_before_identity_repair"
    assert package["primary_blocker"] == "non_crypto_polymarket_context_in_cross_venue_frontier"
    assert package["required_next_action"] == "narrow_cross_venue_discovery_to_crypto_price_binary_rows_or_expand_next_alpha_family_offline"
    assert package["contract_identity_triage_counts"] == {"non_crypto_polymarket_context": 1}
    assert package["frontier_rows"][0]["left_context_classification"] == "non_crypto_polymarket_context"
    assert package["frontier_rows"][0]["required_next_action"] == "drop_non_crypto_polymarket_pair_or_narrow_cross_venue_discovery"
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["frontier_rows"][0]["paper_execution_authorized"] is False
    assert package["frontier_rows"][0]["runtime_policy_eligible"] is False



def test_cross_venue_alpha_family_repair_package_blocks_identity_repair_when_source_context_missing() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 1,
            "exact_pair_count": 0,
            "non_exact_reason_counts": {
                "missing_expiry": 1,
                "missing_settlement_source": 1,
                "missing_target_price": 1,
                "missing_underlying": 1,
            },
            "rows": [
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": ["missing_underlying", "missing_expiry"],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-without-context",
                        "venue_token_id": "tok-without-context",
                        "side": "yes",
                    },
                    "right": {
                        "venue": "hyperliquid",
                        "venue_market_id": "hl-btc",
                        "venue_token_id": "+600",
                        "underlying": "BTC",
                        "expiry_ts_utc": 1779170400,
                        "target_price": 76885.0,
                        "settlement_source": "hyperliquid_outcome_meta",
                    },
                }
            ],
        },
        cross_venue_ev={"source_pair_count": 1},
        hyperliquid_probability={"available_count": 0},
    )

    assert package["status"] == "blocked_cross_venue_identity_triage_context_missing"
    assert package["primary_blocker"] == "polymarket_source_context_missing_for_identity_triage"
    assert package["required_next_action"] == "materialize_polymarket_question_title_slug_context_for_cross_venue_identity_triage"
    assert package["contract_identity_triage_counts"] == {"source_context_missing": 1}
    assert package["frontier_rows"][0]["left_context_classification"] == "source_context_missing"
    assert package["frontier_rows"][0]["required_next_action"] == "materialize_source_context_before_contract_identity_repair"
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_cross_venue_alpha_family_repair_package_routes_mixed_context_triage_before_identity_repair() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 2,
            "exact_pair_count": 0,
            "non_exact_reason_counts": {
                "missing_expiry": 2,
                "missing_settlement_source": 2,
                "missing_target_price": 2,
                "missing_underlying": 2,
            },
            "rows": [
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": ["missing_underlying", "missing_expiry"],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-no-context",
                        "venue_token_id": "tok-no-context",
                    },
                    "right": {"venue": "hyperliquid", "underlying": "BTC"},
                },
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": ["missing_underlying", "missing_target_price"],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-football",
                        "venue_token_id": "tok-football",
                        "question": "Will this candidate win the Premier League?",
                        "paper_execution_authorized": True,
                        "runtime_policy_eligible": True,
                    },
                    "right": {"venue": "hyperliquid", "underlying": "BTC"},
                },
            ],
        },
        cross_venue_ev={"source_pair_count": 2},
        hyperliquid_probability={"available_count": 0},
    )

    assert package["status"] == "blocked_cross_venue_mixed_identity_triage_before_identity_repair"
    assert package["primary_blocker"] == "mixed_polymarket_context_triage_before_contract_identity_repair"
    assert package["required_next_action"] == "drop_non_crypto_pairs_and_materialize_missing_context_before_cross_venue_identity_repair"
    assert package["contract_identity_triage_counts"] == {
        "source_context_missing": 1,
        "non_crypto_polymarket_context": 1,
    }
    assert package["identity_triage_repair_actions"] == [
        "drop_or_narrow_non_crypto_polymarket_pairs",
        "materialize_missing_polymarket_source_context",
    ]
    assert package["frontier_rows"][0]["required_next_action"] == "materialize_source_context_before_contract_identity_repair"
    assert package["frontier_rows"][1]["required_next_action"] == "drop_non_crypto_polymarket_pair_or_narrow_cross_venue_discovery"
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["frontier_rows"][1]["paper_execution_authorized"] is False
    assert package["frontier_rows"][1]["runtime_policy_eligible"] is False



def test_cross_venue_alpha_family_repair_package_classifies_observed_spacex_and_fifa_rows_as_non_crypto() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 2,
            "exact_pair_count": 0,
            "non_exact_reason_counts": {
                "missing_expiry": 2,
                "missing_settlement_source": 2,
                "missing_target_price": 2,
                "missing_underlying": 2,
            },
            "rows": [
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": [
                        "missing_underlying",
                        "missing_expiry",
                        "missing_target_price",
                        "missing_settlement_source",
                    ],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-spacex",
                        "venue_token_id": "tok-spacex",
                        "question": (
                            "Will SpaceX's market cap be between $1.0T and $1.5T "
                            "at market close on IPO day?"
                        ),
                        "slug": (
                            "will-spacexs-market-cap-be-between-1pt0t-and-1pt5t-at-market-close-"
                            "on-ipo-day"
                        ),
                        "side": "yes",
                        "paper_execution_authorized": True,
                        "runtime_policy_eligible": True,
                    },
                    "right": {"venue": "hyperliquid", "underlying": "BTC", "venue_market_id": "hl-btc"},
                },
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": [
                        "missing_underlying",
                        "missing_expiry",
                        "missing_target_price",
                        "missing_settlement_source",
                    ],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-fifa",
                        "venue_token_id": "tok-fifa",
                        "question": "Will Africa win the 2026 FIFA World Cup?",
                        "slug": "will-africa-win-the-2026-fifa-world-cup",
                        "side": "no",
                        "live_execution_authorized": True,
                    },
                    "right": {"venue": "hyperliquid", "underlying": "BTC", "venue_market_id": "hl-btc"},
                },
            ],
        },
        cross_venue_ev={"source_pair_count": 2},
        hyperliquid_probability={"available_count": 0},
    )

    assert package["status"] == "blocked_cross_venue_discovery_narrowing_before_identity_repair"
    assert package["required_next_action"] == "narrow_cross_venue_discovery_to_crypto_price_binary_rows_or_expand_next_alpha_family_offline"
    assert package["contract_identity_triage_counts"] == {"non_crypto_polymarket_context": 2}
    assert [row["left_context_classification"] for row in package["frontier_rows"]] == [
        "non_crypto_polymarket_context",
        "non_crypto_polymarket_context",
    ]
    assert all(row["paper_execution_authorized"] is False for row in package["frontier_rows"])
    assert all(row["live_execution_authorized"] is False for row in package["frontier_rows"])
    assert all(row["runtime_policy_eligible"] is False for row in package["frontier_rows"])
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_cross_venue_alpha_family_repair_package_blocks_unknown_context_before_identity_repair() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={
            "status": "blocked_pending_cross_venue_identity_repair_or_falsification",
            "required_next_action": "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline",
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 1,
            "exact_pair_count": 0,
            "non_exact_reason_counts": {
                "missing_expiry": 1,
                "missing_settlement_source": 1,
                "missing_target_price": 1,
                "missing_underlying": 1,
            },
            "rows": [
                {
                    "blocked_reason": "missing_underlying",
                    "equivalence_reasons": [
                        "missing_underlying",
                        "missing_expiry",
                        "missing_target_price",
                        "missing_settlement_source",
                    ],
                    "left": {
                        "venue": "polymarket",
                        "venue_market_id": "pm-unknown",
                        "venue_token_id": "tok-unknown",
                        "question": "Will Acme announce a new product by Friday?",
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                        "runtime_policy_eligible": True,
                    },
                    "right": {
                        "venue": "hyperliquid",
                        "venue_market_id": "hl-btc",
                        "venue_token_id": "+600",
                        "underlying": "BTC",
                        "expiry_ts_utc": 1779170400,
                        "target_price": 76885.0,
                        "settlement_source": "hyperliquid_outcome_meta",
                    },
                }
            ],
        },
        cross_venue_ev={"source_pair_count": 1},
        hyperliquid_probability={"available_count": 0},
    )

    assert package["status"] == "blocked_cross_venue_unknown_identity_triage_before_identity_repair"
    assert package["primary_blocker"] == "unknown_polymarket_context_before_contract_identity_repair"
    assert package["required_next_action"] == "classify_unknown_polymarket_context_or_expand_next_alpha_family_offline"
    assert package["contract_identity_triage_counts"] == {"unknown_context": 1}
    assert package["identity_triage_repair_actions"] == ["classify_unknown_polymarket_context_before_identity_repair"]
    assert package["frontier_rows"][0]["left_context_classification"] == "unknown_context"
    assert package["frontier_rows"][0]["paper_execution_authorized"] is False
    assert package["frontier_rows"][0]["live_execution_authorized"] is False
    assert package["frontier_rows"][0]["runtime_policy_eligible"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_cross_venue_alpha_family_repair_package_not_selected_before_alpha_expansion() -> None:
    module = _load_module()

    package = module._build_cross_venue_alpha_family_repair_package(
        prediction_market_alpha_family_expansion_package={"status": "blocked_alpha_family_expansion_not_selected"},
        cross_venue_outcome_arbitrage={"candidate_pair_count": 1, "exact_pair_count": 1},
        cross_venue_ev={"ev_available_count": 1, "positive_after_cost_count": 1},
        hyperliquid_probability={"available_count": 1, "probability_provenance_ready_count": 1},
    )

    assert package["status"] == "blocked_cross_venue_repair_not_selected"
    assert package["frontier_rows"] == []
    assert package["paper_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False


def test_prediction_market_alpha_family_expansion_package_not_selected_before_current_lanes_are_falsified() -> None:
    module = _load_module()

    package = module._build_prediction_market_alpha_family_expansion_package(
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_pending_same_venue_repair",
            "required_next_action": "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline",
            "next_candidate_family_lane": "same_venue_reprobe_strict_fv_repair",
        },
        cross_venue_outcome_arbitrage={"candidate_pair_count": 10, "exact_pair_count": 1},
        cross_venue_ev={"ev_available_count": 1, "positive_after_cost_count": 1},
        hyperliquid_probability={"available_count": 1, "probability_provenance_ready_count": 1},
    )

    assert package["status"] == "blocked_alpha_family_expansion_not_selected"
    assert package["required_next_action"] == "finish_current_candidate_lane_before_alpha_family_expansion"
    assert package["candidate_family_ready_count"] == 0
    assert package["candidate_family_lanes"] == []
    assert "alpha_family_expansion_not_selected" in package["blockers"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_prediction_market_alpha_family_expansion_keeps_positive_after_cost_shortfall_on_cross_venue_frontier() -> None:
    module = _load_module()

    package = module._build_prediction_market_alpha_family_expansion_package(
        bounded_prediction_market_alpha_map_generation_package={
            "required_next_action": "expand_or_falsify_next_prediction_market_alpha_family_offline",
            "next_candidate_family_lane": "prediction_market_alpha_family_expansion",
        },
        cross_venue_outcome_arbitrage={"candidate_pair_count": 10, "exact_pair_count": 3},
        cross_venue_ev={"ev_available_count": 3, "positive_after_cost_count": 0, "fee_provenance_blocked_count": 0},
        hyperliquid_probability={"available_count": 2, "probability_provenance_ready_count": 2},
    )

    assert "cross_venue_positive_after_cost_missing" in package["blockers"]
    assert package["status"] == "blocked_pending_cross_venue_identity_repair_or_falsification"
    assert package["required_next_action"] == "repair_or_falsify_cross_venue_contract_identity_side_polarity_fee_provenance_offline"
    assert package["candidate_family_ready_count"] == 1
    assert package["paper_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False


def test_alpha_map_generation_package_routes_materialized_constraint_graph_candidates_to_alpha_map_build() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 9,
            "candidate_count": 2,
            "no_edge_count": 3,
            "blocked_count": 1,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["status"] == "blocked_alpha_map_artifact_not_materialized"
    assert package["required_next_action"] == "build_prediction_market_alpha_map_artifact_from_constraint_graph_candidates_offline"
    assert package["source_artifact_count"] == 1
    assert package["source_row_count"] == 9
    assert package["constraint_graph_candidate_count"] == 2
    assert package["constraint_graph_no_edge_count"] == 3
    assert package["usable_source_candidate_row_count"] == 2
    assert package["candidate_shortfall_after_generation"] == 5
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert "prediction_market_alpha_map_artifact_missing" in package["blockers"]


def test_alpha_map_generation_package_surfaces_blocked_constraint_graph_repair_frontier() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 102,
            "candidate_count": 0,
            "no_edge_count": 0,
            "blocked_count": 2,
            "blocker_counts": {"missing_rules_provenance": 2, "constraint_not_exact": 1},
            "blocked_rows": [
                {
                    "event_id": "event-a",
                    "relation_group": "btc-thresholds",
                    "constraint_type": "threshold_monotonicity_violation",
                    "blockers": ["missing_rules_provenance"],
                    "source_row_count": 2,
                    "rules_source_status_counts": {"missing_named_resolution_source": 2},
                    "rules_text_available_count": 2,
                    "public_source_provenance_values": ["polymarket_gamma_event"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "event_id": "event-b",
                    "relation_group": "basket-a",
                    "constraint_type": "multi_outcome_underround",
                    "blockers": ["constraint_not_exact", "missing_rules_provenance"],
                },
            ],
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["status"] == "blocked_constraint_graph_rows_need_repair"
    assert package["required_next_action"] == "repair_constraint_graph_source_row_metadata_or_expand_family_offline"
    assert package["constraint_graph_blocker_counts"] == {"missing_rules_provenance": 2, "constraint_not_exact": 1}
    assert package["constraint_graph_repair_frontier"] == [
        {
            "event_id": "event-a",
            "relation_group": "btc-thresholds",
            "constraint_type": "threshold_monotonicity_violation",
            "blockers": ["missing_rules_provenance"],
            "primary_blocker": "missing_rules_provenance",
            "source_row_count": 2,
            "rules_source_status_counts": {"missing_named_resolution_source": 2},
            "rules_text_available_count": 2,
            "public_source_provenance_values": ["polymarket_gamma_event"],
            "required_next_action": "repair_resolution_rules_source_provenance_for_constraint_graph",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        {
            "event_id": "event-b",
            "relation_group": "basket-a",
            "constraint_type": "multi_outcome_underround",
            "blockers": ["constraint_not_exact", "missing_rules_provenance"],
            "primary_blocker": "constraint_not_exact",
            "required_next_action": "repair_constraint_exactness_metadata_or_drop_family",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
    ]
    assert "constraint_graph_blocked_candidates" in package["blockers"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_alpha_map_generation_package_treats_exhausted_resolution_provenance_as_falsified_lane() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 30,
            "candidate_count": 0,
            "no_edge_count": 0,
            "blocked_count": 11,
            "blocker_counts": {"missing_rules_provenance": 11},
            "blocked_rows": [
                {
                    "event_id": "event-dead",
                    "relation_group": "dead-binary",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                }
            ],
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "repair_row_count": 11,
            "falsification_required_group_count": 11,
            "materialized_named_source_group_count": 0,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        },
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "fair_value_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 10},
            "fill_realism_blocker_counts": {"missing_requested_notional": 10, "wide_spread": 7},
            "rows": [
                {
                    "candidate_key": "spread-a",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m1",
                    "token_id": "t1",
                    "trade_side": "buy",
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "runtime_policy_eligible": True,
                }
            ],
        },
    )

    assert package["status"] == "blocked_constraint_graph_provenance_exhausted_current_lane_falsified"
    assert (
        package["required_next_action"]
        == "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline"
    )
    assert package["constraint_graph_exhausted_repair_status"] == "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
    assert package["constraint_graph_falsified_repair_row_count"] == 11
    assert package["next_candidate_family_lane"] == "same_venue_reprobe_strict_fv_repair"
    assert package["next_candidate_family_lanes"][:2] == [
        {
            "lane_id": "same_venue_reprobe_strict_fv_repair",
            "source_package": "broad_same_venue_reprobe",
            "status": "blocked_pending_strict_fv_notional_spread_repair",
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "required_next_action": "repair_reprobe_requested_notional_strict_fv_and_spread_before_after_cost_edge_review",
            "repair_bucket_counts": {
                "missing_requested_notional": 10,
                "missing_strict_fv_linkage": 10,
                "wide_spread": 7,
            },
            "sample_rows": [
                {
                    "candidate_key": "spread-a",
                    "family": "spread_dislocation_mean_reversion",
                    "market_id": "m1",
                    "token_id": "t1",
                    "trade_side": "buy",
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                    "runtime_policy_eligible": False,
                }
            ],
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
        {
            "lane_id": "polymarket_constraint_graph",
            "source_package": "constraint_graph_resolution_source_provenance_repair_package",
            "status": "falsified_or_exhausted",
            "candidate_count": 0,
            "falsified_repair_row_count": 11,
            "required_next_action": "do_not_reopen_without_new_external_named_resolution_source_artifact",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
    ]
    assert "constraint_graph_provenance_exhausted_current_lane_falsified" in package["blockers"]
    assert "constraint_graph_blocked_candidates" not in package["blockers"]
    assert package["constraint_graph_repair_frontier"][0]["paper_execution_authorized"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_existential_status_redirects_exhausted_constraint_graph_lane_to_next_alpha_family() -> None:
    module = _load_module()

    status = module._build_existential_monetization_status(
        money_extraction_blocker_plan={"required_next_action": "stale_plan_action"},
        effective_paper_pnl_lcb_review_package={
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 10,
            "lower_confidence_bound": -0.1,
            "mean_paper_pnl": -0.03,
            "median_paper_pnl": -0.02,
            "blockers": ["paper_pnl_lcb_negative"],
        },
        kill_or_alternate_family_discovery_decision_package={"current_direction_kill_recommended": True},
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_constraint_graph_provenance_exhausted_current_lane_falsified",
            "required_next_action": "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline",
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "repair_row_count": 11,
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
        },
        polymarket_constraint_graph={
            "blocked_count": 11,
            "blocker_counts": {"missing_rules_provenance": 11},
            "blocked_rows": [
                {
                    "event_id": "event-dead",
                    "relation_group": "dead-binary",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                }
            ],
        },
        prediction_market_alpha_map={"positive_edge_candidate_count": 0, "paper_review_candidate_count": 0},
        same_venue_reprobe_repair_queue={"repair_bucket_counts": {}},
    )

    assert status["verdict"] == "PAUSE_AND_PROVE"
    assert status["current_direction_decision"] == "constraint_graph_provenance_lane_falsified_redirect_to_next_alpha_family"
    assert (
        status["required_next_action"]
        == "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline"
    )
    assert status["required_proof_disproof_artifact"] == "bounded_prediction_market_alpha_map_generation_package"
    assert status["proof_frontier"]["constraint_graph_resolution_source_repair_status"] == "blocked_v2_resolution_source_provenance_exhausted_requires_falsification"
    assert status["proof_frontier"]["frontier_rows"][0]["paper_execution_authorized"] is False
    assert status["paper_execution_authorized"] is False
    assert status["live_execution_authorized"] is False
    assert status["ready_for_live_submit"] is False
    assert status["ready_to_load_funds"] is False



def test_alpha_generation_recommends_project_closeout_when_final_family_proof_has_zero_usable_candidates() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 102,
            "candidate_count": 0,
            "no_edge_count": 19,
            "blocked_count": 32,
            "blocker_counts": {"missing_rules_provenance": 23, "constraint_not_exact": 9},
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "repair_row_count": 23,
            "materialized_named_source_group_count": 0,
        },
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
        },
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families",
            "strict_fv_linkage_decision": "kill_unlinked_family_or_expand_next_alpha_family",
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "repair_bucket_counts": {"missing_strict_fv_linkage": 10, "wide_spread": 6},
        },
    )

    assert package["status"] == "blocked_current_candidate_lanes_falsified"
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["alpha_map_positive_edge_candidate_count"] == 0
    assert package["usable_source_candidate_row_count"] == 0
    assert package["candidate_shortfall_after_generation"] == 5
    assert package["final_bounded_proof_disproof_attempted"] is True
    assert package["project_closeout_review_recommended"] is True
    assert package["recommended_operator_decision"] == "close_or_radically_pivot_project_before_more_engineering"
    assert package["kill_criteria_triggered"] == [
        "zero_usable_candidate_rows_after_final_family_expansion",
        "zero_positive_edge_candidates_after_final_family_expansion",
        "candidate_pool_shortfall_after_final_family_expansion",
        "constraint_graph_lane_falsified",
        "same_venue_strict_fv_lane_falsified",
    ]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_alpha_map_generation_package_routes_materialized_positive_edges_to_risk_fill_proof() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={
            "artifact_present": True,
            "candidate_count": 2,
            "positive_edge_candidate_count": 2,
            "paper_review_candidate_count": 0,
            "blocked_candidate_count": 2,
            "edge_proof_state": {
                "status": "positive_edge_candidates_need_risk_fill_proof",
                "positive_edge_blocker_counts": {"fill_replay_missing": 2, "missing_risk_terms": 2},
                "required_proof_terms": ["resolution_risk", "manipulation_risk", "fill_replay"],
                "proof_frontier_candidates": [
                    {
                        "candidate_key": "candidate-a",
                        "family": "constraint_violation",
                        "venue": "polymarket",
                        "market_id": "market-a",
                        "outcome_id": "constraint:multi_outcome_underround",
                        "alpha_score": 2.04,
                        "expected_edge_after_costs_bps": 450.0,
                        "blockers": ["fill_replay_missing", "missing_risk_terms"],
                        "required_proof_terms": ["resolution_risk", "manipulation_risk", "fill_replay"],
                        "primary_next_proof_term": "resolution_risk",
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            },
        },
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 9,
            "candidate_count": 2,
            "no_edge_count": 3,
            "blocked_count": 1,
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["status"] == "blocked_alpha_map_edge_candidates_need_risk_fill_proof"
    assert package["required_next_action"] == "prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline"
    assert package["alpha_map_artifact_present"] is True
    assert package["alpha_map_positive_edge_candidate_count"] == 2
    assert package["alpha_map_edge_proof_status"] == "positive_edge_candidates_need_risk_fill_proof"
    assert package["alpha_map_edge_proof_blocker_counts"] == {"fill_replay_missing": 2, "missing_risk_terms": 2}
    assert package["alpha_map_edge_proof_required_terms"] == ["resolution_risk", "manipulation_risk", "fill_replay"]
    assert package["alpha_map_edge_proof_frontier_candidates"] == [
        {
            "candidate_key": "candidate-a",
            "family": "constraint_violation",
            "venue": "polymarket",
            "market_id": "market-a",
            "outcome_id": "constraint:multi_outcome_underround",
            "alpha_score": 2.04,
            "expected_edge_after_costs_bps": 450.0,
            "blockers": ["fill_replay_missing", "missing_risk_terms"],
            "required_proof_terms": ["resolution_risk", "manipulation_risk", "fill_replay"],
            "primary_next_proof_term": "resolution_risk",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    ]
    assert package["paper_candidate_pool_additions_ready_count"] == 0
    assert package["candidate_shortfall_after_generation"] == 5
    assert "alpha_map_candidate_pool_shortfall" in package["blockers"]
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_alpha_map_generation_package_treats_constraint_graph_no_edge_as_falsification_not_missing_source() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 12,
            "candidate_count": 0,
            "no_edge_count": 4,
            "blocked_count": 0,
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["status"] == "blocked_constraint_graph_no_edge_candidates"
    assert package["required_next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert package["source_artifact_count"] == 1
    assert package["source_row_count"] == 12
    assert package["usable_source_candidate_row_count"] == 0
    assert package["constraint_graph_no_edge_count"] == 4
    assert "constraint_graph_no_edge_candidates" in package["blockers"]


def test_alpha_map_generation_package_routes_mixed_no_edge_and_blocked_graph_to_repair() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        prediction_market_alpha_map={"artifact_present": False, "candidate_count": 0},
        cross_venue_ev={},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 98,
            "candidate_count": 0,
            "no_edge_count": 25,
            "blocked_count": 24,
            "blocker_counts": {"missing_rules_provenance": 24},
            "blocked_rows": [
                {
                    "event_id": "event-missing-rules",
                    "relation_group": "binary-pair",
                    "constraint_type": "binary_complement_underround",
                    "blockers": ["missing_rules_provenance"],
                }
            ],
            "no_edge_rows": [
                {
                    "event_id": "event-no-edge",
                    "relation_group": "clean-binary-pair",
                    "constraint_type": "binary_complement_underround",
                    "reason": "true_no_constraint_violation_after_costs",
                }
            ],
        },
        broad_same_venue_reprobe={"candidate_count": 10},
    )

    assert package["status"] == "blocked_constraint_graph_rows_need_repair"
    assert package["required_next_action"] == "repair_constraint_graph_source_row_metadata_or_expand_family_offline"
    assert package["constraint_graph_no_edge_count"] == 25
    assert package["constraint_graph_blocked_count"] == 24
    assert package["constraint_graph_repair_frontier"][0]["primary_blocker"] == "missing_rules_provenance"
    assert "constraint_graph_no_edge_candidates" in package["blockers"]
    assert "constraint_graph_blocked_candidates" in package["blockers"]


def test_build_summary_routes_materialized_constraint_graph_to_alpha_map_artifact_build(tmp_path) -> None:
    module = _load_module()
    (tmp_path / "polymarket-constraint-graph-cycle-77.json").write_text(
        json.dumps(
            {
                "artifact_type": "polymarket_constraint_graph",
                "cycle_id": 77,
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
                "source_row_count": 9,
                "candidate_count": 2,
                "no_edge_count": 3,
                "blocked_count": 1,
                "blocker_counts": {"constraint_not_exact": 1},
                "blocked_rows": [
                    {
                        "event_id": "event-a",
                        "relation_group": "basket-a",
                        "constraint_type": "multi_outcome_underround",
                        "blockers": ["constraint_not_exact"],
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
                "no_edge_rows": [
                    {
                        "event_id": "event-b",
                        "relation_group": "basket-b",
                        "constraint_type": "multi_outcome_underround",
                        "reason": "true_no_constraint_violation_after_costs",
                        "paper_execution_authorized": True,
                        "live_execution_authorized": True,
                    }
                ],
            }
        )
    )
    (tmp_path / "cross-venue-ev-cycle-77.json").write_text(json.dumps({"schema": "cross_venue_ev_v1", "rows": []}))
    (tmp_path / "broad-same-venue-reprobe-cycle-77.json").write_text(json.dumps({"candidate_count": 10}))

    summary = module.build_summary(tmp_path)

    assert summary["latest_artifacts"]["polymarket_constraint_graph"] == "polymarket-constraint-graph-cycle-77.json"
    package = summary["bounded_prediction_market_alpha_map_generation_package"]
    assert package["status"] == "blocked_alpha_map_artifact_not_materialized"
    assert package["required_next_action"] == "build_prediction_market_alpha_map_artifact_from_constraint_graph_candidates_offline"
    assert package["constraint_graph_candidate_count"] == 2
    assert package["source_row_count"] == 9
    graph = summary["polymarket_constraint_graph"]
    assert graph["blocked_rows"][0]["paper_execution_authorized"] is False
    assert graph["blocked_rows"][0]["live_execution_authorized"] is False
    assert graph["no_edge_rows"][0]["paper_execution_authorized"] is False
    assert graph["no_edge_rows"][0]["live_execution_authorized"] is False


def test_alpha_generation_routes_past_killed_same_venue_zero_spread_family() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={},
        cross_venue_ev={"rows": []},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 12,
            "candidate_count": 0,
            "blocked_count": 6,
            "no_edge_count": 4,
            "blocker_counts": {"missing_rules_provenance": 6},
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "repair_row_count": 6,
            "materialized_named_source_group_count": 0,
        },
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "fill_realism_blocker_counts": {"wide_spread": 10},
        },
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "failed_fresh_same_venue_reprobe_zero_spread_survivors",
            "spread_viability_decision": "kill_same_venue_family_or_expand_next_alpha_family",
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "candidate_pool_after_spread_filter_count": 0,
        },
    )

    assert package["next_candidate_family_lane"] == "prediction_market_alpha_family_expansion"
    assert package["status"] == "blocked_current_candidate_lanes_falsified"
    assert package["required_next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert "same_venue_spread_family_falsified" in package["blockers"]
    lanes = package["next_candidate_family_lanes"]
    assert lanes[0]["lane_id"] == "prediction_market_alpha_family_expansion"
    assert lanes[0]["paper_execution_authorized"] is False
    assert lanes[1]["lane_id"] == "same_venue_reprobe_strict_fv_repair"
    assert lanes[1]["status"] == "falsified_or_exhausted"
    assert lanes[1]["required_next_action"] == "do_not_reopen_without_new_fresh_spread_survivor_evidence"
    assert lanes[1]["paper_execution_authorized"] is False
    assert lanes[1]["live_execution_authorized"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False



def test_alpha_generation_routes_past_strict_fv_unlinked_same_venue_family() -> None:
    module = _load_module()

    package = module._build_bounded_prediction_market_alpha_map_generation_package(
        bounded_alternate_family_discovery_experiment_package={
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "minimum_new_family_candidate_count": 5,
        },
        prediction_market_alpha_map={},
        cross_venue_ev={"rows": []},
        polymarket_constraint_graph={
            "artifact_present": True,
            "source_row_count": 12,
            "candidate_count": 0,
            "blocked_count": 6,
            "no_edge_count": 4,
            "blocker_counts": {"missing_rules_provenance": 6},
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "repair_row_count": 6,
            "materialized_named_source_group_count": 0,
        },
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fair_value_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "fair_value_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 10},
        },
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "failed_no_accepted_strict_fv_linkage_for_spread_survivor_families",
            "strict_fv_linkage_decision": "kill_unlinked_family_or_expand_next_alpha_family",
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "candidate_pool_after_spread_filter_count": 4,
            "strict_fv_linkage_missing_families": ["spread_dislocation_mean_reversion"],
        },
    )

    assert package["next_candidate_family_lane"] == "prediction_market_alpha_family_expansion"
    assert package["status"] == "blocked_current_candidate_lanes_falsified"
    assert "same_venue_strict_fv_linkage_family_falsified" in package["blockers"]
    lanes = package["next_candidate_family_lanes"]
    assert lanes[1]["lane_id"] == "same_venue_reprobe_strict_fv_repair"
    assert lanes[1]["status"] == "falsified_or_exhausted"
    assert lanes[1]["strict_fv_linkage_decision"] == "kill_unlinked_family_or_expand_next_alpha_family"
    assert lanes[1]["required_next_action"] == "do_not_reopen_without_new_strict_fv_linkage_evidence"
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False


def test_money_extraction_plan_routes_alpha_map_generation_package_over_alternate_discovery_package() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
        },
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_no_usable_alpha_source_rows",
            "required_next_action": "materialize_constraint_graph_source_rows_from_polymarket_events_offline",
            "source_artifact_count": 1,
            "source_row_count": 2,
            "usable_source_candidate_row_count": 0,
            "candidate_shortfall_after_generation": 5,
        },
        broad_same_venue_reprobe={"candidate_count": 10, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "materialize_constraint_graph_source_rows_from_polymarket_events_offline"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "materialize_constraint_graph_source_rows_from_polymarket_events_offline"
    assert paper_track["evidence"]["alpha_map_generation_status"] == "blocked_no_usable_alpha_source_rows"
    assert paper_track["evidence"]["alpha_map_generation_source_row_count"] == 2
    assert paper_track["evidence"]["alpha_map_generation_usable_source_candidate_row_count"] == 0
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_money_extraction_plan_routes_expansion_after_same_venue_and_constraint_lanes_are_falsified() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_current_candidate_lanes_falsified",
            "required_next_action": "expand_or_falsify_next_prediction_market_alpha_family_offline",
            "source_artifact_count": 2,
            "source_row_count": 110,
            "usable_source_candidate_row_count": 0,
            "candidate_shortfall_after_generation": 5,
        },
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "failed_fresh_same_venue_reprobe_zero_spread_survivors",
            "required_next_action": "kill_same_venue_spread_dislocation_family_or_expand_next_alpha_family_offline",
            "spread_viability_decision": "kill_same_venue_family_or_expand_next_alpha_family",
        },
        constraint_graph_resolution_source_provenance_repair_package={
            "status": "blocked_v2_resolution_source_provenance_exhausted_requires_falsification",
            "required_next_action": "falsify_or_drop_unrepairable_constraint_graph_rows_without_named_resolution_source",
            "repair_row_count": 29,
        },
        broad_same_venue_reprobe={"candidate_count": 10, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert plan["tracks"][0]["next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert plan["tracks"][0]["evidence"]["alpha_map_generation_status"] == "blocked_current_candidate_lanes_falsified"
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_money_extraction_plan_routes_same_venue_strict_repair_package_over_generic_alpha_route() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        bounded_prediction_market_alpha_map_generation_package={
            "status": "blocked_constraint_graph_provenance_exhausted_current_lane_falsified",
            "required_next_action": "repair_same_venue_reprobe_strict_fv_notional_and_spread_or_expand_next_alpha_family_offline",
            "source_artifact_count": 2,
            "source_row_count": 92,
            "usable_source_candidate_row_count": 0,
            "candidate_shortfall_after_generation": 5,
        },
        same_venue_reprobe_strict_fv_notional_spread_repair_package={
            "status": "blocked_pending_same_venue_reprobe_strict_fv_notional_spread_repair",
            "required_next_action": "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe",
            "repair_track_counts": {
                "requested_notional_materialization": 10,
                "strict_fv_linkage_materialization": 10,
                "spread_filter_or_fresh_reprobe": 4,
            },
        },
        broad_same_venue_reprobe={"candidate_count": 10, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "materialize_requested_notional_and_strict_fv_links_for_spread_filtered_same_venue_reprobe"
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False



def test_money_extraction_plan_routes_alternate_family_discovery_package_over_decision() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "required_next_action": "run_bounded_alternate_family_discovery_experiment",
            "current_direction_kill_recommended": True,
            "residual_repair_continuation_allowed": False,
        },
        bounded_alternate_family_discovery_experiment_package={
            "status": "blocked_no_alternate_family_artifact",
            "required_next_action": "generate_bounded_prediction_market_alpha_map_candidate_families_offline",
            "alternate_family_candidate_count": 0,
            "paper_candidate_pool_additions_ready_count": 0,
            "candidate_shortfall_after_alternate_discovery": 5,
        },
        broad_same_venue_reprobe={"candidate_count": 10, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "generate_bounded_prediction_market_alpha_map_candidate_families_offline"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "generate_bounded_prediction_market_alpha_map_candidate_families_offline"
    assert paper_track["evidence"]["alternate_family_discovery_status"] == "blocked_no_alternate_family_artifact"
    assert paper_track["evidence"]["alternate_family_discovery_candidate_count"] == 0
    assert paper_track["evidence"]["alternate_family_discovery_shortfall"] == 5
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_money_extraction_plan_routes_kill_or_alternate_family_decision_over_failed_proof_disproof() -> None:
    module = _load_module()
    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_persistent_negative_across_fresh_samples"},
        paper_pnl_lcb_review_package={"review_ready": True, "pnl_lcb_passed": False, "blockers": ["paper_pnl_lcb_negative"]},
        paper_candidate_quality_repair_plan={"candidate_quality_repair_required": True},
        post_quarantine_candidate_pool_repair_package={"quarantine_created_pool_shortfall": True},
        non_quarantined_residual_gap_repair_proof_disproof_package={
            "experiment_status": "failed_proof_disproof_candidate_pool_shortfall",
            "required_next_action": "kill_current_direction_or_run_alternate_family_discovery",
            "paper_candidate_pool_additions_ready_count": 0,
            "candidate_shortfall_after_proof_disproof": 5,
        },
        kill_or_alternate_family_discovery_decision_package={
            "decision": "run_bounded_alternate_family_discovery_experiment",
            "required_next_action": "run_bounded_alternate_family_discovery_experiment",
            "current_direction_kill_recommended": True,
            "residual_repair_continuation_allowed": False,
        },
        broad_same_venue_reprobe={"candidate_count": 10, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False},
    )

    assert plan["required_next_action"] == "run_bounded_alternate_family_discovery_experiment"
    paper_track = plan["tracks"][0]
    assert paper_track["next_action"] == "run_bounded_alternate_family_discovery_experiment"
    assert paper_track["evidence"]["kill_or_alternate_family_decision"] == "run_bounded_alternate_family_discovery_experiment"
    assert paper_track["evidence"]["residual_repair_continuation_allowed"] is False
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["runtime_policy_changed"] is False


def test_paper_canary_execution_evidence_package_fails_closed_without_executable_order_fields() -> None:
    module = _load_module()

    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 2,
        "positive_expectation_candidate_count": 2,
        "minimum_positive_expectation_candidate_count": 2,
        "candidate_count": 2,
        "caps": {
            "max_candidate_count": 2,
            "max_orders_per_run": 2,
            "max_notional_per_order_usd": 1.0,
            "max_total_notional_usd": 2.0,
            "allow_retries": False,
            "allow_live_orders": False,
        },
    }
    run_artifact = {
        "schema_version": "paper_only_canary_execution_v1",
        "explicit_user_paper_authorization_recorded": True,
        "paper_only": True,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": True,
        "live_execution_authorized": True,
        "runtime_policy_eligible": True,
        "runtime_policy_changed": True,
        "live_submit_attempts": 1,
        "executions_submitted": 1,
        "rows": [
            {
                "candidate_key": "alpha@1",
                "segment": "alpha@1",
                "decision_timestamp_utc": "2026-05-16T17:30:00Z",
                "paper_order_intent": "blocked_missing_executable_order_fields",
                "simulated_fill_price": None,
                "simulated_slippage_bps": None,
                "notional_usd": 0.0,
                "stop_condition_triggered": True,
                "post_run_review_status": "blocked_before_paper_order_intent",
                "missing_order_fields": ["token_id", "side", "limit_price"],
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            },
            {
                "candidate_key": "beta@1",
                "segment": "beta@1",
                "decision_timestamp_utc": "2026-05-16T17:30:00Z",
                "paper_order_intent": "blocked_missing_executable_order_fields",
                "simulated_fill_price": None,
                "simulated_slippage_bps": None,
                "notional_usd": 0.0,
                "stop_condition_triggered": True,
                "post_run_review_status": "blocked_before_paper_order_intent",
                "missing_order_fields": ["token_id", "side", "limit_price"],
            },
        ],
    }

    package = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_artifact=run_artifact,
    )

    assert package["version"] == 1
    assert package["advisory_only"] is True
    assert package["paper_only"] is True
    assert package["not_for_runtime_policy"] is True
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["trading_ready"] is False
    assert package["paper_canary_execution_attempted"] is True
    assert package["bounded_paper_canary_evidence_ready"] is False
    assert package["row_count"] == 2
    assert package["submitted_order_count"] == 0
    assert package["live_submit_attempts"] == 0
    assert package["executions_submitted"] == 0
    assert package["source_live_submit_attempts"] == 1
    assert package["source_executions_submitted"] == 1
    assert package["source_safety_counters"] == {
        "source_live_submit_attempts": 1,
        "source_executions_submitted": 1,
    }
    assert package["blockers"] == [
        "source_live_submit_attempts_nonzero_safety_incident",
        "source_executions_submitted_nonzero_safety_incident",
        "paper_order_payload_missing_or_incomplete",
        "paper_canary_rows_triggered_stop_conditions",
    ]
    assert package["required_next_action"] == "materialize_executable_paper_order_payloads_before_canary_rerun"
    assert package["rows"][0]["paper_execution_authorized"] is False
    assert package["rows"][0]["live_execution_authorized"] is False
    assert package["rows"][0]["runtime_policy_eligible"] is False

    missing_auth = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_artifact={"rows": run_artifact["rows"]},
    )
    assert missing_auth["paper_canary_execution_attempted"] is False
    assert missing_auth["blockers"][0] == "explicit_user_paper_authorization_record_missing"


def test_fresh_paper_sample_expansion_diagnostics_names_reuse_and_authorization_blockers() -> None:
    module = _load_module()

    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": False,
            "paper_canary_plan_ready_count": 5,
            "positive_expectation_candidate_count": 5,
            "caps": {"max_candidate_count": 5},
        },
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "canary_package_ready": False,
            "fresh_payload_candidate_reuse_guard_enabled": True,
            "excluded_reused_candidate_count": 7,
            "selected_candidate_count": 0,
            "skipped_candidate_count": 0,
            "omitted_missing_payload_authorization_count": 2,
            "skipped_missing_payload_fields": ["token_id", "limit_price"],
            "max_candidate_count": 5,
            "submitted_order_count": 0,
            "blockers": [
                "paper_canary_authorization_package_not_ready",
                "paper_canary_fresh_payload_candidates_missing",
            ],
        },
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": False,
            "row_count": 0,
            "authorized_plan_ready_count": 5,
            "submitted_order_count": 0,
            "blockers": [
                "paper_canary_authorization_package_not_ready",
                "paper_canary_execution_rows_missing",
            ],
        },
    )

    assert diagnostics["status"] == "blocked_fresh_payload_candidates_missing"
    assert diagnostics["required_next_action"] == "expand_fresh_payload_candidate_pool_before_next_paper_batch"
    assert diagnostics["fresh_payload_candidate_reuse_guard_enabled"] is True
    assert diagnostics["excluded_reused_candidate_count"] == 7
    assert diagnostics["selected_candidate_count"] == 0
    assert diagnostics["submitted_order_count"] == 0
    assert diagnostics["authorized_plan_ready_count"] == 5
    assert diagnostics["blockers"] == [
        "paper_canary_authorization_package_not_ready",
        "paper_canary_fresh_payload_candidates_missing",
        "paper_canary_execution_rows_missing",
    ]
    assert diagnostics["skipped_missing_payload_fields"] == ["limit_price", "token_id"]
    assert diagnostics["paper_execution_authorized"] is False
    assert diagnostics["live_execution_authorized"] is False
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False
    assert diagnostics["runtime_policy_eligible"] is False
    assert diagnostics["runtime_policy_changed"] is False


def test_fresh_paper_sample_expansion_diagnostics_routes_failed_lcb_to_fresh_samples() -> None:
    module = _load_module()

    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": True,
            "row_count": 5,
            "authorized_plan_ready_count": 5,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 5,
            "markout_ready_count": 5,
            "capacity_ready_count": 5,
            "mean_paper_pnl": 0.07924528,
            "median_paper_pnl": 0.0,
            "lower_confidence_bound": -0.07607547,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_outlier_dependency_detected"],
        },
    )

    assert diagnostics["status"] == "blocked_paper_pnl_lcb_requires_fresh_samples"
    assert diagnostics["required_next_action"] == "collect_additional_fresh_paper_samples_until_lcb_passes"
    assert diagnostics["paper_pnl_lcb_passed"] is False
    assert diagnostics["paper_pnl_lcb_blockers"] == [
        "paper_pnl_lcb_negative",
        "paper_pnl_outlier_dependency_detected",
    ]
    assert diagnostics["paper_pnl_sample_count"] == 5
    assert diagnostics["lower_confidence_bound"] == -0.07607547
    assert diagnostics["submitted_order_count"] == 5
    assert diagnostics["paper_execution_authorized"] is False
    assert diagnostics["live_execution_authorized"] is False
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False
    assert diagnostics["runtime_policy_eligible"] is False
    assert diagnostics["runtime_policy_changed"] is False
    assert diagnostics["trading_ready"] is False


def test_fresh_paper_sample_expansion_diagnostics_routes_failed_lcb_to_candidate_pool_expansion_when_current_plan_below_floor() -> None:
    module = _load_module()

    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": False,
            "positive_expectation_candidate_count": 3,
            "minimum_positive_expectation_candidate_count": 5,
            "paper_canary_plan_ready_count": 0,
            "caps": {"max_candidate_count": 3},
        },
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "canary_package_ready": True,
            "selected_candidate_count": 5,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": True,
            "row_count": 5,
            "authorized_plan_ready_count": 3,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 5,
            "markout_ready_count": 5,
            "capacity_ready_count": 5,
            "mean_paper_pnl": 0.07924528,
            "median_paper_pnl": 0.0,
            "lower_confidence_bound": -0.07607547,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_outlier_dependency_detected"],
        },
    )

    assert diagnostics["status"] == "blocked_current_paper_canary_pool_below_lcb_minimum"
    assert diagnostics["required_next_action"] == "expand_positive_expectation_candidate_pool_offline_before_next_paper_batch"
    assert diagnostics["current_authorization_package_ready"] is False
    assert diagnostics["current_positive_expectation_candidate_count"] == 3
    assert diagnostics["minimum_positive_expectation_candidate_count"] == 5
    assert diagnostics["blockers"] == [
        "paper_pnl_lcb_negative",
        "paper_pnl_outlier_dependency_detected",
        "current_paper_canary_candidate_pool_below_lcb_minimum",
    ]
    assert diagnostics["paper_execution_authorized"] is False
    assert diagnostics["live_execution_authorized"] is False
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False
    assert diagnostics["runtime_policy_eligible"] is False
    assert diagnostics["runtime_policy_changed"] is False
    assert diagnostics["trading_ready"] is False


def test_fresh_paper_sample_expansion_diagnostics_routes_reused_sample_history_to_fresh_payload_expansion() -> None:
    module = _load_module()
    rows = [
        {"candidate_key": f"candidate-{idx}", "market_id": f"m{idx}", "token_id": f"t{idx}", "side": "buy", "limit_price": 0.5}
        for idx in range(5)
    ]

    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 5,
            "positive_expectation_candidate_count": 5,
            "minimum_positive_expectation_candidate_count": 5,
        },
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "submitted_order_count": 5,
            "rows": rows,
            "blockers": [],
        },
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": True,
            "row_count": 5,
            "authorized_plan_ready_count": 5,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 5,
            "markout_ready_count": 5,
            "capacity_ready_count": 5,
            "mean_paper_pnl": 0.07924528,
            "median_paper_pnl": 0.0,
            "lower_confidence_bound": -0.07607547,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_outlier_dependency_detected"],
        },
        paper_canary_execution_history=[
            {"rows": rows, "submitted_order_count": 5},
            {"rows": rows, "submitted_order_count": 5},
        ],
    )

    assert diagnostics["status"] == "blocked_reused_paper_sample_identities_need_candidate_expansion"
    assert diagnostics["required_next_action"] == "expand_fresh_payload_candidate_pool_before_next_paper_batch"
    assert diagnostics["historical_paper_sample_artifact_count"] == 2
    assert diagnostics["historical_unique_payload_identity_count"] == 5
    assert diagnostics["latest_batch_reused_identity_count"] == 5
    assert diagnostics["latest_batch_fresh_identity_count"] == 0
    assert diagnostics["blockers"] == [
        "paper_pnl_lcb_negative",
        "paper_pnl_outlier_dependency_detected",
        "reused_paper_sample_identities_exhausted",
    ]
    assert diagnostics["paper_execution_authorized"] is False
    assert diagnostics["live_execution_authorized"] is False
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False
    assert diagnostics["runtime_policy_eligible"] is False
    assert diagnostics["runtime_policy_changed"] is False
    assert diagnostics["trading_ready"] is False


def test_fresh_payload_candidate_expansion_plan_prioritizes_authorized_families_missing_executable_payloads() -> None:
    module = _load_module()

    plan = module._build_fresh_payload_candidate_expansion_plan(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 5,
            "rows": [
                {"family": "orderbook_imbalance_reversion"},
                {"family": "semantic_resolution_risk_monitor"},
                {"family": "semantic_resolution_risk_monitor"},
                {"family": "semantic_title_rules_divergence_monitor"},
            ],
        },
        paper_canary_execution_artifact={
            "rows": [
                {"family": "orderbook_imbalance_reversion", "candidate_key": "ob-1"},
                {"family": "orderbook_imbalance_reversion", "candidate_key": "ob-2"},
            ],
            "omitted_missing_payload_authorization_rows": [
                {
                    "family": "semantic_resolution_risk_monitor",
                    "candidate_key": "semantic_resolution_risk_monitor@1",
                    "missing_order_fields": ["limit_price", "side", "token_id"],
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                },
                {
                    "family": "semantic_resolution_risk_monitor",
                    "candidate_key": "semantic_resolution_risk_monitor@2",
                    "missing_order_fields": ["side", "token_id"],
                },
                {
                    "family": "semantic_title_rules_divergence_monitor",
                    "candidate_key": "semantic_title_rules_divergence_monitor@1",
                    "missing_order_fields": ["limit_price", "side", "token_id"],
                },
            ],
        },
        fresh_paper_sample_expansion_diagnostics={
            "status": "blocked_reused_paper_sample_identities_need_candidate_expansion",
            "required_next_action": "expand_fresh_payload_candidate_pool_before_next_paper_batch",
            "latest_batch_reused_identity_count": 5,
            "latest_batch_fresh_identity_count": 0,
        },
    )

    assert plan["schema_version"] == "fresh_payload_candidate_expansion_plan_v1"
    assert plan["status"] == "blocked_authorized_family_payload_materialization_missing"
    assert plan["required_next_action"] == "materialize_executable_payloads_for_authorized_families_before_next_paper_batch"
    assert plan["missing_executable_payload_count"] == 3
    assert plan["missing_payload_family_count"] == 2
    assert plan["latest_batch_reused_identity_count"] == 5
    assert plan["latest_batch_fresh_identity_count"] == 0
    assert plan["blockers"] == [
        "authorized_family_executable_payloads_missing",
        "latest_paper_batch_reused_all_payload_identities",
    ]
    assert plan["family_rows"] == [
        {
            "family": "orderbook_imbalance_reversion",
            "authorized_count": 1,
            "latest_materialized_count": 2,
            "missing_executable_payload_count": 0,
            "missing_order_fields": [],
            "required_repair": "none",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
        {
            "family": "semantic_resolution_risk_monitor",
            "authorized_count": 2,
            "latest_materialized_count": 0,
            "missing_executable_payload_count": 2,
            "missing_order_fields": ["limit_price", "side", "token_id"],
            "required_repair": "materialize_executable_payload_fields_offline",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
        {
            "family": "semantic_title_rules_divergence_monitor",
            "authorized_count": 1,
            "latest_materialized_count": 0,
            "missing_executable_payload_count": 1,
            "missing_order_fields": ["limit_price", "side", "token_id"],
            "required_repair": "materialize_executable_payload_fields_offline",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
    ]
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["ready_to_load_funds"] is False
    assert plan["ready_for_live_submit"] is False
    assert plan["runtime_policy_eligible"] is False
    assert plan["runtime_policy_changed"] is False
    assert plan["trading_ready"] is False


def test_money_extraction_blocker_plan_uses_fresh_payload_expansion_plan_when_authorized_families_lack_payloads() -> None:
    module = _load_module()

    blocker_plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_review_missing"},
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 5,
            "blockers": ["paper_pnl_lcb_negative"],
        },
        fresh_paper_sample_expansion_diagnostics={
            "status": "blocked_reused_paper_sample_identities_need_candidate_expansion",
            "required_next_action": "expand_fresh_payload_candidate_pool_before_next_paper_batch",
            "blockers": ["reused_paper_sample_identities_exhausted"],
        },
        fresh_payload_candidate_expansion_plan={
            "status": "blocked_authorized_family_payload_materialization_missing",
            "required_next_action": "materialize_executable_payloads_for_authorized_families_before_next_paper_batch",
            "missing_executable_payload_count": 3,
            "missing_payload_family_count": 2,
            "blockers": ["authorized_family_executable_payloads_missing"],
        },
        broad_same_venue_reprobe={},
        cross_venue_outcome_arbitrage={},
        cross_venue_ev={},
        tiny_live_prep_manifest_package={},
        capital_prefunding_readiness_package={},
    )

    assert blocker_plan["required_next_action"] == "materialize_executable_payloads_for_authorized_families_before_next_paper_batch"
    paper_track = blocker_plan["tracks"][0]
    assert paper_track["next_action"] == "materialize_executable_payloads_for_authorized_families_before_next_paper_batch"
    assert paper_track["evidence"]["fresh_payload_candidate_expansion_status"] == "blocked_authorized_family_payload_materialization_missing"
    assert paper_track["evidence"]["missing_executable_payload_count"] == 3
    assert paper_track["evidence"]["missing_payload_family_count"] == 2
    assert paper_track["blockers"] == [
        "paper_pnl_lcb_negative",
        "reused_paper_sample_identities_exhausted",
        "authorized_family_executable_payloads_missing",
    ]
    assert blocker_plan["paper_execution_authorized"] is False
    assert blocker_plan["live_execution_authorized"] is False
    assert blocker_plan["ready_to_load_funds"] is False
    assert blocker_plan["ready_for_live_submit"] is False
    assert blocker_plan["runtime_policy_eligible"] is False
    assert blocker_plan["runtime_policy_changed"] is False
    assert blocker_plan["trading_ready"] is False


def test_fresh_paper_sample_expansion_diagnostics_routes_missing_markout_to_later_observe_cycle() -> None:
    module = _load_module()

    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": True,
            "row_count": 5,
            "authorized_plan_ready_count": 5,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_pnl_lcb_review_package={
            "review_ready": False,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 0,
            "markout_ready_count": 0,
            "capacity_ready_count": 5,
            "blockers": ["paper_pnl_rows_missing", "paper_markout_window_missing"],
        },
    )

    assert diagnostics["status"] == "blocked_pending_post_paper_markout"
    assert diagnostics["required_next_action"] == "collect_later_observe_cycle_markouts_before_lcb_review"
    assert diagnostics["paper_pnl_lcb_review_ready"] is False
    assert diagnostics["paper_pnl_lcb_passed"] is False
    assert diagnostics["paper_pnl_lcb_blockers"] == ["paper_pnl_rows_missing", "paper_markout_window_missing"]
    assert diagnostics["paper_pnl_sample_count"] == 0
    assert diagnostics["markout_ready_count"] == 0
    assert diagnostics["submitted_order_count"] == 5
    assert diagnostics["paper_execution_authorized"] is False
    assert diagnostics["live_execution_authorized"] is False
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False
    assert diagnostics["runtime_policy_eligible"] is False
    assert diagnostics["runtime_policy_changed"] is False
    assert diagnostics["trading_ready"] is False


def test_fresh_paper_sample_expansion_diagnostics_routes_missing_markout_and_capacity_to_combined_collection() -> None:
    module = _load_module()

    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_canary_execution_evidence_package={
            "bounded_paper_canary_evidence_ready": True,
            "row_count": 5,
            "authorized_plan_ready_count": 5,
            "submitted_order_count": 5,
            "blockers": [],
            "rows": [
                {
                    "market_id": f"m{idx}",
                    "token_id": f"token-{idx}",
                    "side": "buy",
                    "limit_price": 0.4,
                    "notional_usd": 1.0,
                    "markout_price": None,
                    "markout_window_seconds": None,
                    "capacity_notional_p10": None,
                    "max_safe_order_size": None,
                }
                for idx in range(5)
            ],
        },
        paper_pnl_lcb_review_package={
            "review_ready": False,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 0,
            "markout_ready_count": 0,
            "capacity_ready_count": 0,
            "blockers": [
                "paper_pnl_rows_missing",
                "paper_markout_window_missing",
                "capacity_p10_below_intended_size",
                "drawdown_capacity_divergence_review_missing",
            ],
        },
    )

    assert diagnostics["status"] == "blocked_pending_post_paper_markout"
    assert diagnostics["required_next_action"] == "collect_later_observe_cycle_markouts_and_capacity_evidence_before_lcb_review"
    assert diagnostics["paper_rows_missing_markout_count"] == 5
    assert diagnostics["paper_rows_missing_capacity_count"] == 5
    assert diagnostics["paper_rows_missing_capacity_fields"] == ["capacity_notional_p10", "max_safe_order_size"]
    assert diagnostics["paper_execution_authorized"] is False
    assert diagnostics["live_execution_authorized"] is False
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False
    assert diagnostics["runtime_policy_eligible"] is False
    assert diagnostics["runtime_policy_changed"] is False
    assert diagnostics["trading_ready"] is False


def test_fresh_paper_sample_expansion_diagnostics_branch_statuses_remain_fail_closed() -> None:
    module = _load_module()
    cases = [
        (
            "blocked_authorization_package_not_ready",
            {"paper_canary_authorization_package_ready": False, "paper_canary_plan_ready_count": 5},
            {"explicit_user_paper_authorization_recorded": True, "blockers": []},
            {"bounded_paper_canary_evidence_ready": False, "row_count": 0, "blockers": []},
            "refresh_paper_canary_authorization_package_before_next_batch",
        ),
        (
            "blocked_explicit_paper_authorization_missing",
            {"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
            {"explicit_user_paper_authorization_recorded": False, "blockers": []},
            {
                "bounded_paper_canary_evidence_ready": False,
                "row_count": 5,
                "blockers": ["explicit_user_paper_authorization_record_missing"],
            },
            "record_explicit_paper_authorization_before_canary_execution",
        ),
        (
            "blocked_payload_missing_or_incomplete",
            {"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
            {"explicit_user_paper_authorization_recorded": True, "blockers": ["paper_order_payload_missing_or_incomplete"]},
            {
                "bounded_paper_canary_evidence_ready": False,
                "row_count": 5,
                "blockers": ["paper_order_payload_missing_or_incomplete"],
            },
            "materialize_executable_paper_order_payloads_before_canary_rerun",
        ),
        (
            "blocked_incomplete_authorized_batch",
            {"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
            {"explicit_user_paper_authorization_recorded": True, "blockers": []},
            {
                "bounded_paper_canary_evidence_ready": False,
                "row_count": 2,
                "authorized_plan_ready_count": 5,
                "blockers": ["paper_canary_execution_row_count_below_authorized_plan"],
            },
            "rerun_paper_canary_with_full_authorized_candidate_batch",
        ),
        (
            "ready_for_paper_pnl_lcb_review",
            {"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
            {"explicit_user_paper_authorization_recorded": True, "submitted_order_count": 5, "blockers": []},
            {
                "bounded_paper_canary_evidence_ready": True,
                "row_count": 5,
                "authorized_plan_ready_count": 5,
                "submitted_order_count": 5,
                "blockers": [],
            },
            "review_bounded_paper_canary_pnl_lcb_drawdown_capacity_divergence",
        ),
    ]

    for status, canary_package, artifact, evidence, expected_action in cases:
        diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
            paper_only_canary_authorization_package=canary_package,
            paper_canary_execution_artifact=artifact,
            paper_canary_execution_evidence_package=evidence,
        )

        assert diagnostics["status"] == status
        assert diagnostics["required_next_action"] == expected_action
        assert diagnostics["paper_execution_authorized"] is False
        assert diagnostics["live_execution_authorized"] is False
        assert diagnostics["ready_to_load_funds"] is False
        assert diagnostics["ready_for_live_submit"] is False
        assert diagnostics["runtime_policy_eligible"] is False
        assert diagnostics["runtime_policy_changed"] is False
        assert diagnostics["trading_ready"] is False


def test_paper_canary_execution_evidence_requires_full_authorized_five_row_plan() -> None:
    module = _load_module()
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 5,
        "positive_expectation_candidate_count": 5,
        "minimum_positive_expectation_candidate_count": 5,
        "candidate_count": 5,
        "caps": {"max_candidate_count": 5, "max_orders_per_run": 5},
    }
    rows = []
    for idx in range(2):
        rows.append(
            {
                "candidate_key": f"v1|alpha|token-{idx}|buy",
                "segment": f"alpha@{idx}",
                "decision_timestamp_utc": "2026-05-16T17:30:00Z",
                "paper_order_intent": "simulate_paper_order",
                "token_id": f"token-{idx}",
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "simulated_slippage_bps": 0.0,
                "notional_usd": 1.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )

    package = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": rows,
        },
    )

    assert package["row_count"] == 2
    assert package["authorized_plan_ready_count"] == 5
    assert package["bounded_paper_canary_evidence_ready"] is False
    assert package["submitted_order_count"] == 0
    assert "paper_canary_execution_row_count_below_authorized_plan" in package["blockers"]
    assert package["required_next_action"] == "rerun_paper_canary_with_full_authorized_candidate_batch"


def test_capital_prefunding_readiness_package_blocks_loading_funds_until_paper_evidence_and_live_prep() -> None:
    module = _load_module()

    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 3,
        "positive_expectation_candidate_count": 3,
        "minimum_positive_expectation_candidate_count": 2,
        "candidate_count": 3,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
        "strict_fv_ready_count": 0,
        "paper_execution_authorized": True,
        "live_execution_authorized": True,
        "runtime_policy_eligible": True,
        "runtime_policy_changed": True,
        "caps": {
            "max_candidate_count": 3,
            "max_orders_per_run": 3,
            "max_notional_per_order_usd": 1.0,
            "max_total_notional_usd": 3.0,
            "allow_retries": False,
            "allow_live_orders": False,
        },
    }
    burndown = {
        "trading_ready": True,
        "paper_execution_authorized": True,
        "live_execution_authorized": True,
        "runtime_policy_eligible": True,
        "next_blocker_id": "paper_execution_not_authorized",
    }

    package = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=canary_package,
        trading_readiness_blocker_burndown=burndown,
    )

    assert package["version"] == 1
    assert package["advisory_only"] is True
    assert package["not_for_runtime_policy"] is True
    assert package["pre_funding_review_package_ready"] is True
    assert package["ready_to_load_funds"] is False
    assert package["capital_deposit_recommended"] is False
    assert package["max_recommended_funding_usd"] == 0.0
    assert package["required_current_balance_usd"] == 0.0
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["trading_ready"] is False
    assert package["readiness_signal_is_authorization"] is False
    assert package["source_evidence"] == {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 3,
        "positive_expectation_candidate_count": 3,
        "minimum_positive_expectation_candidate_count": 2,
        "candidate_count": 3,
        "explicit_paper_authorization_recorded": False,
        "bounded_paper_canary_evidence_ready": False,
        "paper_pnl_lcb_passed": False,
        "paper_pnl_lcb_blockers": [],
        "tiny_live_prep_manifest_ready": False,
        "tiny_live_prep_manifest_blockers": [],
        "funding_approval_boundary_ready": False,
        "approved_funding_amount_usd": None,
        "funding_approval_boundary_blockers": [],
        "paper_canary_execution_blockers": [],
    }
    assert package["capital_loading_contract"] == {
        "funding_before_paper_canary_passes_allowed": False,
        "funding_before_tiny_live_prep_review_allowed": False,
        "requires_separate_user_funding_approval": True,
        "requires_manual_funding_transfer_outside_agent": True,
        "wallet_or_funder_changes_allowed": False,
        "credentials_or_signer_changes_allowed": False,
        "runtime_policy_change_allowed": False,
    }
    assert package["safe_env_requirements"] == {
        "AI_SCREENER_LIVE_ENABLED": "false",
        "AI_SCREENER_KILL_SWITCH": "true",
        "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
    }
    assert package["blockers"] == [
        "explicit_paper_authorization_missing",
        "bounded_paper_canary_evidence_missing",
        "paper_pnl_lcb_drawdown_capacity_divergence_review_missing",
        "tiny_live_prep_manifest_missing",
        "explicit_funding_approval_missing",
    ]
    assert package["required_next_action"] == "do_not_load_funds_yet__authorize_and_run_bounded_paper_canary_first"

    authorized_but_blocked = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=canary_package,
        trading_readiness_blocker_burndown=burndown,
        paper_canary_execution_evidence_package={
            "paper_canary_execution_attempted": True,
            "bounded_paper_canary_evidence_ready": False,
            "blockers": ["paper_order_payload_missing_or_incomplete"],
        },
    )
    assert "explicit_paper_authorization_missing" not in authorized_but_blocked["blockers"]
    assert "bounded_paper_canary_evidence_missing" in authorized_but_blocked["blockers"]
    assert authorized_but_blocked["source_evidence"]["explicit_paper_authorization_recorded"] is True
    assert authorized_but_blocked["required_next_action"] == "materialize_executable_paper_order_payloads_before_canary_rerun"

    not_ready = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 1,
            "positive_expectation_candidate_count": 1,
            "minimum_positive_expectation_candidate_count": 2,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        trading_readiness_blocker_burndown={"trading_ready": False},
    )
    assert not_ready["pre_funding_review_package_ready"] is False
    assert not_ready["ready_to_load_funds"] is False
    assert not_ready["blockers"][0] == "paper_canary_authorization_package_not_ready"
    assert not_ready["required_next_action"] == "repair_paper_canary_authorization_package_before_any_funding"


def test_trading_readiness_burndown_does_not_mark_ready_with_missing_paper_canary_evidence() -> None:
    module = _load_module()

    burndown = module._build_trading_readiness_blocker_burndown(
        strict_fv_gate={
            "ready": True,
            "fresh_quote_candidate_count": 1,
            "fill_capacity_ready_count": 1,
            "shadow_acceptance_frontier_count": 1,
            "accepted_segment_count": 1,
            "strict_fv_ready_count": 1,
            "fair_value_available_count": 1,
            "after_cost_edge_available_count": 1,
            "positive_after_cost_edge_count": 1,
            "blocker_counts": {},
        },
        manual_paper_review_authorization_boundary={
            "paper_execution_authorized": True,
            "live_execution_authorized": True,
            "runtime_policy_eligible": True,
            "manual_review_boundary_ready_count": 1,
            "paper_authorized_count": 1,
        },
        positive_after_cost_edge_verification_report={"positive_after_cost_edge_verified_count": 1},
    )

    assert burndown["trading_ready"] is False
    assert burndown["readiness_signal_is_authorization"] is False
    assert burndown["next_blocker_id"] == "paper_execution_not_authorized"
    assert burndown["required_next_action"] == "create_separate_paper_only_canary_authorization_package_with_caps_runbook_and_audit"


def test_plan_compliance_counts_paper_canary_package_as_pre_authorization_milestone_only() -> None:
    module = _load_module()

    compliance = module._build_plan_compliance(
        strict_fv_gate={"ready": True, "shadow_acceptance_frontier_count": 1},
        broad_same_venue_reprobe={"fresh_quote_candidate_count": 1},
        forecast_scorecard_repair={
            "repair_row_count": 1,
            "strict_fv_calibration_review": {
                "shadow_frontier_formalization_package": {"formalization_ready_count": 1},
                "shadow_offline_fv_provenance_package": {"offline_provenance_materialized_count": 1},
            },
        },
        offline_fv_strict_gate_verification={"verification_candidate_count": 1},
        strict_scorecard_acceptance_repair_package={"repair_candidate_count": 1},
        strict_scorecard_materialization_audit={"materialization_candidate_count": 1},
        offline_strict_scorecard_artifact_package={
            "artifact_candidate_count": 1,
            "offline_accepted_scorecard_artifact_count": 1,
        },
        offline_after_cost_edge_verification_package={
            "after_cost_validation_candidate_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        offline_after_cost_ev_revalidation_report={
            "after_cost_revalidation_candidate_count": 1,
            "after_cost_ev_revalidated_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        positive_after_cost_edge_verification_report={
            "positive_edge_verification_candidate_count": 1,
            "after_cost_edge_verified_count": 1,
            "positive_after_cost_edge_verified_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
        },
        paper_only_shortlist_review_package={
            "shortlist_candidate_count": 1,
            "paper_review_ready_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        manual_paper_review_authorization_boundary={
            "manual_authorization_required": True,
            "paper_authorization_boundary_ready": True,
            "authorization_candidate_count": 1,
            "manual_review_boundary_ready_count": 1,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 1,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
    )

    assert compliance["monetization_evidence_chain_percent"] == 90
    assert compliance["monetization_readiness_percent"] == 90
    assert compliance["current_plan_compliance_percent"] == 100
    assert compliance["metric_semantics"] == {
        "current_plan_compliance_percent": "implementation-plan adherence; not capital/live-trading readiness",
        "monetization_readiness_percent": "monetization evidence-chain progress toward tiny-live readiness",
    }
    assert compliance["overall_status"] == "paper_authorization_ready"
    assert compliance["next_success_metric"] == "explicit_user_paper_authorization_for_bounded_canary"

    unsafe_compliance = module._build_plan_compliance(
        strict_fv_gate={"ready": True, "shadow_acceptance_frontier_count": 1},
        broad_same_venue_reprobe={"fresh_quote_candidate_count": 1},
        forecast_scorecard_repair={
            "repair_row_count": 1,
            "strict_fv_calibration_review": {
                "shadow_frontier_formalization_package": {"formalization_ready_count": 1},
                "shadow_offline_fv_provenance_package": {"offline_provenance_materialized_count": 1},
            },
        },
        offline_fv_strict_gate_verification={"verification_candidate_count": 1},
        strict_scorecard_acceptance_repair_package={"repair_candidate_count": 1},
        strict_scorecard_materialization_audit={"materialization_candidate_count": 1},
        offline_strict_scorecard_artifact_package={
            "artifact_candidate_count": 1,
            "offline_accepted_scorecard_artifact_count": 1,
        },
        offline_after_cost_edge_verification_package={
            "after_cost_validation_candidate_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        offline_after_cost_ev_revalidation_report={
            "after_cost_revalidation_candidate_count": 1,
            "after_cost_ev_revalidated_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        positive_after_cost_edge_verification_report={
            "positive_edge_verification_candidate_count": 1,
            "after_cost_edge_verified_count": 1,
            "positive_after_cost_edge_verified_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
        },
        paper_only_shortlist_review_package={
            "shortlist_candidate_count": 1,
            "paper_review_ready_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        manual_paper_review_authorization_boundary={
            "manual_authorization_required": True,
            "paper_authorization_boundary_ready": True,
            "authorization_candidate_count": 1,
            "manual_review_boundary_ready_count": 1,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 1,
            "paper_authorized_count": 1,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 1,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": True,
            "live_execution_authorized": False,
        },
    )
    assert unsafe_compliance["monetization_evidence_chain_percent"] == 85
    assert unsafe_compliance["overall_status"] == "paper_funnel_review_ready"
    assert unsafe_compliance["next_success_metric"] == "fair_value_available_count_above_zero_with_paper_live_authorization_false"


def test_plan_compliance_reaches_hundred_when_persistent_negative_paper_lcb_has_fail_closed_repair_lane() -> None:
    module = _load_module()

    compliance = module._build_plan_compliance(
        strict_fv_gate={"ready": True, "shadow_acceptance_frontier_count": 1},
        broad_same_venue_reprobe={"fresh_quote_candidate_count": 1},
        forecast_scorecard_repair={
            "repair_row_count": 1,
            "strict_fv_calibration_review": {
                "shadow_frontier_formalization_package": {"formalization_ready_count": 1},
                "shadow_offline_fv_provenance_package": {"offline_provenance_materialized_count": 1},
            },
        },
        offline_fv_strict_gate_verification={"verification_candidate_count": 1},
        strict_scorecard_acceptance_repair_package={"repair_candidate_count": 1},
        strict_scorecard_materialization_audit={"materialization_candidate_count": 1},
        offline_strict_scorecard_artifact_package={
            "artifact_candidate_count": 1,
            "offline_accepted_scorecard_artifact_count": 1,
        },
        offline_after_cost_edge_verification_package={
            "after_cost_validation_candidate_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        offline_after_cost_ev_revalidation_report={
            "after_cost_revalidation_candidate_count": 1,
            "after_cost_ev_revalidated_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        positive_after_cost_edge_verification_report={
            "positive_edge_verification_candidate_count": 1,
            "after_cost_edge_verified_count": 1,
            "positive_after_cost_edge_verified_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
        },
        paper_only_shortlist_review_package={
            "shortlist_candidate_count": 1,
            "paper_review_ready_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        manual_paper_review_authorization_boundary={
            "manual_authorization_required": True,
            "paper_authorization_boundary_ready": True,
            "authorization_candidate_count": 1,
            "manual_review_boundary_ready_count": 1,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 1,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        paper_canary_execution_evidence_package={
            "paper_canary_execution_attempted": True,
            "bounded_paper_canary_evidence_ready": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "status": "blocked_persistent_negative_paper_pnl_requires_candidate_quality_repair",
            "required_next_action": "repair_or_disable_negative_candidate_segments_before_more_paper_sampling",
            "negative_segment_count": 7,
            "positive_segment_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
            "ready_to_load_funds": False,
            "ready_for_live_submit": False,
        },
    )

    assert compliance["monetization_evidence_chain_percent"] == 100
    assert compliance["monetization_readiness_percent"] == 100
    assert compliance["overall_status"] == "paper_lcb_failed_candidate_quality_repair_ready"
    assert compliance["next_success_metric"] == "repair_or_disable_negative_candidate_segments_before_more_paper_sampling"
    assert compliance["readiness_signal_is_authorization"] is False
    assert compliance["capital_or_live_ready"] is False


def test_plan_compliance_does_not_treat_unsafe_candidate_quality_repair_as_hundred_percent() -> None:
    module = _load_module()

    compliance = module._build_plan_compliance(
        strict_fv_gate={"ready": True, "shadow_acceptance_frontier_count": 1},
        broad_same_venue_reprobe={"fresh_quote_candidate_count": 1},
        forecast_scorecard_repair={"repair_row_count": 1},
        paper_canary_execution_evidence_package={
            "paper_canary_execution_attempted": True,
            "bounded_paper_canary_evidence_ready": True,
        },
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "status": "blocked_persistent_negative_paper_pnl_requires_candidate_quality_repair",
            "paper_execution_authorized": True,
            "live_execution_authorized": False,
            "runtime_policy_eligible": True,
        },
    )

    assert compliance["monetization_evidence_chain_percent"] < 100
    assert compliance["overall_status"] == "paper_canary_evidence_ready"


def test_plan_compliance_stays_hundred_when_negative_segments_are_quarantined_fail_closed() -> None:
    module = _load_module()

    compliance = module._build_plan_compliance(
        strict_fv_gate={"ready": True, "shadow_acceptance_frontier_count": 1},
        broad_same_venue_reprobe={"fresh_quote_candidate_count": 1},
        forecast_scorecard_repair={
            "repair_row_count": 1,
            "strict_fv_calibration_review": {
                "shadow_frontier_formalization_package": {"formalization_ready_count": 1},
                "shadow_offline_fv_provenance_package": {"offline_provenance_materialized_count": 1},
            },
        },
        offline_fv_strict_gate_verification={"verification_candidate_count": 1},
        strict_scorecard_acceptance_repair_package={"repair_candidate_count": 1},
        strict_scorecard_materialization_audit={"materialization_candidate_count": 1},
        offline_strict_scorecard_artifact_package={
            "artifact_candidate_count": 1,
            "offline_accepted_scorecard_artifact_count": 1,
        },
        offline_after_cost_edge_verification_package={
            "after_cost_validation_candidate_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        offline_after_cost_ev_revalidation_report={
            "after_cost_revalidation_candidate_count": 1,
            "after_cost_ev_revalidated_count": 1,
            "after_cost_edge_verified_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        positive_after_cost_edge_verification_report={
            "positive_edge_verification_candidate_count": 1,
            "after_cost_edge_verified_count": 1,
            "positive_after_cost_edge_verified_count": 1,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
        },
        paper_only_shortlist_review_package={
            "shortlist_candidate_count": 5,
            "paper_review_ready_count": 5,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        manual_paper_review_authorization_boundary={
            "manual_authorization_required": True,
            "paper_authorization_boundary_ready": True,
            "authorization_candidate_count": 5,
            "manual_review_boundary_ready_count": 5,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": False,
            "paper_canary_plan_ready_count": 0,
            "quarantined_negative_segment_candidate_count": 4,
            "blockers": [
                "negative_paper_pnl_segments_quarantined",
                "candidate_count_below_minimum_after_negative_segment_quarantine",
            ],
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
            "strict_fv_ready_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        paper_canary_execution_evidence_package={
            "paper_canary_execution_attempted": True,
            "bounded_paper_canary_evidence_ready": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
        },
        paper_candidate_quality_repair_plan={
            "candidate_quality_repair_required": True,
            "required_next_action": "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine",
            "negative_segment_count": 7,
            "positive_segment_count": 0,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "runtime_policy_eligible": False,
            "ready_to_load_funds": False,
            "ready_for_live_submit": False,
        },
    )

    assert compliance["monetization_evidence_chain_percent"] == 100
    assert compliance["overall_status"] == "paper_lcb_failed_candidate_quality_repair_ready"
    assert compliance["next_success_metric"] == "repair_or_expand_positive_expectation_candidate_pool_after_negative_segment_quarantine"
    assert compliance["capital_or_live_ready"] is False


def test_plan_compliance_does_not_jump_to_sixty_from_strict_gate_ready_without_offline_fv_verification() -> None:
    module = _load_module()

    compliance = module._build_plan_compliance(
        strict_fv_gate={"ready": True, "shadow_acceptance_frontier_count": 0},
        broad_same_venue_reprobe={"fresh_quote_candidate_count": 1},
        forecast_scorecard_repair={"repair_row_count": 1, "strict_fv_calibration_review": {}},
        offline_fv_strict_gate_verification={"verification_candidate_count": 0},
    )

    assert compliance["monetization_evidence_chain_percent"] == 45
    assert compliance["current_plan_compliance_percent"] == 55


def test_money_readiness_snapshot_surfaces_forecast_policy_pnl_counterfactual_fail_closed(tmp_path) -> None:
    (tmp_path / "cycle-41.json").write_text(
        json.dumps(
            {
                "cycle_id": 41,
                "forecast_policy_pnl_counterfactual_schema_version": "forecast_policy_shadow_pnl_counterfactual_v1",
                "forecast_policy_pnl_counterfactual_advisory_only": True,
                "forecast_policy_pnl_counterfactual_not_for_runtime_policy": True,
                "forecast_policy_pnl_counterfactual_policy_metadata_count": 1,
                "forecast_policy_pnl_counterfactual_missing_policy_metadata_count": 1,
                "current_policy_shadow_pnl": {
                    "status": "available",
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "selected_count": 1,
                    "total_net_resolution_pnl": 1.25,
                },
                "hybrid_forecast_shadow_pnl": {
                    "status": "not_computed",
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "selected_count": 0,
                    "missing_policy_metadata_count": 1,
                },
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            }
        ),
        encoding="utf-8",
    )

    summary = _load_module().build_summary(tmp_path)["forecast_policy_pnl_counterfactual"]

    assert summary["schema_version"] == "forecast_policy_shadow_pnl_counterfactual_v1"
    assert summary["advisory_only"] is True
    assert summary["not_for_runtime_policy"] is True
    assert summary["policy_metadata_count"] == 1
    assert summary["missing_policy_metadata_count"] == 1
    assert summary["policies"]["current_policy_shadow_pnl"]["total_net_resolution_pnl"] == 1.25
    assert summary["policies"]["hybrid_forecast_shadow_pnl"]["status"] == "not_computed"


def test_money_readiness_snapshot_surfaces_oos_window_stability_fail_closed(tmp_path) -> None:
    (tmp_path / "cycle-42.json").write_text(
        json.dumps(
            {
                "cycle_id": 42,
                "oos_window_stability": {
                    "schema_version": "oos_window_stability_v1",
                    "advisory_only": False,
                    "not_for_runtime_policy": False,
                    "paper_execution_authorized": True,
                    "live_execution_authorized": True,
                    "segment_horizon_count": 1,
                    "stable_positive_count": 0,
                    "label_counts": {"insufficient_window_evidence": 1},
                    "blocker_counts": {"insufficient_material_windows": 1},
                    "rows": [
                        {
                            "segment": "alpha",
                            "horizon": "30m",
                            "stability_label": "insufficient_window_evidence",
                            "paper_execution_authorized": True,
                            "live_execution_authorized": True,
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    stability = _load_module().build_summary(tmp_path)["oos_window_stability"]

    assert stability["schema_version"] == "oos_window_stability_v1"
    assert stability["advisory_only"] is True
    assert stability["not_for_runtime_policy"] is True
    assert stability["paper_execution_authorized"] is False
    assert stability["live_execution_authorized"] is False
    assert stability["segment_horizon_count"] == 1
    assert stability["stable_positive_count"] == 0
    assert stability["label_counts"] == {"insufficient_window_evidence": 1}
    assert stability["blocker_counts"] == {"insufficient_material_windows": 1}
    assert stability["rows"][0]["stability_label"] == "insufficient_window_evidence"
    assert stability["rows"][0]["advisory_only"] is True
    assert stability["rows"][0]["not_for_runtime_policy"] is True
    assert stability["rows"][0]["paper_execution_authorized"] is False
    assert stability["rows"][0]["live_execution_authorized"] is False


def test_paper_only_canary_runner_materializes_safe_payload_from_observe_artifacts(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 2, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 2,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "horizon": 1},
                        {"segment": "beta@1", "family": "beta", "horizon": 1},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-9.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": "v1|alpha|token-a|buy",
                        "market_id": "m1",
                        "condition_id": "c1",
                        "token_id": "token-a",
                        "trade_side": "buy",
                        "entry_price": 0.42,
                        "executable_notional": 4.0,
                        "capacity_notional_p10": 2.5,
                        "max_safe_order_size": 2.5,
                        "capacity_divergence_bps": 0.0,
                        "book_snapshot_id": "book-alpha-1",
                        "book_timestamp_utc": "2026-05-16T17:29:45Z",
                        "quote_age_seconds": 15,
                        "markout_price": 0.46,
                        "markout_window_seconds": 300,
                        "adverse_selection_bps": 12.5,
                        "spread_at_decision_bps": 21.0,
                        "spread_at_submit_bps": 22.0,
                        "slippage_delta_bps": 1.0,
                        "adverse_selection_delta_bps": 2.0,
                    },
                    {
                        "family": "beta",
                        "candidate_key": "v1|beta|token-b|sell",
                        "market_id": "m2",
                        "condition_id": "c2",
                        "token_id": "token-b",
                        "trade_side": "sell",
                        "entry_price": 0.58,
                        "executable_notional": 3.0,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 2
    assert artifact["live_submit_attempts"] == 0
    assert artifact["executions_submitted"] == 0
    assert artifact["blockers"] == []
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["rows"][0]["token_id"] == "token-a"
    assert artifact["rows"][0]["side"] == "buy"
    assert artifact["rows"][0]["limit_price"] == 0.42
    assert artifact["rows"][0]["post_run_review_status"] == "paper_fill_simulated"
    assert artifact["rows"][0]["paper_order_payload_materialized"] is True
    assert artifact["rows"][0]["executable_order_book_snapshot_id"] == "book-alpha-1"
    assert artifact["rows"][0]["book_timestamp_utc"] == "2026-05-16T17:29:45Z"
    assert artifact["rows"][0]["quote_age_seconds"] == 15.0
    assert artifact["rows"][0]["capacity_notional_p10"] == 2.5
    assert artifact["rows"][0]["max_safe_order_size"] == 2.5
    assert artifact["rows"][0]["capacity_divergence_bps"] == 0.0
    assert artifact["rows"][0]["markout_price"] == 0.46
    assert artifact["rows"][0]["markout_window_seconds"] == 300.0
    assert artifact["rows"][0]["adverse_selection_bps"] == 12.5
    assert artifact["rows"][0]["paper_fill_simulation_version"] == "book_snapshot_v1"
    assert artifact["rows"][0]["expected_limit_price"] == 0.42
    assert artifact["rows"][0]["shadow_expected_fill_price"] == 0.42
    assert artifact["rows"][0]["paper_simulated_fill_price"] == 0.42
    assert artifact["rows"][0]["live_observed_fill_price"] is None
    assert artifact["rows"][0]["spread_at_decision_bps"] == 21.0
    assert artifact["rows"][0]["spread_at_submit_bps"] == 22.0
    assert artifact["rows"][0]["slippage_delta_bps"] == 1.0
    assert artifact["rows"][0]["adverse_selection_delta_bps"] == 2.0
    assert artifact["rows"][0]["cancel_replace_status"] == "not_applicable_paper_only"
    assert artifact["rows"][0]["post_trade_markout_price"] == 0.46
    assert artifact["rows"][0]["live_vs_shadow_mode"] == "paper_only_pre_live"


def test_paper_only_canary_runner_expands_segment_authorization_to_full_executable_payload_batch(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 3, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 3,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "candidate_key": "segment-alpha", "market_id": "segment-market", "horizon": 1, "rows": 100},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": f"v1|alpha|token-{idx}|buy",
                        "market_id": f"m{idx}",
                        "condition_id": f"c{idx}",
                        "token_id": f"token-{idx}",
                        "trade_side": "buy",
                        "entry_price": 0.40 + idx / 100,
                        "executable_notional": 2.0,
                    }
                    for idx in range(3)
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 3
    assert artifact["selected_candidate_count"] == 3
    assert artifact["skipped_candidate_count"] == 0
    assert artifact["omitted_missing_payload_authorization_count"] == 0
    assert artifact["blockers"] == []
    assert [row["token_id"] for row in artifact["rows"]] == ["token-0", "token-1", "token-2"]
    assert [row["candidate_key"] for row in artifact["rows"]] == [
        "v1|alpha|token-0|buy",
        "v1|alpha|token-1|buy",
        "v1|alpha|token-2|buy",
    ]
    assert [row["market_id"] for row in artifact["rows"]] == ["m0", "m1", "m2"]
    assert all(row["segment"] == "alpha@1" for row in artifact["rows"])
    assert all(row["paper_order_payload_materialized"] is True for row in artifact["rows"])
    assert all(row["paper_execution_authorized"] is False for row in artifact["rows"])
    assert all(row["live_execution_authorized"] is False for row in artifact["rows"])


def test_paper_only_canary_runner_allocates_payloads_across_authorized_families_before_extra_expansion(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 3, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 3,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "horizon": 1},
                        {"segment": "beta@1", "family": "beta", "horizon": 1},
                        {"segment": "gamma@1", "family": "gamma", "horizon": 1},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    rows = []
    for family, count in [("alpha", 5), ("beta", 1), ("gamma", 1)]:
        for idx in range(count):
            rows.append(
                {
                    "family": family,
                    "candidate_key": f"v1|{family}|token-{idx}|buy",
                    "market_id": f"m-{family}-{idx}",
                    "condition_id": f"c-{family}-{idx}",
                    "token_id": f"token-{family}-{idx}",
                    "trade_side": "buy",
                    "entry_price": 0.40 + idx / 100,
                    "executable_notional": 2.0,
                }
            )
    (tmp_path / "cycle-11.json").write_text(
        json.dumps({"monetization_candidate_distribution_rows": rows}),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 3
    assert [row["family"] for row in artifact["rows"]] == ["alpha", "beta", "gamma"]
    assert [row["segment"] for row in artifact["rows"]] == ["alpha@1", "beta@1", "gamma@1"]
    assert artifact["omitted_missing_payload_authorization_count"] == 0


def test_paper_only_canary_runner_materializes_semantic_monitor_payloads_from_reference_price(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 2, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 2,
                    "rows": [
                        {"segment": "semantic_resolution_risk_monitor@1", "family": "semantic_resolution_risk_monitor", "horizon": 1},
                        {"segment": "semantic_title_rules_divergence_monitor@1", "family": "semantic_title_rules_divergence_monitor", "horizon": 1},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "candidate_evidence": [
                    {
                        "family": "semantic_resolution_risk_monitor",
                        "candidate_key": "v1|family=semantic_resolution_risk_monitor|market_id=m-sem-1|token_id=token-sem-1|trade_side=|hypothesis_id=sem-res:m-sem-1:token-sem-1",
                        "market_id": "m-sem-1",
                        "condition_id": "c-sem-1",
                        "token_id": "token-sem-1",
                        "trade_side": "",
                        "monitor_only": True,
                        "expected_value_diagnostics": {"price": 0.37, "price_source": "reference_price"},
                    },
                    {
                        "family": "semantic_title_rules_divergence_monitor",
                        "candidate_key": "v1|family=semantic_title_rules_divergence_monitor|market_id=m-sem-2|token_id=token-sem-2|trade_side=|hypothesis_id=sem-div:m-sem-2:token-sem-2",
                        "market_id": "m-sem-2",
                        "condition_id": "c-sem-2",
                        "token_id": "token-sem-2",
                        "trade_side": "",
                        "monitor_only": True,
                        "expected_value_diagnostics": {"price": 0.41, "price_source": "reference_price"},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 2
    assert artifact["selected_candidate_count"] == 2
    assert artifact["skipped_candidate_count"] == 0
    assert artifact["omitted_missing_payload_authorization_count"] == 0
    assert artifact["blockers"] == []
    assert [row["family"] for row in artifact["rows"]] == [
        "semantic_resolution_risk_monitor",
        "semantic_title_rules_divergence_monitor",
    ]
    assert [row["token_id"] for row in artifact["rows"]] == ["token-sem-1", "token-sem-2"]
    assert [row["side"] for row in artifact["rows"]] == ["buy", "buy"]
    assert [row["limit_price"] for row in artifact["rows"]] == [0.37, 0.41]
    assert all(row["payload_provenance"] == "monitor_only_reference_price_buy_side_paper_only" for row in artifact["rows"])
    assert all(row["paper_execution_authorized"] is False for row in artifact["rows"])
    assert all(row["live_execution_authorized"] is False for row in artifact["rows"])


def test_paper_only_canary_runner_excludes_previously_sampled_payload_candidates(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 3, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 3,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "candidate_key": "segment-alpha", "market_id": "segment-market", "horizon": 1, "rows": 100},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "paper-only-canary-execution-20260517T100000Z.json").write_text(
        json.dumps(
            {
                "rows": [
                    {"candidate_key": "v1|alpha|token-0|buy", "market_id": "m0", "token_id": "token-0", "side": "buy", "limit_price": 0.40},
                    {"candidate_key": "v1|alpha|token-1|buy", "market_id": "m1", "token_id": "token-1", "side": "buy", "limit_price": 0.41},
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": f"v1|alpha|token-{idx}|buy",
                        "market_id": f"m{idx}",
                        "condition_id": f"c{idx}",
                        "token_id": f"token-{idx}",
                        "trade_side": "buy",
                        "entry_price": 0.40 + idx / 100,
                        "executable_notional": 2.0,
                    }
                    for idx in range(5)
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 3
    assert artifact["excluded_reused_candidate_count"] == 2
    assert artifact["fresh_payload_candidate_reuse_guard_enabled"] is True
    assert [row["token_id"] for row in artifact["rows"]] == ["token-2", "token-3", "token-4"]
    assert "paper_canary_fresh_payload_candidates_missing" not in artifact["blockers"]



def test_paper_only_canary_runner_blocks_when_only_reused_payload_candidates_remain(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 2, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 2,
                    "rows": [{"segment": "alpha@1", "family": "alpha", "horizon": 1}],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    previous_rows = [
        {"candidate_key": f"v1|alpha|token-{idx}|buy", "market_id": f"m{idx}", "token_id": f"token-{idx}", "side": "buy", "limit_price": 0.40 + idx / 100}
        for idx in range(2)
    ]
    (tmp_path / "paper-only-canary-execution-20260517T100000Z.json").write_text(
        json.dumps({"rows": previous_rows}),
        encoding="utf-8",
    )
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": row["candidate_key"],
                        "market_id": row["market_id"],
                        "token_id": row["token_id"],
                        "trade_side": "buy",
                        "entry_price": row["limit_price"],
                        "executable_notional": 2.0,
                    }
                    for row in previous_rows
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 0
    assert artifact["selected_candidate_count"] == 0
    assert artifact["excluded_reused_candidate_count"] == 2
    assert "paper_canary_fresh_payload_candidates_missing" in artifact["blockers"]
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False



def test_paper_only_canary_runner_blocks_when_canary_authorization_package_not_ready(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": False,
                    "caps": {"max_candidate_count": 1, "max_notional_per_order_usd": 1.0},
                    "rows": [{"segment": "alpha@1", "family": "alpha", "horizon": 1}],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": "v1|alpha|token-0|buy",
                        "market_id": "m0",
                        "condition_id": "c0",
                        "token_id": "token-0",
                        "trade_side": "buy",
                        "entry_price": 0.40,
                        "executable_notional": 2.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 0
    assert "paper_canary_authorization_package_not_ready" in artifact["blockers"]
    assert artifact["canary_package_ready"] is False
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False



def test_paper_only_canary_runner_preserves_missing_authorization_rows_when_expansion_saturates_batch(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 3, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 3,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "horizon": 1, "rows": 100},
                        {"segment": "beta@1", "family": "beta", "horizon": 1, "rows": 100},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": f"v1|alpha|token-{idx}|buy",
                        "market_id": f"m{idx}",
                        "condition_id": f"c{idx}",
                        "token_id": f"token-{idx}",
                        "trade_side": "buy",
                        "entry_price": 0.40 + idx / 100,
                        "executable_notional": 2.0,
                    }
                    for idx in range(3)
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 3
    assert artifact["skipped_candidate_count"] == 0
    assert artifact["selected_candidate_count"] == 3
    assert artifact["omitted_missing_payload_authorization_count"] == 1
    assert artifact["blockers"] == []
    assert [row["segment"] for row in artifact["omitted_missing_payload_authorization_rows"]] == ["beta@1"]
    assert sorted(artifact["omitted_missing_payload_authorization_rows"][0]["missing_order_fields"]) == [
        "limit_price",
        "side",
        "token_id",
    ]
    assert artifact["omitted_missing_payload_authorization_rows"][0]["live_execution_authorized"] is False


def test_paper_only_canary_runner_caps_missing_payload_rows_after_partial_expansion(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 5, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 5,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "horizon": 1, "rows": 100},
                        {"segment": "beta@1", "family": "beta", "horizon": 1, "rows": 100},
                        {"segment": "gamma@1", "family": "gamma", "horizon": 1, "rows": 100},
                        {"segment": "delta@1", "family": "delta", "horizon": 1, "rows": 100},
                        {"segment": "epsilon@1", "family": "epsilon", "horizon": 1, "rows": 100},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-11.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": f"v1|alpha|token-{idx}|buy",
                        "market_id": f"m{idx}",
                        "condition_id": f"c{idx}",
                        "token_id": f"token-{idx}",
                        "trade_side": "buy",
                        "entry_price": 0.40 + idx / 100,
                        "executable_notional": 2.0,
                    }
                    for idx in range(3)
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert len(artifact["rows"]) + len(artifact["skipped_rows"]) == 5
    assert artifact["submitted_order_count"] == 0
    assert artifact["selected_candidate_count"] == 3
    assert artifact["skipped_candidate_count"] == 2
    assert artifact["omitted_missing_payload_authorization_count"] == 2
    assert [row["segment"] for row in artifact["skipped_rows"]] == ["beta@1", "gamma@1"]
    assert [row["segment"] for row in artifact["omitted_missing_payload_authorization_rows"]] == ["delta@1", "epsilon@1"]
    assert "paper_order_payload_missing_or_incomplete" in artifact["blockers"]


def test_paper_only_canary_runner_fails_closed_when_some_selected_payloads_are_skipped(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 2, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 2,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "horizon": 1},
                        {"segment": "beta@1", "family": "beta", "horizon": 1},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)
    (tmp_path / "cycle-10.json").write_text(
        json.dumps(
            {
                "monetization_candidate_distribution_rows": [
                    {
                        "family": "alpha",
                        "candidate_key": "v1|alpha|token-a|buy",
                        "market_id": "m1",
                        "condition_id": "c1",
                        "token_id": "token-a",
                        "trade_side": "buy",
                        "entry_price": 0.42,
                        "executable_notional": 4.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["submitted_order_count"] == 0
    assert artifact["selected_candidate_count"] == 1
    assert artifact["skipped_candidate_count"] == 1
    assert artifact["skipped_missing_payload_fields"] == ["limit_price", "side", "token_id"]
    assert "paper_order_payload_missing_or_incomplete" in artifact["blockers"]
    assert artifact["rows"][0]["token_id"] == "token-a"
    assert len(artifact["skipped_rows"]) == 1
    assert artifact["skipped_rows"][0]["family"] == "beta"
    assert artifact["skipped_rows"][0]["post_run_review_status"] == "blocked_before_paper_order_intent"


def test_paper_only_canary_runner_preserves_skipped_rows_when_all_payloads_missing(tmp_path) -> None:
    paper_module = _load_paper_module()

    class FakeSnapshotModule:
        @staticmethod
        def build_summary(_artifacts_dir):
            return {
                "single_venue_paper_only_canary_authorization_package": {
                    "paper_canary_authorization_package_ready": True,
                    "caps": {"max_candidate_count": 2, "max_notional_per_order_usd": 1.0},
                    "positive_expectation_candidate_count": 2,
                    "rows": [
                        {"segment": "alpha@1", "family": "alpha", "horizon": 1},
                        {"segment": "beta@1", "family": "beta", "horizon": 1},
                    ],
                }
            }

    setattr(paper_module, "_load_snapshot_module", lambda: FakeSnapshotModule)

    artifact = paper_module.build_artifact(artifacts_dir=tmp_path, explicit_authorization=True)

    assert artifact["selected_candidate_count"] == 0
    assert artifact["skipped_candidate_count"] == 2
    assert artifact["skipped_missing_payload_fields"] == ["limit_price", "side", "token_id"]
    assert artifact["rows"] == []
    assert len(artifact["skipped_rows"]) == 2
    assert all(row["post_run_review_status"] == "blocked_before_paper_order_intent" for row in artifact["skipped_rows"])
    assert artifact["submitted_order_count"] == 0


def test_paper_canary_evidence_counts_skipped_rows_toward_authorized_batch_coverage() -> None:
    module = _load_module()
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 2,
        "caps": {"max_candidate_count": 2},
    }
    run_artifact = {
        "explicit_user_paper_authorization_recorded": True,
        "live_submit_attempts": 0,
        "executions_submitted": 0,
        "rows": [
            {
                "candidate_key": "alpha",
                "segment": "alpha@1",
                "decision_timestamp_utc": "2026-05-17T09:30:00Z",
                "paper_order_intent": "simulate_paper_order",
                "token_id": "token-a",
                "side": "buy",
                "limit_price": 0.42,
                "notional_usd": 1.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        ],
        "skipped_rows": [
            {
                "candidate_key": "beta",
                "segment": "beta@1",
                "decision_timestamp_utc": "2026-05-17T09:30:00Z",
                "paper_order_intent": "blocked_missing_executable_order_fields",
                "token_id": None,
                "side": None,
                "limit_price": None,
                "notional_usd": 0.0,
                "missing_order_fields": ["token_id", "side", "limit_price"],
                "stop_condition_triggered": True,
                "post_run_review_status": "blocked_before_paper_order_intent",
            }
        ],
    }

    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_artifact=run_artifact,
    )

    assert evidence["row_count"] == 2
    assert "paper_canary_execution_row_count_below_authorized_plan" not in evidence["blockers"]
    assert "paper_order_payload_missing_or_incomplete" in evidence["blockers"]
    assert evidence["submitted_order_count"] == 0
    assert evidence["bounded_paper_canary_evidence_ready"] is False


def test_paper_canary_evidence_deduplicates_source_and_computed_blockers() -> None:
    module = _load_module()
    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 1,
        },
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "blockers": ["paper_order_payload_missing_or_incomplete"],
            "rows": [
                {
                    "candidate_key": "alpha",
                    "segment": "alpha@1",
                    "decision_timestamp_utc": "2026-05-17T09:30:00Z",
                    "paper_order_intent": "blocked_missing_executable_order_fields",
                    "token_id": None,
                    "side": None,
                    "limit_price": None,
                    "notional_usd": 0.0,
                    "stop_condition_triggered": True,
                    "post_run_review_status": "blocked_before_paper_order_intent",
                }
            ],
        },
    )

    assert evidence["blockers"].count("paper_order_payload_missing_or_incomplete") == 1


def test_paper_canary_execution_evidence_preserves_source_authorization_snapshot_when_current_plan_drifts() -> None:
    module = _load_module()
    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": False},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "canary_package_ready": True,
            "source_positive_expectation_candidate_count": 1,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": [
                {
                    "candidate_key": "alpha",
                    "segment": "alpha@1",
                    "decision_timestamp_utc": "2026-05-17T09:30:00Z",
                    "paper_order_intent": "simulate_paper_order",
                    "token_id": "token-a",
                    "side": "buy",
                    "limit_price": 0.42,
                    "notional_usd": 1.0,
                    "stop_condition_triggered": False,
                    "post_run_review_status": "paper_fill_simulated",
                }
            ],
        },
    )

    assert evidence["bounded_paper_canary_evidence_ready"] is True
    assert evidence["submitted_order_count"] == 1
    assert "paper_canary_authorization_package_not_ready" not in evidence["blockers"]



def test_paper_canary_execution_evidence_ready_with_complete_payload_but_lcb_fails_closed() -> None:
    module = _load_module()
    canary_package = {"paper_canary_authorization_package_ready": True}
    run_artifact = {
        "explicit_user_paper_authorization_recorded": True,
        "live_submit_attempts": 0,
        "executions_submitted": 0,
        "rows": [
            {
                "candidate_key": "v1|alpha|token-a|buy",
                "segment": "alpha@1",
                "decision_timestamp_utc": "2026-05-16T17:30:00Z",
                "paper_order_intent": "simulate_paper_order",
                "token_id": "token-a",
                "side": "buy",
                "limit_price": 0.42,
                "simulated_fill_price": 0.42,
                "simulated_slippage_bps": 0.0,
                "notional_usd": 1.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
                "runtime_policy_eligible": True,
                "runtime_policy_changed": True,
            }
        ],
    }

    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_artifact=run_artifact,
    )
    lcb = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert evidence["bounded_paper_canary_evidence_ready"] is True
    assert evidence["submitted_order_count"] == 1
    assert evidence["live_submit_attempts"] == 0
    assert evidence["executions_submitted"] == 0
    assert evidence["rows"][0]["paper_execution_authorized"] is False
    assert evidence["rows"][0]["live_execution_authorized"] is False
    assert evidence["rows"][0]["runtime_policy_eligible"] is False
    assert lcb["review_ready"] is False
    assert lcb["pnl_lcb_passed"] is False
    assert "paper_markout_window_missing" in lcb["blockers"]
    assert "paper_pnl_rows_missing" in lcb["blockers"]
    assert lcb["trading_ready"] is False



def _paper_lcb_ready_evidence(module, pnls: list[float], *, capacity_p10: float = 10.0, notional: float = 1.0) -> dict[str, object]:
    rows = []
    for idx, pnl in enumerate(pnls):
        rows.append(
            {
                "candidate_key": f"v1|alpha|token-{idx}|buy",
                "segment": "alpha@1",
                "decision_timestamp_utc": "2026-05-16T17:30:00Z",
                "paper_order_intent": "simulate_paper_order",
                "token_id": f"token-{idx}",
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "simulated_slippage_bps": 0.0,
                "notional_usd": notional,
                "paper_pnl_usd": pnl,
                "markout_price": 0.5 + pnl / 2.0,
                "markout_window_seconds": 300,
                "capacity_notional_p10": capacity_p10,
                "max_safe_order_size": capacity_p10,
                "capacity_divergence_bps": 0.0,
                "expected_limit_price": 0.5,
                "shadow_expected_fill_price": 0.5,
                "paper_simulated_fill_price": 0.5,
                "live_observed_fill_price": None,
                "spread_at_decision_bps": 20.0,
                "spread_at_submit_bps": 20.0,
                "quote_age_seconds": 5.0,
                "slippage_delta_bps": 0.0,
                "adverse_selection_delta_bps": 0.0,
                "rejection_reason": None,
                "cancel_replace_status": "not_applicable_paper_only",
                "post_trade_markout_price": 0.5 + pnl / 2.0,
                "live_vs_shadow_mode": "paper_only_pre_live",
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )
    return module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": rows,
        },
    )


def test_paper_pnl_lcb_review_blocks_one_lucky_outlier() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [-0.10, -0.05, -0.02, 0.01, 0.50])

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["review_ready"] is True
    assert package["row_count"] == 5
    assert package["mean_paper_pnl"] > 0
    assert package["median_paper_pnl"] < 0
    assert package["lower_confidence_bound"] < 0
    assert package["pnl_lcb_passed"] is False
    assert "paper_pnl_median_negative" in package["blockers"]
    assert "paper_pnl_lcb_negative" in package["blockers"]
    assert "paper_pnl_outlier_dependency_detected" in package["blockers"]
    assert package["trading_ready"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_paper_pnl_lcb_review_can_pass_only_with_complete_conservative_evidence() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["review_ready"] is True
    assert package["pnl_lcb_passed"] is True
    assert package["paper_pnl_sample_count"] == package["row_count"] == 5
    assert package["mean_paper_pnl"] > 0
    assert package["median_paper_pnl"] >= 0
    assert package["lower_confidence_bound"] >= 0
    assert package["max_drawdown_proxy"] <= package["max_drawdown_allowed_usd"]
    assert package["capacity_divergence_review_passed"] is True
    assert package["blockers"] == []
    assert package["trading_ready"] is False
    assert package["required_next_action"] == "prepare_tiny_live_manifest_and_separate_funding_approval_without_runtime_authorization"


def test_paper_pnl_lcb_review_preserves_zero_capacity_as_blocker() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(
        module,
        [0.04, 0.05, 0.06, 0.05, 0.07],
        capacity_p10=10.0,
        notional=1.0,
    )
    rows = evidence["rows"]
    assert isinstance(rows, list)
    for row in rows:
        assert isinstance(row, dict)
        row["capacity_notional_p10"] = 0.0
        row["max_safe_order_size"] = 10.0
        row["capacity_divergence_bps"] = 0.0

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["review_ready"] is True
    assert package["mean_paper_pnl"] > 0
    assert package["lower_confidence_bound"] >= 0
    assert package["capacity_ready_count"] == 0
    assert package["capacity_p10_supports_intended_size"] is False
    assert package["capacity_divergence_review_passed"] is False
    assert "capacity_p10_below_intended_size" in package["blockers"]
    assert "drawdown_capacity_divergence_review_missing" in package["blockers"]
    assert package["pnl_lcb_passed"] is False
    assert package["trading_ready"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_money_extraction_blocker_plan_prioritizes_paper_lcb_and_secondary_market_repairs() -> None:
    module = _load_module()

    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={
            "next_blocker_id": "paper_pnl_lcb_review_missing",
            "required_next_action": "collect_markout_and_drawdown_capacity_evidence_before_lcb_pass",
            "trading_ready": False,
        },
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 5,
            "markout_ready_count": 5,
            "capacity_ready_count": 5,
            "mean_paper_pnl": 0.07924528,
            "median_paper_pnl": 0.0,
            "lower_confidence_bound": -0.07607547,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_outlier_dependency_detected"],
        },
        broad_same_venue_reprobe={
            "candidate_count": 10,
            "fresh_quote_candidate_count": 10,
            "fill_capacity_ready_count": 10,
            "fair_value_available_count": 0,
            "after_cost_edge_available_count": 0,
            "positive_after_cost_edge_count": 0,
            "fair_value_unavailable_reason_counts": {"no_accepted_forecast_scorecard_segments": 10},
            "fill_realism_blocker_counts": {"missing_requested_notional": 10, "wide_spread": 5},
        },
        cross_venue_outcome_arbitrage={
            "candidate_pair_count": 3388,
            "exact_pair_count": 0,
            "fee_provenance_ready": False,
            "fee_state_counts": {"fallback_fee": 60},
            "non_exact_reason_counts": {
                "missing_expiry": 60,
                "missing_settlement_source": 60,
                "missing_target_price": 60,
                "missing_underlying": 60,
                "side_polarity_mismatch": 30,
            },
        },
        cross_venue_ev={
            "ev_available_count": 0,
            "positive_after_cost_count": 0,
            "fee_state_counts": {"fallback_fee": 60},
        },
        tiny_live_prep_manifest_package={
            "operator_review_manifest_ready": False,
            "ready_for_live_submit": False,
            "live_vs_shadow_divergence_ready_count": 0,
            "blockers": [
                "paper_pnl_lcb_drawdown_capacity_divergence_review_missing",
                "live_vs_shadow_divergence_telemetry_missing",
            ],
        },
        capital_prefunding_readiness_package={
            "ready_to_load_funds": False,
            "capital_deposit_recommended": False,
            "max_recommended_funding_usd": 0.0,
            "blockers": [
                "paper_pnl_lcb_drawdown_capacity_divergence_review_missing",
                "tiny_live_prep_manifest_missing",
            ],
        },
    )

    assert plan["primary_blocker_id"] == "paper_pnl_lcb_review_missing"
    assert plan["required_next_action"] == "collect_fresh_paper_samples_until_lcb_passes"
    assert plan["trading_ready"] is False
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["ready_to_load_funds"] is False
    assert plan["ready_for_live_submit"] is False
    assert plan["runtime_policy_eligible"] is False
    assert plan["tracks"][0]["id"] == "paper_pnl_lcb"
    assert plan["tracks"][0]["status"] == "blocked"
    assert plan["tracks"][0]["blockers"] == [
        "paper_pnl_lcb_negative",
        "paper_pnl_outlier_dependency_detected",
    ]
    tracks = {track["id"]: track for track in plan["tracks"]}
    assert tracks["same_venue_reprobe"]["status"] == "blocked"
    assert tracks["same_venue_reprobe"]["next_action"] == "repair_reprobe_requested_notional_and_strict_fv_linkage"
    assert tracks["cross_venue_locked_arbitrage"]["status"] == "blocked"
    assert tracks["cross_venue_locked_arbitrage"]["next_action"] == "repair_contract_exactness_side_polarity_and_fee_provenance"
    assert tracks["tiny_live_prep"]["status"] == "blocked"
    assert tracks["funding_and_live_submit"]["status"] == "blocked"


def test_money_extraction_blocker_plan_uses_fresh_sample_diagnostics_when_candidate_pool_blocks_next_batch() -> None:
    module = _load_module()

    plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_review_missing", "trading_ready": False},
        paper_pnl_lcb_review_package={
            "review_ready": True,
            "pnl_lcb_passed": False,
            "paper_pnl_sample_count": 5,
            "markout_ready_count": 5,
            "capacity_ready_count": 5,
            "mean_paper_pnl": 0.07924528,
            "median_paper_pnl": 0.0,
            "lower_confidence_bound": -0.07607547,
            "blockers": ["paper_pnl_lcb_negative", "paper_pnl_outlier_dependency_detected"],
        },
        fresh_paper_sample_expansion_diagnostics={
            "status": "blocked_current_paper_canary_pool_below_lcb_minimum",
            "required_next_action": "expand_positive_expectation_candidate_pool_offline_before_next_paper_batch",
            "current_positive_expectation_candidate_count": 3,
            "minimum_positive_expectation_candidate_count": 5,
            "blockers": [
                "paper_pnl_lcb_negative",
                "paper_pnl_outlier_dependency_detected",
                "current_paper_canary_candidate_pool_below_lcb_minimum",
            ],
        },
        broad_same_venue_reprobe={"candidate_count": 10, "positive_after_cost_edge_count": 0},
        cross_venue_outcome_arbitrage={"candidate_pair_count": 3388, "exact_pair_count": 0},
        cross_venue_ev={"ev_available_count": 0, "positive_after_cost_count": 0},
        tiny_live_prep_manifest_package={"operator_review_manifest_ready": False, "ready_for_live_submit": False},
        capital_prefunding_readiness_package={"ready_to_load_funds": False, "capital_deposit_recommended": False},
    )

    assert plan["primary_blocker_id"] == "paper_pnl_lcb_review_missing"
    assert plan["required_next_action"] == "expand_positive_expectation_candidate_pool_offline_before_next_paper_batch"
    paper_track = plan["tracks"][0]
    assert paper_track["id"] == "paper_pnl_lcb"
    assert paper_track["evidence"]["fresh_sample_expansion_status"] == "blocked_current_paper_canary_pool_below_lcb_minimum"
    assert paper_track["evidence"]["current_positive_expectation_candidate_count"] == 3
    assert paper_track["evidence"]["minimum_positive_expectation_candidate_count"] == 5
    assert paper_track["blockers"] == [
        "paper_pnl_lcb_negative",
        "paper_pnl_outlier_dependency_detected",
        "current_paper_canary_candidate_pool_below_lcb_minimum",
    ]
    assert plan["paper_execution_authorized"] is False
    assert plan["live_execution_authorized"] is False
    assert plan["ready_to_load_funds"] is False
    assert plan["ready_for_live_submit"] is False
    assert plan["runtime_policy_eligible"] is False
    assert plan["runtime_policy_changed"] is False
    assert plan["trading_ready"] is False


def test_paper_execution_evidence_derives_markout_from_later_cycle_reference_prices() -> None:
    module = _load_module()
    decision_ts = "2026-05-17T10:17:17Z"
    decision_epoch = 1779013037
    rows = []
    cycle_rows = []
    for idx, pnl in enumerate([0.04, 0.05, 0.06, 0.05, 0.07]):
        token = f"token-{idx}"
        rows.append(
            {
                "candidate_key": f"v1|alpha|{token}|buy",
                "segment": "alpha@1",
                "market_id": f"m{idx}",
                "decision_timestamp_utc": decision_ts,
                "paper_order_intent": "simulate_paper_order",
                "token_id": token,
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "notional_usd": 1.0,
                "capacity_notional_p10": 10.0,
                "max_safe_order_size": 10.0,
                "capacity_divergence_bps": 0.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )
        cycle_rows.append(
            {
                "market_id": f"m{idx}",
                "token_id": token,
                "trade_side": "buy",
                "reference_price": 0.5 + pnl / 2.0,
            }
        )

    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": rows,
        },
        markout_cycle_payload={"cycle_id": decision_epoch + 300, "monetization_candidate_distribution_rows": cycle_rows},
    )
    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert evidence["rows"][0]["markout_source"] == "later_cycle_reference_price"
    assert evidence["rows"][0]["markout_window_seconds"] == 300.0
    assert package["pnl_lcb_passed"] is True
    assert package["markout_ready_count"] == 5
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False


def test_paper_execution_evidence_derives_capacity_from_later_cycle_rows() -> None:
    module = _load_module()
    decision_ts = "2026-05-17T10:17:17Z"
    decision_epoch = 1779013037
    rows = []
    cycle_rows = []
    for idx in range(5):
        asset_id = f"asset-capacity-{idx}"
        rows.append(
            {
                "candidate_key": f"v1|alpha|{asset_id}|buy",
                "segment": "alpha@1",
                "market_id": f"m{idx}",
                "decision_timestamp_utc": decision_ts,
                "paper_order_intent": "simulate_paper_order",
                "token_id": asset_id,
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "notional_usd": 1.0,
                "capacity_notional_p10": None,
                "max_safe_order_size": None,
                "capacity_divergence_bps": None,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )
        cycle_rows.append(
            {
                "market_id": f"m{idx}",
                "token_id": asset_id,
                "trade_side": "buy",
                "reference_price": 0.55,
                "capacity_notional_p10": 10.0,
                "max_safe_order_size": 12.0,
                "capacity_divergence_bps": 0.0,
            }
        )

    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": rows,
        },
        markout_cycle_payload={"cycle_id": decision_epoch + 300, "monetization_candidate_distribution_rows": cycle_rows},
    )
    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)
    diagnostics = module._build_fresh_paper_sample_expansion_diagnostics(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True, "paper_canary_plan_ready_count": 5},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "submitted_order_count": 5,
            "blockers": [],
        },
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=package,
    )

    assert evidence["rows"][0]["capacity_notional_p10"] == 10.0
    assert evidence["rows"][0]["max_safe_order_size"] == 12.0
    assert evidence["rows"][0]["capacity_divergence_bps"] == 0.0
    assert diagnostics["paper_rows_missing_capacity_count"] == 0
    assert diagnostics["paper_rows_missing_capacity_fields"] == []
    assert diagnostics["ready_to_load_funds"] is False
    assert diagnostics["ready_for_live_submit"] is False


def _write_paper_and_reprobe_artifacts(
    tmp_path: Path,
    *,
    paper_name: str,
    reprobe_name: str,
    start_idx: int,
    pnls: list[float],
) -> None:
    paper_rows = []
    markout_rows = []
    for offset, pnl in enumerate(pnls):
        idx = start_idx + offset
        asset_id = f"asset-history-{idx}"
        paper_rows.append(
            {
                "candidate_key": f"paper-history-{idx}",
                "segment": f"semantic@{idx}",
                "market_id": f"history-market-{idx}",
                "condition_id": f"history-condition-{idx}",
                "decision_timestamp_utc": "2026-05-17T16:56:23Z",
                "paper_order_intent": "simulate_paper_order",
                "token_id": asset_id,
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "notional_usd": 1.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )
        markout_rows.append(
            {
                "market_id": f"history-market-{idx}",
                "token_id": asset_id,
                "trade_side": "buy",
                "reference_price": 0.5 + pnl / 2.0,
                "capacity_notional_p10": 10.0,
                "max_safe_order_size": 10.0,
                "capacity_divergence_bps": 0.0,
            }
        )
    (tmp_path / paper_name).write_text(
        json.dumps(
            {
                "explicit_user_paper_authorization_recorded": True,
                "canary_package_ready": True,
                "source_positive_expectation_candidate_count": 5,
                "live_submit_attempts": 0,
                "executions_submitted": 0,
                "rows": paper_rows,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / reprobe_name).write_text(
        json.dumps(
            {
                "schema_version": "paper_markout_reprobe_v1",
                "source_artifact": paper_name,
                "cycle_id": 1779039500 + start_idx,
                "monetization_candidate_distribution_rows": markout_rows,
            }
        ),
        encoding="utf-8",
    )


def test_paper_history_lcb_rollup_surfaces_persistent_negative_fresh_samples(tmp_path) -> None:
    module = _load_module()
    (tmp_path / "cycle-1779038787.json").write_text(
        json.dumps({"cycle_id": 1779038787, "monetization_candidate_distribution_rows": []}),
        encoding="utf-8",
    )
    _write_paper_and_reprobe_artifacts(
        tmp_path,
        paper_name="paper-only-canary-execution-20260517T165623Z.json",
        reprobe_name="paper-markout-reprobe-1779039709.json",
        start_idx=0,
        pnls=[-0.02, -0.03, -0.01, -0.04, -0.02],
    )
    _write_paper_and_reprobe_artifacts(
        tmp_path,
        paper_name="paper-only-canary-execution-20260517T175533Z.json",
        reprobe_name="paper-markout-reprobe-1779040557.json",
        start_idx=5,
        pnls=[-0.05, -0.06, -0.03, -0.04, -0.02],
    )

    summary = module.build_summary(tmp_path)
    history = summary["paper_pnl_lcb_history_review_package"]
    diagnostics = summary["fresh_paper_sample_expansion_diagnostics"]
    burndown = module._build_trading_readiness_blocker_burndown(
        strict_fv_gate={
            "ready": True,
            "accepted_segment_count": 5,
            "shadow_acceptance_frontier_count": 5,
            "strict_fv_ready_count": 5,
            "fair_value_available_count": 5,
            "after_cost_edge_available_count": 5,
            "positive_after_cost_edge_count": 5,
        },
        manual_paper_review_authorization_boundary={"manual_review_boundary_ready_count": 5, "paper_authorized_count": 0},
        positive_after_cost_edge_verification_report={"positive_after_cost_edge_verified_count": 5},
        strict_fv_promotion_candidate_verification={
            "promotion_candidate_count": 5,
            "accepted_scorecard_materialized_count": 5,
        },
        paper_only_canary_authorization_package={"paper_canary_plan_ready_count": 5},
        paper_canary_execution_evidence_package=summary["paper_canary_execution_evidence_package"],
        paper_pnl_lcb_review_package=history,
    )
    blocker_plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown=burndown,
        paper_pnl_lcb_review_package=history,
        fresh_paper_sample_expansion_diagnostics=diagnostics,
        fresh_payload_candidate_expansion_plan={},
        broad_same_venue_reprobe={},
        cross_venue_outcome_arbitrage={},
        cross_venue_ev={},
        tiny_live_prep_manifest_package={},
        capital_prefunding_readiness_package={},
    )

    assert history["review_ready"] is True
    assert history["paper_pnl_sample_count"] == 10
    assert history["eligible_paper_artifact_count"] == 2
    assert history["pnl_lcb_passed"] is False
    assert history["mean_paper_pnl"] < 0
    assert "paper_pnl_lcb_persistent_negative_across_fresh_samples" in history["blockers"]
    assert history["required_next_action"] == "repair_candidate_quality_before_more_paper_sampling"
    assert blocker_plan["primary_blocker_id"] == "paper_pnl_lcb_persistent_negative_across_fresh_samples"
    assert blocker_plan["required_next_action"] == "repair_candidate_quality_before_more_paper_sampling"
    assert blocker_plan["ready_to_load_funds"] is False
    assert blocker_plan["live_execution_authorized"] is False


def test_paper_candidate_quality_repair_plan_surfaces_negative_segments_after_persistent_lcb_failure(tmp_path) -> None:
    module = _load_module()
    (tmp_path / "cycle-1779038787.json").write_text(
        json.dumps({"cycle_id": 1779038787, "monetization_candidate_distribution_rows": []}),
        encoding="utf-8",
    )
    _write_paper_and_reprobe_artifacts(
        tmp_path,
        paper_name="paper-only-canary-execution-20260517T165623Z.json",
        reprobe_name="paper-markout-reprobe-1779039709.json",
        start_idx=0,
        pnls=[-0.02, -0.03, -0.01, -0.04, -0.02],
    )
    _write_paper_and_reprobe_artifacts(
        tmp_path,
        paper_name="paper-only-canary-execution-20260517T175533Z.json",
        reprobe_name="paper-markout-reprobe-1779040557.json",
        start_idx=5,
        pnls=[-0.05, -0.06, -0.03, -0.04, -0.02],
    )

    summary = module.build_summary(tmp_path)
    repair_plan = summary["paper_candidate_quality_repair_plan"]
    blocker_plan = summary["money_extraction_blocker_plan"]

    assert repair_plan["schema_version"] == "paper_candidate_quality_repair_plan_v1"
    assert repair_plan["status"] == "blocked_persistent_negative_paper_pnl_requires_candidate_quality_repair"
    assert repair_plan["required_next_action"] == "repair_or_disable_negative_candidate_segments_before_more_paper_sampling"
    assert repair_plan["candidate_quality_repair_required"] is True
    assert repair_plan["paper_pnl_sample_count"] == 10
    assert repair_plan["negative_segment_count"] == 10
    assert repair_plan["positive_segment_count"] == 0
    assert repair_plan["worst_segment"] == "semantic@6"
    assert repair_plan["segment_repair_rows"][0]["required_repair"] == "disable_or_recalibrate_segment_before_more_paper"
    assert "all_paper_segments_non_positive" in repair_plan["blockers"]
    assert repair_plan["paper_execution_authorized"] is False
    assert repair_plan["live_execution_authorized"] is False
    assert repair_plan["ready_to_load_funds"] is False
    assert blocker_plan["tracks"][0]["evidence"]["candidate_quality_repair_status"] == repair_plan["status"]
    assert blocker_plan["required_next_action"] == "repair_or_disable_negative_candidate_segments_before_more_paper_sampling"


def test_money_extraction_plan_does_not_route_nonpersistent_pnl_failures_to_candidate_quality_repair() -> None:
    module = _load_module()
    paper_review = {
        "review_ready": True,
        "pnl_lcb_passed": False,
        "paper_pnl_sample_count": 5,
        "markout_ready_count": 5,
        "capacity_ready_count": 5,
        "mean_paper_pnl": -0.01,
        "median_paper_pnl": -0.01,
        "lower_confidence_bound": -0.02,
        "blockers": ["paper_pnl_mean_nonpositive", "paper_pnl_lcb_negative"],
        "segment_reviews": [
            {
                "segment": "alpha@1",
                "row_count": 5,
                "unique_candidate_count": 5,
                "unique_market_count": 5,
                "mean_paper_pnl": -0.01,
                "median_paper_pnl": -0.01,
                "lower_confidence_bound": -0.02,
                "pnl_lcb_passed": False,
            }
        ],
    }
    candidate_quality_plan = module._build_paper_candidate_quality_repair_plan(paper_review)

    blocker_plan = module._build_money_extraction_blocker_plan(
        trading_readiness_blocker_burndown={"next_blocker_id": "paper_pnl_lcb_negative"},
        paper_pnl_lcb_review_package=paper_review,
        fresh_paper_sample_expansion_diagnostics={
            "status": "blocked_paper_pnl_lcb_requires_fresh_samples",
            "required_next_action": "collect_additional_fresh_paper_samples_until_lcb_passes",
        },
        fresh_payload_candidate_expansion_plan={"status": "ready_for_fresh_payload_candidate_review"},
        paper_candidate_quality_repair_plan=candidate_quality_plan,
        broad_same_venue_reprobe={},
        cross_venue_outcome_arbitrage={},
        cross_venue_ev={},
        tiny_live_prep_manifest_package={},
        capital_prefunding_readiness_package={},
    )

    assert candidate_quality_plan["candidate_quality_repair_required"] is False
    assert blocker_plan["required_next_action"] == "collect_additional_fresh_paper_samples_until_lcb_passes"


def test_paper_markout_reprobe_builds_conservative_public_clob_rows() -> None:
    module = _load_markout_module()
    paper_rows = [
        {
            "candidate_key": "paper-a",
            "segment": "semantic@1",
            "market_id": "m1",
            "condition_id": "c1",
            "decision_timestamp_utc": "2026-05-17T16:56:23Z",
            "token_id": "asset-a",
            "side": "buy",
            "limit_price": 0.40,
            "simulated_fill_price": 0.40,
            "notional_usd": 1.0,
        }
    ]
    books = {
        "asset-a": {
            "timestamp": "1779039500000",
            "bids": [{"price": "0.37", "size": "2"}, {"price": "0.36", "size": "100"}],
            "asks": [{"price": "0.41", "size": "3"}, {"price": "0.42", "size": "100"}],
        }
    }

    artifact = module.build_markout_reprobe_artifact(
        paper_rows=paper_rows,
        books_by_token_id=books,
        collected_at_epoch_seconds=1779039500,
        source_artifact="paper-only-canary-execution-test.json",
    )

    assert artifact["schema_version"] == "paper_markout_reprobe_v1"
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["runtime_policy_eligible"] is False
    assert artifact["trading_ready"] is False
    assert artifact["row_count"] == 1
    row = artifact["monetization_candidate_distribution_rows"][0]
    assert row["reference_price"] == 0.37
    assert row["markout_price_source"] == "public_clob_best_bid_conservative_exit"
    assert row["capacity_notional_p10"] == 0.74
    assert row["max_safe_order_size"] == 0.74
    assert row["capacity_source"] == "public_clob_top_of_book_notional"
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False


def test_build_summary_uses_targeted_paper_markout_reprobe_artifact(tmp_path) -> None:
    module = _load_module()
    decision_ts = "2026-05-17T16:56:23Z"
    paper_rows = []
    markout_rows = []
    for idx, pnl in enumerate([0.04, 0.05, 0.06, 0.05, 0.07]):
        asset_id = f"asset-markout-{idx}"
        paper_rows.append(
            {
                "candidate_key": f"paper-{idx}",
                "segment": f"semantic@{idx}",
                "market_id": f"m{idx}",
                "condition_id": f"c{idx}",
                "decision_timestamp_utc": decision_ts,
                "paper_order_intent": "simulate_paper_order",
                "token_id": asset_id,
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "notional_usd": 1.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )
        markout_rows.append(
            {
                "market_id": f"m{idx}",
                "token_id": asset_id,
                "trade_side": "buy",
                "reference_price": 0.5 + pnl / 2.0,
                "capacity_notional_p10": 10.0,
                "max_safe_order_size": 10.0,
                "capacity_divergence_bps": 0.0,
            }
        )
    (tmp_path / "paper-only-canary-execution-20260517T165623Z.json").write_text(
        json.dumps(
            {
                "explicit_user_paper_authorization_recorded": True,
                "canary_package_ready": True,
                "source_positive_expectation_candidate_count": 5,
                "live_submit_attempts": 0,
                "executions_submitted": 0,
                "rows": paper_rows,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "cycle-1779038787.json").write_text(
        json.dumps({"cycle_id": 1779038787, "monetization_candidate_distribution_rows": []}),
        encoding="utf-8",
    )
    (tmp_path / "paper-markout-reprobe-1779039500.json").write_text(
        json.dumps(
            {
                "schema_version": "paper_markout_reprobe_v1",
                "cycle_id": 1779039500,
                "monetization_candidate_distribution_rows": markout_rows,
            }
        ),
        encoding="utf-8",
    )

    summary = module.build_summary(tmp_path)
    evidence = summary["paper_canary_execution_evidence_package"]
    review = summary["paper_pnl_lcb_review_package"]

    assert summary["latest_artifacts"]["paper_markout_reprobe"] == "paper-markout-reprobe-1779039500.json"
    assert evidence["rows"][0]["markout_source"] == "later_cycle_reference_price"
    assert evidence["rows"][0]["capacity_notional_p10"] == 10.0
    assert review["review_ready"] is True
    assert review["markout_ready_count"] == 5
    assert review["capacity_ready_count"] == 5
    assert summary["money_extraction_blocker_plan"]["live_execution_authorized"] is False
    assert summary["money_extraction_blocker_plan"]["ready_to_load_funds"] is False


def test_paper_execution_evidence_rejects_same_or_prior_cycle_markout_prices() -> None:
    module = _load_module()
    rows = [
        {
            "candidate_key": "v1|alpha|token-0|buy",
            "segment": "alpha@1",
            "market_id": "m0",
            "decision_timestamp_utc": "2026-05-17T10:17:17Z",
            "paper_order_intent": "simulate_paper_order",
            "token_id": "token-0",
            "side": "buy",
            "limit_price": 0.5,
            "simulated_fill_price": 0.5,
            "notional_usd": 1.0,
            "capacity_notional_p10": 10.0,
            "max_safe_order_size": 10.0,
            "capacity_divergence_bps": 0.0,
            "stop_condition_triggered": False,
            "post_run_review_status": "paper_fill_simulated",
        }
    ]

    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": rows,
        },
        markout_cycle_payload={
            "cycle_id": 1779013037,
            "monetization_candidate_distribution_rows": [
                {"market_id": "m0", "token_id": "token-0", "trade_side": "buy", "reference_price": 0.9}
            ],
        },
    )
    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert evidence["rows"][0].get("markout_source") is None
    assert evidence["rows"][0].get("markout_price") is None
    assert package["pnl_lcb_passed"] is False
    assert "paper_markout_window_missing" in package["blockers"]




def test_paper_pnl_lcb_rejects_asserted_pnl_without_valid_markout_derivation() -> None:
    module = _load_module()
    rows = []
    for idx in range(5):
        rows.append(
            {
                "candidate_key": f"v1|alpha|token-asserted-{idx}|buy",
                "segment": "alpha@1",
                "decision_timestamp_utc": "2026-05-16T17:30:00Z",
                "paper_order_intent": "simulate_paper_order",
                "token_id": f"token-asserted-{idx}",
                "side": "buy",
                "limit_price": 0.5,
                "simulated_fill_price": 0.5,
                "simulated_slippage_bps": 0.0,
                "notional_usd": 1.0,
                "paper_pnl_usd": 10.0,
                "markout_window_seconds": 300,
                "capacity_notional_p10": 10.0,
                "max_safe_order_size": 10.0,
                "capacity_divergence_bps": 0.0,
                "stop_condition_triggered": False,
                "post_run_review_status": "paper_fill_simulated",
            }
        )
    evidence = module._build_paper_canary_execution_evidence_package(
        paper_only_canary_authorization_package={"paper_canary_authorization_package_ready": True},
        paper_canary_execution_artifact={
            "explicit_user_paper_authorization_recorded": True,
            "live_submit_attempts": 0,
            "executions_submitted": 0,
            "rows": rows,
        },
    )

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["pnl_lcb_passed"] is False
    assert package["row_count"] == 0
    assert "paper_markout_window_missing" in package["blockers"]
    assert "paper_pnl_rows_missing" in package["blockers"]


def test_paper_pnl_lcb_rejects_nonpositive_markout_window() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    for row in evidence["rows"]:
        row["markout_window_seconds"] = 0

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["pnl_lcb_passed"] is False
    assert package["markout_ready_count"] == 0
    assert "paper_markout_window_missing" in package["blockers"]






def test_paper_pnl_lcb_requires_capacity_p10_not_just_divergence_flag() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=0.50, notional=1.0)
    for row in evidence["rows"]:
        row["capacity_divergence_bps"] = 0.0

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["pnl_lcb_passed"] is False
    assert package["capacity_ready_count"] == 0
    assert package["capacity_p10_supports_intended_size"] is False
    assert "capacity_p10_below_intended_size" in package["blockers"]
    assert "drawdown_capacity_divergence_review_missing" in package["blockers"]


def test_paper_pnl_lcb_blocks_one_candidate_or_market_dominating_positive_lcb() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    for idx, row in enumerate(evidence["rows"]):
        row["candidate_key"] = "dominant-candidate"
        row["market_id"] = "dominant-market"
        row["decision_timestamp_utc"] = f"2026-05-16T17:3{idx}:00Z"

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["review_ready"] is True
    assert package["pnl_lcb_passed"] is False
    assert package["unique_candidate_count"] == 1
    assert package["unique_market_count"] == 1
    assert "paper_pnl_one_candidate_domination" in package["blockers"]
    assert "paper_pnl_one_market_domination" in package["blockers"]
    assert package["segment_reviews"][0]["segment"] == "alpha@1"
    assert package["segment_reviews"][0]["pnl_lcb_passed"] is False



def test_paper_pnl_lcb_blocks_high_candidate_or_market_concentration_before_tiny_live() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    for idx, row in enumerate(evidence["rows"]):
        if idx < 4:
            row["candidate_key"] = "dominant-candidate"
            row["market_id"] = "dominant-market"
        else:
            row["candidate_key"] = "minor-candidate"
            row["market_id"] = "minor-market"

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["review_ready"] is True
    assert package["pnl_lcb_passed"] is False
    assert package["top_candidate_sample_share"] == 0.8
    assert package["top_market_sample_share"] == 0.8
    assert package["max_allowed_sample_concentration_share"] == 0.6
    assert package["candidate_concentration_detected"] is True
    assert package["market_concentration_detected"] is True
    assert "paper_pnl_candidate_concentration_too_high" in package["blockers"]
    assert "paper_pnl_market_concentration_too_high" in package["blockers"]

def test_tiny_live_prep_manifest_fails_closed_without_operator_marker_and_invalid_size() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 5,
            "positive_expectation_candidate_count": 5,
            "minimum_positive_expectation_candidate_count": 2,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=False,
        intended_order_size_usd=float("nan"),
    )

    assert package["operator_review_manifest_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["intended_order_size_usd"] is None
    assert package["blockers"] == [
        "explicit_operator_review_approval_marker_missing",
        "intended_order_size_invalid",
    ]
    assert package["candidates"][0]["paper_execution_authorized"] is False
    assert package["candidates"][0]["live_execution_authorized"] is False
    assert package["stop_conditions"] == [
        "unexpected_submit_count_nonzero",
        "live_vs_shadow_divergence_detected",
        "quote_or_book_evidence_stale",
        "capacity_p10_below_intended_size",
        "kill_switch_or_runtime_guard_trip",
    ]




def test_tiny_live_prep_manifest_requires_full_live_vs_shadow_divergence_schema() -> None:
    module = _load_module()
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 5,
        "positive_expectation_candidate_count": 5,
        "minimum_positive_expectation_candidate_count": 2,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
    }
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=3.0)
    for row in evidence["rows"]:
        row.pop("shadow_expected_fill_price", None)
        row["capacity_divergence_bps"] = 0.0
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )

    assert package["operator_review_manifest_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert "live_vs_shadow_divergence_telemetry_missing" in package["blockers"]
    assert package["live_vs_shadow_divergence_ready_count"] == 0
    assert package["candidates"][0]["live_vs_shadow_divergence_ready"] is False
    assert "shadow_expected_fill_price" in package["candidates"][0]["missing_live_vs_shadow_fields"]

def test_tiny_live_prep_manifest_operator_ready_but_never_live_submit_ready() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=3.0)
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 5,
            "positive_expectation_candidate_count": 5,
            "minimum_positive_expectation_candidate_count": 2,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )

    assert package["operator_review_manifest_ready"] is True
    assert package["ready_for_live_submit"] is False
    assert package["readiness_signal_is_authorization"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["blockers"] == []
    assert package["approval_contract"] == {
        "operator_review_marker_is_not_live_submit_approval": True,
        "requires_separate_user_funding_approval": True,
        "requires_separate_live_submit_approval": True,
        "credentials_or_signer_changes_allowed": False,
        "runtime_policy_change_allowed": False,
    }
    assert len(package["candidates"]) == 1
    assert package["candidates"][0]["intended_order_size_usd"] == 1.0




def test_tiny_live_prep_manifest_blocks_stale_quote_even_with_complete_telemetry() -> None:
    module = _load_module()
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 5,
        "positive_expectation_candidate_count": 5,
        "minimum_positive_expectation_candidate_count": 2,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
    }
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=3.0)
    for row in evidence["rows"]:
        row["quote_age_seconds"] = 301.0
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )

    assert package["operator_review_manifest_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert package["max_quote_age_seconds"] == 300.0
    assert package["live_vs_shadow_divergence_ready_count"] == 0
    assert "quote_or_book_evidence_stale" in package["blockers"]
    assert "quote_age_seconds" in package["candidates"][0]["stale_live_vs_shadow_fields"]
    assert package["candidates"][0]["live_vs_shadow_divergence_ready"] is False


def test_tiny_live_prep_manifest_blocks_future_quote_age_even_with_complete_telemetry() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=3.0)
    for row in evidence["rows"]:
        row["quote_age_seconds"] = -1.0
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 5,
            "positive_expectation_candidate_count": 5,
            "minimum_positive_expectation_candidate_count": 2,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )

    assert package["operator_review_manifest_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert package["live_vs_shadow_divergence_ready_count"] == 0
    assert "quote_or_book_evidence_stale" in package["blockers"]
    assert package["live_vs_shadow_stale_field_counts"] == {"quote_age_seconds": 1}
    assert "quote_age_seconds" in package["candidates"][0]["stale_live_vs_shadow_fields"]



def test_tiny_live_prep_manifest_preserves_zero_capacity_and_summarizes_missing_telemetry_fields() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=10.0)
    first = evidence["rows"][0]
    first["capacity_notional_p10"] = 0.0
    first["max_safe_order_size"] = 10.0
    first.pop("quote_age_seconds", None)
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package={
            "paper_canary_authorization_package_ready": True,
            "paper_canary_plan_ready_count": 5,
            "positive_expectation_candidate_count": 5,
            "minimum_positive_expectation_candidate_count": 2,
            "paper_authorized_count": 0,
            "live_authorized_count": 0,
            "runtime_policy_eligible_count": 0,
        },
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )

    assert package["operator_review_manifest_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["candidates"][0]["capacity_notional_p10"] == 0.0
    assert package["candidates"][0]["capacity_p10_supports_intended_size"] is False
    assert "capacity_p10_below_intended_size" in package["blockers"]
    assert "live_vs_shadow_divergence_telemetry_missing" in package["blockers"]
    assert package["live_vs_shadow_missing_field_counts"] == {"quote_age_seconds": 1}
    assert package["live_vs_shadow_ready_candidate_keys"] == []
    assert package["telemetry_required_next_action"] == "repair_missing_live_vs_shadow_telemetry_fields_before_operator_review"


def test_paper_pnl_lcb_allows_exact_sample_concentration_cap() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    for idx, row in enumerate(evidence["rows"]):
        if idx < 3:
            row["candidate_key"] = "cap-candidate"
            row["market_id"] = "cap-market"
        else:
            row["candidate_key"] = f"other-candidate-{idx}"
            row["market_id"] = f"other-market-{idx}"

    package = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    assert package["pnl_lcb_passed"] is True
    assert package["top_candidate_sample_share"] == 0.6
    assert package["top_market_sample_share"] == 0.6
    assert package["candidate_concentration_detected"] is False
    assert package["market_concentration_detected"] is False
    assert "paper_pnl_candidate_concentration_too_high" not in package["blockers"]
    assert "paper_pnl_market_concentration_too_high" not in package["blockers"]

def test_capital_prefunding_rollup_uses_tiny_live_prep_without_authorizing_funding() -> None:
    module = _load_module()
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 5,
        "positive_expectation_candidate_count": 5,
        "minimum_positive_expectation_candidate_count": 2,
        "candidate_count": 5,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
    }
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=3.0)
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)
    manifest = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )

    package = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=canary_package,
        trading_readiness_blocker_burndown={"trading_ready": True, "next_blocker_id": "tiny_live_prep_manifest_missing"},
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        tiny_live_prep_manifest_package=manifest,
    )

    assert "tiny_live_prep_manifest_missing" not in package["blockers"]
    assert package["source_evidence"]["tiny_live_prep_manifest_ready"] is True
    assert package["blockers"] == ["explicit_funding_approval_missing"]
    assert package["required_next_action"] == "await_separate_explicit_funding_approval_without_runtime_authorization"
    assert package["ready_to_load_funds"] is False
    assert package["capital_deposit_recommended"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False





def _ready_tiny_live_stack(module):
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 5,
        "positive_expectation_candidate_count": 5,
        "minimum_positive_expectation_candidate_count": 2,
        "candidate_count": 5,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
    }
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07], capacity_p10=3.0)
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)
    manifest = module._build_tiny_live_prep_manifest_package(
        paper_only_canary_authorization_package=canary_package,
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        explicit_operator_review_approval_recorded=True,
        intended_order_size_usd=1.0,
    )
    capital = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=canary_package,
        trading_readiness_blocker_burndown={"trading_ready": True, "next_blocker_id": "explicit_funding_approval_missing"},
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        tiny_live_prep_manifest_package=manifest,
    )
    return canary_package, evidence, pnl, manifest, capital


def test_funding_approval_boundary_fails_closed_without_explicit_user_approval_and_invalid_amount() -> None:
    module = _load_module()
    _, _, _, manifest, capital = _ready_tiny_live_stack(module)

    package = module._build_funding_approval_boundary_package(
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_user_funding_approval_recorded=False,
        approved_funding_amount_usd=float("inf"),
        max_approval_amount_usd=5.0,
    )

    assert package["funding_approval_boundary_ready"] is False
    assert package["ready_to_load_funds"] is False
    assert package["funding_action_authorized"] is False
    assert package["funding_action_executed"] is False
    assert package["capital_deposit_recommended"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["approved_funding_amount_usd"] is None
    assert package["blockers"] == [
        "explicit_user_funding_approval_missing",
        "approved_funding_amount_invalid",
    ]


def test_funding_approval_boundary_ready_is_not_live_or_transfer_execution() -> None:
    module = _load_module()
    _, _, _, manifest, capital = _ready_tiny_live_stack(module)

    package = module._build_funding_approval_boundary_package(
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_user_funding_approval_recorded=True,
        approved_funding_amount_usd=2.0,
        max_approval_amount_usd=5.0,
    )

    assert package["funding_approval_boundary_ready"] is True
    assert package["blockers"] == []
    assert package["ready_to_load_funds"] is False
    assert package["funding_action_authorized"] is False
    assert package["funding_action_executed"] is False
    assert package["readiness_signal_is_authorization"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["approval_contract"] == {
        "approval_record_is_not_transfer_execution": True,
        "requires_manual_funding_transfer_outside_agent": True,
        "requires_separate_live_submit_approval": True,
        "wallet_or_funder_changes_allowed": False,
        "credentials_or_signer_changes_allowed": False,
        "runtime_policy_change_allowed": False,
    }


def test_capital_prefunding_rollup_records_funding_boundary_without_authorizing_live() -> None:
    module = _load_module()
    canary_package, evidence, pnl, manifest, capital = _ready_tiny_live_stack(module)
    funding = module._build_funding_approval_boundary_package(
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_user_funding_approval_recorded=True,
        approved_funding_amount_usd=2.0,
        max_approval_amount_usd=5.0,
    )

    package = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=canary_package,
        trading_readiness_blocker_burndown={"trading_ready": True, "next_blocker_id": "explicit_funding_approval_missing"},
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
        tiny_live_prep_manifest_package=manifest,
        funding_approval_boundary_package=funding,
    )

    assert "explicit_funding_approval_missing" not in package["blockers"]
    assert package["blockers"] == ["manual_funding_transfer_outside_agent_required"]
    assert package["source_evidence"]["funding_approval_boundary_ready"] is True
    assert package["source_evidence"]["approved_funding_amount_usd"] == 2.0
    assert package["ready_to_load_funds"] is False
    assert package["capital_deposit_recommended"] is False
    assert package["funding_action_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["required_next_action"] == "manual_funding_transfer_outside_agent_then_separate_live_submit_approval"




def _ready_funding_boundary_stack(module):
    canary_package, evidence, pnl, manifest, capital = _ready_tiny_live_stack(module)
    funding = module._build_funding_approval_boundary_package(
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_user_funding_approval_recorded=True,
        approved_funding_amount_usd=2.0,
        max_approval_amount_usd=5.0,
    )
    return canary_package, evidence, pnl, manifest, capital, funding


def test_live_submit_approval_boundary_fails_closed_without_distinct_live_approval_and_funding_evidence() -> None:
    module = _load_module()
    _, _, _, manifest, capital, funding = _ready_funding_boundary_stack(module)

    package = module._build_live_submit_approval_boundary_package(
        funding_approval_boundary_package=funding,
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_live_submit_approval_recorded=False,
        manual_funding_transfer_confirmed=False,
        observed_funded_balance_usd=float("nan"),
        max_live_order_notional_usd=1.0,
    )

    assert package["live_submit_approval_boundary_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert package["submit_action_authorized"] is False
    assert package["submit_action_executed"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["observed_funded_balance_usd"] is None
    assert package["blockers"] == [
        "explicit_live_submit_approval_missing",
        "manual_funding_transfer_confirmation_missing",
        "observed_funded_balance_invalid",
    ]


def test_live_submit_approval_boundary_ready_is_not_submit_or_runtime_authorization() -> None:
    module = _load_module()
    _, _, _, manifest, capital, funding = _ready_funding_boundary_stack(module)

    package = module._build_live_submit_approval_boundary_package(
        funding_approval_boundary_package=funding,
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_live_submit_approval_recorded=True,
        manual_funding_transfer_confirmed=True,
        observed_funded_balance_usd=2.5,
        max_live_order_notional_usd=1.0,
    )

    assert package["live_submit_approval_boundary_ready"] is True
    assert package["blockers"] == []
    assert package["readiness_signal_is_authorization"] is False
    assert package["ready_for_live_submit"] is False
    assert package["submit_action_authorized"] is False
    assert package["submit_action_executed"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["runtime_policy_changed"] is False
    assert package["approval_contract"] == {
        "approval_record_is_not_submit_execution": True,
        "requires_separate_runtime_policy_pr": True,
        "requires_separate_operator_deploy_window": True,
        "submit_cancel_replace_allowed": False,
        "credentials_or_signer_changes_allowed": False,
        "runtime_policy_change_allowed": False,
    }


def test_live_submit_approval_boundary_blocks_hostile_upstream_authorization_flags() -> None:
    module = _load_module()
    _, _, _, manifest, capital, funding = _ready_funding_boundary_stack(module)
    hostile_funding = dict(funding)
    hostile_funding["live_execution_authorized"] = True

    package = module._build_live_submit_approval_boundary_package(
        funding_approval_boundary_package=hostile_funding,
        capital_prefunding_readiness_package=capital,
        tiny_live_prep_manifest_package=manifest,
        explicit_live_submit_approval_recorded=True,
        manual_funding_transfer_confirmed=True,
        observed_funded_balance_usd=2.5,
        max_live_order_notional_usd=1.0,
    )

    assert package["live_submit_approval_boundary_ready"] is False
    assert "source_authorization_flags_nonzero" in package["blockers"]
    assert package["live_execution_authorized"] is False
    assert package["ready_for_live_submit"] is False


def test_build_summary_exposes_live_submit_approval_boundary_package(tmp_path) -> None:
    module = _load_module()
    summary = module.build_summary(tmp_path)

    assert "live_submit_approval_boundary_package" in summary
    package = summary["live_submit_approval_boundary_package"]
    assert package["live_submit_approval_boundary_ready"] is False
    assert package["ready_for_live_submit"] is False
    assert package["submit_action_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False

def test_trading_readiness_burndown_blocks_on_paper_pnl_lcb_after_canary_evidence_ready() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    blocked_pnl = dict(module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence))
    blocked_pnl["pnl_lcb_passed"] = False
    blocked_pnl["blockers"] = ["paper_markout_window_missing"]
    blocked_pnl["required_next_action"] = "collect_markout_and_drawdown_capacity_evidence_before_lcb_pass"

    package = module._build_trading_readiness_blocker_burndown(
        strict_fv_gate={
            "ready": True,
            "accepted_segment_count": 5,
            "shadow_acceptance_frontier_count": 5,
            "strict_fv_ready_count": 5,
            "fair_value_available_count": 5,
            "after_cost_edge_available_count": 5,
            "positive_after_cost_edge_count": 5,
        },
        manual_paper_review_authorization_boundary={"manual_review_boundary_ready_count": 5, "paper_authorized_count": 0},
        positive_after_cost_edge_verification_report={"positive_after_cost_edge_verified_count": 5},
        strict_fv_promotion_candidate_verification={
            "promotion_candidate_count": 5,
            "accepted_scorecard_materialized_count": 5,
        },
        paper_only_canary_authorization_package={"paper_canary_plan_ready_count": 5},
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=blocked_pnl,
    )

    assert package["next_blocker_id"] == "paper_pnl_lcb_review_missing"
    assert package["required_next_action"] == "collect_markout_and_drawdown_capacity_evidence_before_lcb_pass"
    pnl_blocker = next(blocker for blocker in package["blockers"] if blocker["id"] == "paper_pnl_lcb_review_missing")
    assert pnl_blocker["status"] == "blocked"
    assert pnl_blocker["evidence"]["pnl_lcb_passed"] is False
    assert pnl_blocker["evidence"]["blockers"] == ["paper_markout_window_missing"]
    assert package["live_execution_authorized"] is False


def test_trading_readiness_burndown_names_review_ready_negative_lcb_blocker() -> None:
    module = _load_module()
    evidence = _paper_lcb_ready_evidence(module, [-0.03, -0.02, -0.01, -0.04, -0.02])
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_trading_readiness_blocker_burndown(
        strict_fv_gate={
            "ready": True,
            "accepted_segment_count": 5,
            "shadow_acceptance_frontier_count": 5,
            "strict_fv_ready_count": 5,
            "fair_value_available_count": 5,
            "after_cost_edge_available_count": 5,
            "positive_after_cost_edge_count": 5,
        },
        manual_paper_review_authorization_boundary={"manual_review_boundary_ready_count": 5, "paper_authorized_count": 0},
        positive_after_cost_edge_verification_report={"positive_after_cost_edge_verified_count": 5},
        strict_fv_promotion_candidate_verification={
            "promotion_candidate_count": 5,
            "accepted_scorecard_materialized_count": 5,
        },
        paper_only_canary_authorization_package={"paper_canary_plan_ready_count": 5},
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
    )

    assert pnl["review_ready"] is True
    assert "paper_pnl_lcb_negative" in pnl["blockers"]
    assert package["next_blocker_id"] == "paper_pnl_lcb_negative"
    assert package["required_next_action"] == "collect_additional_fresh_paper_samples_until_lcb_passes"
    pnl_blocker = next(blocker for blocker in package["blockers"] if blocker["id"] == "paper_pnl_lcb_negative")
    assert pnl_blocker["evidence"]["review_ready"] is True
    assert pnl_blocker["evidence"]["paper_pnl_sample_count"] == 5
    assert pnl_blocker["evidence"]["blockers"] == pnl["blockers"]
    assert package["live_execution_authorized"] is False


def test_capital_prefunding_rollup_uses_paper_pnl_lcb_without_authorizing_funding() -> None:
    module = _load_module()
    canary_package = {
        "paper_canary_authorization_package_ready": True,
        "paper_canary_plan_ready_count": 5,
        "positive_expectation_candidate_count": 5,
        "minimum_positive_expectation_candidate_count": 2,
        "candidate_count": 5,
        "paper_authorized_count": 0,
        "live_authorized_count": 0,
        "runtime_policy_eligible_count": 0,
    }
    evidence = _paper_lcb_ready_evidence(module, [0.04, 0.05, 0.06, 0.05, 0.07])
    pnl = module._build_paper_pnl_lcb_review_package(paper_canary_execution_evidence_package=evidence)

    package = module._build_capital_prefunding_readiness_package(
        paper_only_canary_authorization_package=canary_package,
        trading_readiness_blocker_burndown={"trading_ready": True, "next_blocker_id": "paper_pnl_lcb_review_missing"},
        paper_canary_execution_evidence_package=evidence,
        paper_pnl_lcb_review_package=pnl,
    )

    assert "paper_pnl_lcb_drawdown_capacity_divergence_review_missing" not in package["blockers"]
    assert package["source_evidence"]["paper_pnl_lcb_passed"] is True
    assert package["ready_to_load_funds"] is False
    assert package["capital_deposit_recommended"] is False
    assert package["paper_execution_authorized"] is False
    assert package["live_execution_authorized"] is False
    assert package["runtime_policy_eligible"] is False
    assert package["blockers"] == ["tiny_live_prep_manifest_missing", "explicit_funding_approval_missing"]
    assert package["required_next_action"] == "prepare_tiny_live_manifest_before_separate_funding_approval"
