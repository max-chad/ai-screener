from __future__ import annotations

from types import SimpleNamespace

from src.reporting.forecast_scorecard_repair import build_forecast_scorecard_repair_artifact


def _scorecard(
    family: str,
    horizon: int,
    *,
    rows: int = 6,
    accepted: bool = False,
    brier_improvement: float = -0.02,
    log_loss_improvement: float = -0.01,
    net_pnl_delta_bps: float = -4.0,
    baseline_net_pnl_bps: float = 0.0,
) -> SimpleNamespace:
    return SimpleNamespace(
        family=family,
        horizon=horizon,
        rows=rows,
        evaluation=SimpleNamespace(
            accepted=accepted,
            mean_brier_improvement=brier_improvement,
            mean_log_loss_improvement=log_loss_improvement,
            mean_baseline_net_pnl_bps=baseline_net_pnl_bps,
            mean_hybrid_net_pnl_bps=baseline_net_pnl_bps + net_pnl_delta_bps,
        ),
    )


def test_forecast_scorecard_repair_artifact_recommends_market_baseline_shadow_when_no_segments_accepted() -> None:
    summary = SimpleNamespace(
        scorecards=(
            _scorecard("official_source_freshness", 1, brier_improvement=-0.02, net_pnl_delta_bps=-3.0),
            _scorecard("platform_liquidity_dislocation", 2, brier_improvement=0.01, net_pnl_delta_bps=-2.5),
        ),
        accepted_segment_keys=(),
        rejected_segment_keys=("official_source_freshness@1", "platform_liquidity_dislocation@2"),
        rejection_reason_counts={"non_positive_brier_improvement": 1, "non_positive_after_cost_net_pnl_delta": 2},
        rejection_reasons_by_segment={
            "official_source_freshness@1": ("non_positive_brier_improvement", "non_positive_after_cost_net_pnl_delta"),
            "platform_liquidity_dislocation@2": ("non_positive_after_cost_net_pnl_delta",),
        },
    )

    artifact = build_forecast_scorecard_repair_artifact(cycle_id=101, forecast_scorecard_summary=summary)

    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["repair_experiment_recommended"] is True
    assert artifact["recommended_repair_label"] == "run_market_baseline_calibration_shadow_experiment_offline"
    assert artifact["accepted_segment_count"] == 0
    assert artifact["rejected_segment_count"] == 2
    assert artifact["rejection_reason_counts"] == {
        "non_positive_after_cost_net_pnl_delta": 2,
        "non_positive_brier_improvement": 1,
    }
    assert artifact["repair_label_counts"] == {"run_market_baseline_calibration_shadow_experiment_offline": 2}
    assert artifact["repair_action_counts"] == {
        "recalibrate_probability_then_after_cost_baseline_offline": 1,
        "audit_after_cost_baseline_offline": 1,
    }
    assert artifact["top_repair_segments"] == [
        "official_source_freshness@1",
        "platform_liquidity_dislocation@2",
    ]
    assert artifact["repair_gap_totals"] == {
        "brier_improvement_gap": 0.02,
        "log_loss_improvement_gap": 0.02,
        "net_pnl_delta_gap_bps": 5.5,
    }
    assert artifact["primary_repair_gap_counts"] == {
        "net_pnl_delta_gap_bps": 2,
    }
    assert artifact["repair_rows"][0] == {
        "segment": "official_source_freshness@1",
        "family": "official_source_freshness",
        "horizon": 1,
        "rows": 6,
        "rejection_reasons": ["non_positive_brier_improvement", "non_positive_after_cost_net_pnl_delta"],
        "repair_label": "run_market_baseline_calibration_shadow_experiment_offline",
        "repair_action": "recalibrate_probability_then_after_cost_baseline_offline",
        "repair_focus": "probability_calibration_and_after_cost_economics",
        "mean_brier_improvement": -0.02,
        "mean_log_loss_improvement": -0.01,
        "mean_baseline_net_pnl_bps": 0.0,
        "mean_hybrid_net_pnl_bps": -3.0,
        "net_pnl_delta_bps": -3.0,
        "brier_improvement_gap": 0.02,
        "log_loss_improvement_gap": 0.01,
        "net_pnl_delta_gap_bps": 3.0,
        "primary_repair_gap": "net_pnl_delta_gap_bps",
    }


def test_forecast_scorecard_repair_artifact_surfaces_shadow_calibration_gains() -> None:
    summary = SimpleNamespace(
        scorecards=(
            SimpleNamespace(
                family="miscalibrated_family",
                horizon=1,
                rows=12,
                evaluation=SimpleNamespace(
                    accepted=False,
                    mean_brier_improvement=-0.2,
                    mean_log_loss_improvement=-0.4,
                    mean_baseline_net_pnl_bps=0.0,
                    mean_hybrid_net_pnl_bps=-50.0,
                ),
                calibration_shadow_experiment=SimpleNamespace(
                    candidate_label="market_prior_only_bias",
                    current_brier_improvement_gap=0.2,
                    shadow_brier_improvement_gap=0.02,
                    current_log_loss_improvement_gap=0.4,
                    shadow_log_loss_improvement_gap=0.03,
                    current_net_pnl_delta_gap_bps=50.0,
                    shadow_net_pnl_delta_gap_bps=5.0,
                    shadow_accepted=False,
                    after_cost_candidate_label="market_prior_no_bias_no_trade",
                    after_cost_current_net_pnl_delta_gap_bps=50.0,
                    after_cost_shadow_net_pnl_delta_gap_bps=0.0,
                    after_cost_net_pnl_delta_gap_reduction_bps=50.0,
                    after_cost_shadow_brier_improvement_gap=0.0,
                    after_cost_shadow_log_loss_improvement_gap=0.0,
                    advisory_only=True,
                    not_for_runtime_policy=True,
                    paper_execution_authorized=False,
                    live_execution_authorized=False,
                ),
            ),
        ),
        accepted_segment_keys=(),
        rejected_segment_keys=("miscalibrated_family@1",),
        rejection_reason_counts={"non_positive_brier_improvement": 1},
        rejection_reasons_by_segment={"miscalibrated_family@1": ("non_positive_brier_improvement",)},
    )

    artifact = build_forecast_scorecard_repair_artifact(cycle_id=103, forecast_scorecard_summary=summary)

    assert artifact["shadow_calibration_candidate_count"] == 1
    assert artifact["shadow_calibration_candidate_label_counts"] == {"market_prior_only_bias": 1}
    assert artifact["shadow_calibration_gap_reduction_totals"] == {
        "brier_improvement_gap_reduction": 0.18,
        "log_loss_improvement_gap_reduction": 0.37,
        "net_pnl_delta_gap_bps_reduction": 45.0,
    }
    assert artifact["shadow_calibration_remaining_gap_totals"] == {
        "brier_improvement_gap": 0.02,
        "log_loss_improvement_gap": 0.03,
        "net_pnl_delta_gap_bps": 5.0,
    }
    assert artifact["shadow_calibration_primary_remaining_gap_counts"] == {"log_loss_improvement_gap": 1}
    assert artifact["after_cost_shadow_candidate_count"] == 1
    assert artifact["after_cost_shadow_candidate_label_counts"] == {"market_prior_no_bias_no_trade": 1}
    assert artifact["after_cost_shadow_net_gap_reduction_bps_total"] == 50.0
    assert artifact["after_cost_shadow_remaining_net_gap_bps_total"] == 0.0
    assert artifact["repair_priority_rows"] == [
        {
            "segment": "miscalibrated_family@1",
            "family": "miscalibrated_family",
            "horizon": 1,
            "rows": 12,
            "repair_action": "recalibrate_probability_baseline_offline",
            "repair_focus": "probability_calibration",
            "primary_repair_gap": "net_pnl_delta_gap_bps",
            "total_repair_gap_score": 0.605,
            "shadow_gap_reduction_score": 0.5545,
            "residual_repair_gap_score": 0.0505,
            "shadow_calibration_candidate_label": "market_prior_only_bias",
            "shadow_calibration_shadow_accepted": False,
            "rejection_reasons": ["non_positive_brier_improvement"],
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    ]
    assert artifact["repair_rows"][0]["shadow_calibration"] == {
        "candidate_label": "market_prior_only_bias",
        "accepted": False,
        "acceptance_basis": "remaining_gap",
        "brier_improvement_gap_reduction": 0.18,
        "log_loss_improvement_gap_reduction": 0.37,
        "net_pnl_delta_gap_bps_reduction": 45.0,
        "shadow_remaining_gaps": {
            "brier_improvement_gap": 0.02,
            "log_loss_improvement_gap": 0.03,
            "net_pnl_delta_gap_bps": 5.0,
        },
        "shadow_primary_remaining_gap": "log_loss_improvement_gap",
        "shadow_remaining_gap_score": 0.0505,
        "after_cost_shadow": {
            "candidate_label": "market_prior_no_bias_no_trade",
            "current_net_pnl_delta_gap_bps": 50.0,
            "shadow_net_pnl_delta_gap_bps": 0.0,
            "net_pnl_delta_gap_reduction_bps": 50.0,
            "shadow_brier_improvement_gap": 0.0,
            "shadow_log_loss_improvement_gap": 0.0,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        },
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    assert artifact["strict_fv_calibration_review"]["shadow_remaining_primary_gap_counts"] == {
        "log_loss_improvement_gap": 1
    }


def test_forecast_scorecard_repair_artifact_surfaces_near_shadow_acceptance_frontier_rows() -> None:
    summary = SimpleNamespace(
        scorecards=(
            SimpleNamespace(
                family="near_family",
                horizon=1,
                rows=500,
                evaluation=SimpleNamespace(
                    accepted=False,
                    mean_brier_improvement=-0.05,
                    mean_log_loss_improvement=-0.08,
                    mean_baseline_net_pnl_bps=0.0,
                    mean_hybrid_net_pnl_bps=2.0,
                ),
                calibration_shadow_experiment=SimpleNamespace(
                    candidate_label="market_prior_only_bias",
                    current_brier_improvement_gap=0.05,
                    shadow_brier_improvement_gap=0.0,
                    current_log_loss_improvement_gap=0.08,
                    shadow_log_loss_improvement_gap=0.0004,
                    current_net_pnl_delta_gap_bps=0.0,
                    shadow_net_pnl_delta_gap_bps=0.0,
                    shadow_accepted=False,
                ),
            ),
        ),
        accepted_segment_keys=(),
        rejected_segment_keys=("near_family@1",),
        rejection_reason_counts={"non_positive_log_loss_improvement": 1},
        rejection_reasons_by_segment={"near_family@1": ("non_positive_log_loss_improvement",)},
    )

    artifact = build_forecast_scorecard_repair_artifact(cycle_id=105, forecast_scorecard_summary=summary)

    review = artifact["strict_fv_calibration_review"]
    assert review["shadow_acceptance_frontier_count"] == 0
    assert review["shadow_near_acceptance_frontier_count"] == 1
    expected_row = {
        "segment": "near_family@1",
        "family": "near_family",
        "horizon": 1,
        "rows": 500,
        "candidate_label": "market_prior_only_bias",
        "shadow_remaining_gap_score": 0.0004,
        "shadow_primary_remaining_gap": "log_loss_improvement_gap",
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    assert review["shadow_near_acceptance_frontier_rows"] == [expected_row]
    assert review["shadow_threshold_repair_package"] == {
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
                **expected_row,
                "threshold_repair_status": "blocked_pending_offline_threshold_repair",
                "required_repair": "log_loss_calibration_threshold_audit",
                "strict_fv_ready": False,
                "fair_value_available": False,
            }
        ],
    }


def test_forecast_scorecard_repair_artifact_emits_strict_fv_calibration_review_blockers() -> None:
    summary = SimpleNamespace(
        scorecards=(
            SimpleNamespace(
                family="miscalibrated_family",
                horizon=1,
                rows=12,
                evaluation=SimpleNamespace(
                    accepted=False,
                    mean_brier_improvement=-0.2,
                    mean_log_loss_improvement=-0.4,
                    mean_baseline_net_pnl_bps=0.0,
                    mean_hybrid_net_pnl_bps=-50.0,
                ),
                calibration_shadow_experiment=SimpleNamespace(
                    candidate_label="market_prior_only_bias",
                    current_brier_improvement_gap=0.2,
                    shadow_brier_improvement_gap=0.0,
                    current_log_loss_improvement_gap=0.4,
                    shadow_log_loss_improvement_gap=0.0,
                    current_net_pnl_delta_gap_bps=50.0,
                    shadow_net_pnl_delta_gap_bps=0.0,
                    shadow_accepted=True,
                ),
            ),
            _scorecard("thin_oos_family", 2, rows=1, brier_improvement=0.1, log_loss_improvement=0.1, net_pnl_delta_bps=3.0),
        ),
        accepted_segment_keys=(),
        rejected_segment_keys=("miscalibrated_family@1", "thin_oos_family@2"),
        rejection_reason_counts={
            "non_positive_brier_improvement": 1,
            "non_positive_log_loss_improvement": 1,
            "non_positive_after_cost_net_pnl_delta": 1,
            "insufficient_independent_days": 1,
        },
        rejection_reasons_by_segment={
            "miscalibrated_family@1": (
                "non_positive_brier_improvement",
                "non_positive_log_loss_improvement",
                "non_positive_after_cost_net_pnl_delta",
            ),
            "thin_oos_family@2": ("insufficient_independent_days",),
        },
    )

    artifact = build_forecast_scorecard_repair_artifact(cycle_id=104, forecast_scorecard_summary=summary)

    review = artifact["strict_fv_calibration_review"]
    assert review["advisory_only"] is True
    assert review["not_for_runtime_policy"] is True
    assert review["paper_execution_authorized"] is False
    assert review["live_execution_authorized"] is False
    assert review["candidate_count"] == 2
    assert review["shadow_calibration_candidate_count"] == 1
    assert review["shadow_calibration_shadow_accepted_count"] == 1
    assert review["strict_fv_ready_count"] == 0
    assert review["shadow_acceptance_frontier_count"] == 1
    assert review["shadow_acceptance_frontier_segments"] == ["miscalibrated_family@1"]
    assert review["shadow_acceptance_frontier_rows"] == [
        {
            "segment": "miscalibrated_family@1",
            "family": "miscalibrated_family",
            "horizon": 1,
            "rows": 12,
            "candidate_label": "market_prior_only_bias",
            "shadow_remaining_blockers": ["missing_accepted_scorecard", "missing_fv_provenance"],
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    ]
    assert review["shadow_frontier_formalization_package"] == {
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
                "segment": "miscalibrated_family@1",
                "family": "miscalibrated_family",
                "horizon": 1,
                "rows": 12,
                "candidate_label": "market_prior_only_bias",
                "formalization_status": "blocked_pending_offline_materialization",
                "required_provenance": ["accepted_scorecard_materialization", "fv_provenance_manifest"],
                "strict_fv_ready": False,
                "fair_value_available": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        ],
    }
    assert review["shadow_offline_fv_provenance_package"] == {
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
                "segment": "miscalibrated_family@1",
                "family": "miscalibrated_family",
                "horizon": 1,
                "rows": 12,
                "candidate_label": "market_prior_only_bias",
                "provenance_status": "offline_materialized_from_shadow_frontier",
                "provenance_scope": "shadow_frontier_offline_only",
                "required_downstream_validation": [
                    "strict_scorecard_acceptance_review",
                    "after_cost_ev_revalidation",
                ],
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "strict_fv_ready": False,
                "fair_value_available": True,
                "runtime_policy_eligible": False,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        ],
    }
    assert review["next_shadow_frontier_action"] == "formalize_shadow_frontier_scorecard_provenance_offline"
    assert review["shadow_remaining_primary_gap_counts"] == {}
    assert review["blocker_counts"] == {
        "insufficient_oos_evidence": 1,
        "missing_accepted_scorecard": 2,
        "missing_fv_provenance": 2,
        "missing_market_baseline_improvement": 1,
        "net_pnl_gap": 1,
    }
    assert review["candidate_rows"][0] == {
        "segment": "miscalibrated_family@1",
        "family": "miscalibrated_family",
        "horizon": 1,
        "strict_fv_ready": False,
        "shadow_calibration_candidate": True,
        "shadow_calibration_shadow_accepted": True,
        "shadow_acceptance_frontier_ready": True,
        "shadow_remaining_blockers": ["missing_accepted_scorecard", "missing_fv_provenance"],
        "blockers": [
            "missing_accepted_scorecard",
            "missing_market_baseline_improvement",
            "missing_fv_provenance",
            "net_pnl_gap",
        ],
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def test_forecast_scorecard_repair_artifact_does_not_recommend_repair_when_strict_segments_exist() -> None:
    summary = SimpleNamespace(
        scorecards=(_scorecard("alpha", 1, accepted=True, brier_improvement=0.02, net_pnl_delta_bps=3.0),),
        accepted_segment_keys=("alpha@1",),
        rejected_segment_keys=(),
        rejection_reason_counts={},
        rejection_reasons_by_segment={},
    )

    artifact = build_forecast_scorecard_repair_artifact(cycle_id=102, forecast_scorecard_summary=summary)

    assert artifact["repair_experiment_recommended"] is False
    assert artifact["recommended_repair_label"] is None
    assert artifact["accepted_segment_count"] == 1
    assert artifact["rejected_segment_count"] == 0
    assert artifact["repair_rows"] == []
    assert artifact["repair_action_counts"] == {}
    assert artifact["repair_gap_totals"] == {}
    assert artifact["primary_repair_gap_counts"] == {}
    assert artifact["repair_priority_rows"] == []
    assert artifact["top_repair_segments"] == []
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
