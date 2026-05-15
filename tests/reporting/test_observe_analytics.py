import json
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_forecast_repair_shadow_experiment_evidence_scores_brier_log_loss_pnl_and_blocks_threshold_relaxation() -> None:
    from src.reporting.observe_analytics import _repair_shadow_experiment_evidence

    scorecard = {"market_counts": {f"m{i}": 1 for i in range(25)}}
    calibration = {
        "rows": 40,
        "accepted_mean_net_pnl_bps": 3.0,
        "calibration_buckets": [
            {
                "bucket_index": 0,
                "rows": 20,
                "mean_hybrid_probability": 0.2,
                "mean_market_probability": 0.1,
                "realized_rate": 0.1,
                "cost_bps": 2.0,
            },
            {
                "bucket_index": 1,
                "rows": 20,
                "mean_hybrid_probability": 0.8,
                "mean_market_probability": 0.9,
                "realized_rate": 0.9,
                "cost_bps": 2.0,
            },
        ],
    }

    evidence = _repair_shadow_experiment_evidence(
        scorecard,
        calibration,
        "model_probability_bias_from_market_baseline",
    )

    assert evidence is not None
    assert evidence["advisory_only"] is True
    assert evidence["not_for_runtime_policy"] is True
    assert evidence["live_authorized"] is False
    assert evidence["canary_authorized"] is False
    assert evidence["metric_scope"] == "calibration_bucket_weighted_offline_shadow_proxy"
    assert evidence["support"] == {
        "calibration_rows": 40,
        "calibration_bucket_count": 2,
        "evaluated_bucket_count": 2,
        "independent_market_count": 25,
    }
    assert evidence["recommended_trial_id"] == "market_baseline_passthrough_control"
    assert evidence["threshold_relaxation_authorized"] is False
    assert evidence["readiness_label"] == "blocked_baseline_not_beaten"
    assert evidence["readiness_blockers"] == [
        "candidate_does_not_beat_market_baseline_brier",
        "candidate_does_not_beat_market_baseline_log_loss",
        "candidate_does_not_beat_market_baseline_net_pnl",
        "threshold_relaxation_requires_oos_baseline_outperformance",
    ]
    trials = {trial["trial_id"]: trial for trial in evidence["shadow_trials"]}
    assert trials["market_baseline_passthrough_control"] == {
        "trial_id": "market_baseline_passthrough_control",
        "candidate_brier": 0.0,
        "brier_improvement_vs_hybrid": 0.01,
        "brier_delta_vs_market": 0.0,
        "candidate_log_loss": 0.325083,
        "log_loss_improvement_vs_hybrid": 0.03669,
        "log_loss_delta_vs_market": 0.0,
        "candidate_net_pnl_bps": 0.0,
        "net_pnl_delta_vs_market_bps": 0.0,
        "after_cost_evidence_complete": True,
        "max_probability_adjustment_abs": 0.1,
        "beats_market_baseline": False,
    }
    assert trials["cap_hybrid_delta_0_02"]["candidate_brier"] == 0.0004
    assert trials["cap_hybrid_delta_0_02"]["candidate_log_loss"] > trials["market_baseline_passthrough_control"]["candidate_log_loss"]
    assert trials["cap_hybrid_delta_0_02"]["candidate_net_pnl_bps"] < 0.0
    assert trials["cap_hybrid_delta_0_02"]["beats_market_baseline"] is False


def test_forecast_repair_shadow_experiment_can_authorize_review_candidate_only_after_baseline_outperformance() -> None:
    from src.reporting.observe_analytics import _repair_shadow_experiment_evidence

    scorecard = {"market_counts": {f"m{i}": 1 for i in range(25)}}
    calibration = {
        "rows": 40,
        "calibration_buckets": [
            {
                "bucket_index": 0,
                "rows": 40,
                "mean_hybrid_probability": 0.2,
                "mean_market_probability": 0.1,
                "realized_rate": 0.2,
                "cost_bps": 2.0,
            },
        ],
    }

    evidence = _repair_shadow_experiment_evidence(
        scorecard,
        calibration,
        "model_probability_bias_from_market_baseline",
    )

    assert evidence is not None
    assert evidence["recommended_trial_id"] == "cap_hybrid_delta_0_02"
    assert evidence["threshold_relaxation_authorized"] is True
    assert evidence["readiness_label"] == "candidate_oos_calibration_repair"
    assert evidence["readiness_blockers"] == []
    recommended = {trial["trial_id"]: trial for trial in evidence["shadow_trials"]}["cap_hybrid_delta_0_02"]
    assert recommended["beats_market_baseline"] is True
    assert recommended["brier_delta_vs_market"] < 0.0
    assert recommended["log_loss_delta_vs_market"] < 0.0
    assert recommended["net_pnl_delta_vs_market_bps"] > 0.0


def test_forecast_repair_shadow_experiment_fails_closed_without_after_cost_evidence() -> None:
    from src.reporting.observe_analytics import _repair_shadow_experiment_evidence

    scorecard = {"market_counts": {f"m{i}": 1 for i in range(25)}}
    calibration = {
        "rows": 40,
        "calibration_buckets": [
            {
                "bucket_index": 0,
                "rows": 40,
                "mean_hybrid_probability": 0.2,
                "mean_market_probability": 0.1,
                "realized_rate": 0.2,
            },
        ],
    }

    evidence = _repair_shadow_experiment_evidence(
        scorecard,
        calibration,
        "model_probability_bias_from_market_baseline",
    )

    assert evidence is not None
    assert evidence["threshold_relaxation_authorized"] is False
    assert evidence["readiness_label"] == "blocked_baseline_not_beaten"
    assert evidence["readiness_blockers"] == [
        "after_cost_evidence_missing",
        "candidate_does_not_beat_market_baseline_net_pnl",
        "threshold_relaxation_requires_oos_baseline_outperformance",
    ]
    recommended = {trial["trial_id"]: trial for trial in evidence["shadow_trials"]}["cap_hybrid_delta_0_02"]
    assert recommended["after_cost_evidence_complete"] is False
    assert recommended["candidate_net_pnl_bps"] is None
    assert recommended["net_pnl_delta_vs_market_bps"] is None
    assert recommended["beats_market_baseline"] is False




def test_forecast_scorecard_summary_distinguishes_first_cycle_label_lag() -> None:
    from src.reporting.observe_analytics import _forecast_scorecard_summary

    summary = _forecast_scorecard_summary(
        {
            "forecast_dataset_rows": 0,
            "forecast_dataset_input_summary": {
                "journal_entry_count": 0,
                "warning_codes": ["journal_empty"],
            },
            "forecast_dataset_after_cycle_rows": 0,
            "forecast_dataset_after_cycle_input_summary": {
                "journal_entry_count": 3349,
                "price_eligible_entry_count": 3349,
                "potential_future_label_count": 0,
                "warning_codes": ["no_future_horizon_labels"],
            },
        }
    )

    assert summary["availability_blocker"] == "awaiting_future_cycle_labels"
    assert summary["post_cycle_dataset_input_summary"]["journal_entry_count"] == 3349


def test_observe_analytics_report_summarizes_decisions_shadow_and_latest_artifact(tmp_path: Path) -> None:
    from src.reporting.observe_analytics import build_observe_analytics_report

    storage = tmp_path / "observe"
    artifacts = storage / "artifacts"
    artifacts.mkdir(parents=True)
    _write_jsonl(
        storage / "decision_journal.jsonl",
        [
            {
                "cycle_id": 1,
                "decision_ts": 100.0,
                "market_id": "m1",
                "market_title": "Alpha market",
                "family": "orderbook_imbalance_reversion",
                "decision": "promote",
                "live_allowed": False,
                "live_reason": "live_trading_disabled,kill_switch_enabled",
                "validation_score": 0.91,
                "forecast_probability": 0.0,
                "hybrid_probability": 0.0,
                "forecast_probability_available": False,
                "forecast_probability_unavailable_reason": "no_advisory_forecast_probability_metadata",
                "ev": 0.0,
                "edge_bps": 0.0,
                "spread_bps": 1000.0,
                "book_depth_notional": 250.0,
            },
            {
                "cycle_id": 2,
                "decision_ts": 200.0,
                "market_id": "m2",
                "market_title": "Beta market",
                "family": "spread_dislocation_mean_reversion",
                "decision": "reject",
                "live_allowed": False,
                "live_reason": "not_promoted_for_live",
                "validation_score": 0.25,
                "forecast_probability": 0.0,
                "hybrid_probability": 0.0,
                "forecast_probability_available": False,
                "forecast_probability_unavailable_reason": "no_accepted_forecast_scorecard_segments",
                "spread_bps": 25.0,
                "book_depth_notional": 10.0,
            },
        ],
    )
    _write_jsonl(
        storage / "shadow_trade_observations.jsonl",
        [
            {
                "cycle_id": 1,
                "family": "orderbook_imbalance_reversion",
                "market_id": "m1",
                "market_title": "Alpha market",
                "trade_side": "buy",
                "observation_status": "observed",
                "requested_notional": 1.0,
                "executable_notional": 1.0,
                "net_entry_edge_bps": -100.0,
                "spread_slippage_bps": 100.0,
                "markout_30m_bps": 20.0,
                "markout_status_by_horizon": {"30m": "observed"},
            },
            {
                "cycle_id": 2,
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m2",
                "market_title": "Beta market",
                "trade_side": "sell",
                "observation_status": "observed",
                "requested_notional": 2.0,
                "executable_notional": 1.0,
                "net_entry_edge_bps": -300.0,
                "spread_slippage_bps": 300.0,
                "markout_30m_bps": -40.0,
                "markout_status_by_horizon": {"30m": "observed"},
            },
            {
                "cycle_id": 2,
                "family": "semantic_resolution_risk_monitor",
                "observation_status": "blocked",
                "blocked_reasons": ["monitor_only_family"],
            },
        ],
    )
    (artifacts / "cycle-1.json").write_text(json.dumps({"cycle_id": 1}), encoding="utf-8")
    (artifacts / "cycle-2.json").write_text(
        json.dumps(
            {
                "cycle_id": 2,
                "execution_mode": "paper",
                "executor_dry_run": True,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "monetization_candidate_live_canary_segments": [],
                "monetization_positive_watch_segments": [],
                "monetization_noisy_monitor_segments": ["family:orderbook_imbalance_reversion"],
                "monetization_live_readiness_blockers": ["kill_switch_enabled"],
                "advisory_forecast_probability_available_count": 0,
                "forecast_scorecard_accepted_segments": [],
                "forecast_scorecard_rejected_segments": ["f1@1", "f2@1"],
                "forecast_scorecard_alpha_positive_segments": ["f1@1"],
                "forecast_scorecard_harmful_segments": ["f2@1"],
                "forecast_scorecard_rejection_reason_counts": {
                    "non_positive_brier_improvement": 1,
                    "non_positive_net_pnl_delta": 1,
                },
                "forecast_scorecard_rejection_reasons_by_segment": {
                    "f1@1": ["non_positive_brier_improvement"],
                    "f2@1": ["non_positive_net_pnl_delta"],
                },
                "forecast_scorecards": [
                    {
                        "family": "f1",
                        "horizon": "1",
                        "rows": 25,
                        "accepted": False,
                        "brier_improvement": -0.1256789,
                        "log_loss_improvement": -0.25,
                        "hybrid_net_pnl_bps": -4.0,
                        "baseline_net_pnl_bps": 0.0,
                        "forecast_calibration": {
                            "family_horizon_calibration_label": "forecast_harmful",
                            "brier_improvement": -0.1256789,
                            "log_loss_improvement": -0.25,
                            "hybrid_model_brier": 0.126,
                            "market_baseline_brier": 0.0001,
                            "hybrid_model_log_loss": 0.31,
                            "market_baseline_log_loss": 0.06,
                            "accepted_mean_net_pnl_bps": -4.0,
                            "calibration_buckets": [
                                {
                                    "bucket_index": 0,
                                    "rows": 20,
                                    "mean_hybrid_probability": 0.2,
                                    "mean_market_probability": 0.01,
                                    "realized_rate": 0.01,
                                    "brier_improvement": -0.04,
                                }
                            ],
                        },
                        "forecast_oos_calibration_evidence": {
                            "advisory_only": True,
                            "not_for_runtime_policy": True,
                            "live_authorized": False,
                            "canary_authorized": False,
                            "oos_fold_count": 3,
                            "oos_test_rows": 12,
                            "independent_days": 2,
                            "distinct_markets": 18,
                            "brier_improvement": -0.1256789,
                            "log_loss_improvement": -0.25,
                            "after_cost_net_pnl_delta_bps": -4.0,
                            "readiness_label": "blocked_negative_oos_evidence",
                            "readiness_blockers": [
                                "insufficient_independent_days",
                                "insufficient_distinct_markets",
                                "non_positive_brier_improvement",
                                "non_positive_log_loss_improvement",
                                "non_positive_after_cost_net_pnl_delta",
                            ],
                        },
                    },
                    {
                        "family": "f2",
                        "horizon": "1",
                        "rows": 17,
                        "accepted": False,
                        "brier_improvement": 0.01,
                        "log_loss_improvement": 0.02,
                        "hybrid_net_pnl_bps": -2.5,
                        "baseline_net_pnl_bps": 0.0,
                        "forecast_oos_calibration_evidence": {
                            "advisory_only": True,
                            "not_for_runtime_policy": True,
                            "live_authorized": False,
                            "canary_authorized": False,
                            "oos_fold_count": 1,
                            "oos_test_rows": 4,
                            "independent_days": 1,
                            "distinct_markets": 1,
                            "brier_improvement": 0.01,
                            "log_loss_improvement": 0.02,
                            "after_cost_net_pnl_delta_bps": 2.5,
                            "readiness_label": "blocked_insufficient_oos_support",
                            "readiness_blockers": [
                                "insufficient_independent_days",
                                "insufficient_distinct_markets",
                            ],
                        },
                    },
                ],
                "forecast_oos_calibration_report": {
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "live_authorized": False,
                    "canary_authorized": False,
                    "candidate_segment_count": 0,
                    "blocked_segment_count": 2,
                    "label_counts": {
                        "blocked_insufficient_oos_support": 1,
                        "blocked_negative_oos_evidence": 1,
                    },
                    "blocker_counts": {
                        "insufficient_distinct_markets": 2,
                        "insufficient_independent_days": 2,
                        "non_positive_after_cost_net_pnl_delta": 1,
                        "non_positive_brier_improvement": 1,
                        "non_positive_log_loss_improvement": 1,
                    },
                    "top_candidate_segments": [],
                },
                "forecast_dataset_rows": 42,
                "forecast_dataset_input_summary": {
                    "journal_entry_count": 500,
                    "price_eligible_entry_count": 500,
                    "missing_market_id_count": 0,
                    "missing_token_id_count": 7,
                    "key_group_count": 410,
                    "singleton_key_group_count": 380,
                    "multi_entry_key_group_count": 30,
                    "potential_future_label_count": 42,
                    "max_group_size": 4,
                    "horizon_counts": {"1": 30, "2": 12},
                    "warning_codes": ["sparse_history_overlap"],
                },
                "forecast_coverage_warning_codes": ["sparse_family_horizon"],
            }
        ),
        encoding="utf-8",
    )
    (artifacts / "cycle-2.complete.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "marker_schema": "cycle_complete_marker_v1",
                "cycle_id": 2,
                "cycle_complete": True,
                "cycle_artifact_path": str(artifacts / "cycle-2.json"),
                "cycle_artifact_sha256": "fake-sha256",
                "cycle_artifact_bytes": 123,
                "created_at": "2026-05-12T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    report = build_observe_analytics_report(storage)

    assert report["schema_version"] == 1
    assert report["decision_summary"]["row_count"] == 2
    assert report["decision_summary"]["unique_market_count"] == 2
    assert report["decision_summary"]["high_score_blocked_count"] == 1
    assert report["decision_summary"]["forecast_probability_unavailable_reason_counts"] == {
        "no_advisory_forecast_probability_metadata": 1,
        "no_accepted_forecast_scorecard_segments": 1,
    }
    assert report["decision_summary"]["family_counts"] == {
        "orderbook_imbalance_reversion": 1,
        "spread_dislocation_mean_reversion": 1,
    }
    assert report["shadow_summary"]["row_count"] == 3
    assert report["shadow_summary"]["trade_candidate_count"] == 2
    assert report["shadow_summary"]["blocked_count"] == 1
    assert report["shadow_summary"]["markout_summary"]["30m"]["count"] == 2
    assert report["shadow_summary"]["markout_summary"]["30m"]["mean_bps"] == -10.0
    assert report["shadow_summary"]["family_rollups"][0]["family"] == "orderbook_imbalance_reversion"
    assert report["latest_cycle"]["cycle_id"] == 2
    assert report["forecast_scorecard_summary"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "accepted_segment_count": 0,
        "rejected_segment_count": 2,
        "alpha_positive_segment_count": 1,
        "harmful_segment_count": 1,
        "probability_available_count": 0,
        "rejection_reason_counts": {
            "non_positive_brier_improvement": 1,
            "non_positive_net_pnl_delta": 1,
        },
        "dataset_rows": 42,
        "dataset_input_summary": {
            "journal_entry_count": 500,
            "price_eligible_entry_count": 500,
            "missing_market_id_count": 0,
            "missing_token_id_count": 7,
            "key_group_count": 410,
            "singleton_key_group_count": 380,
            "multi_entry_key_group_count": 30,
            "potential_future_label_count": 42,
            "max_group_size": 4,
            "horizon_counts": {"1": 30, "2": 12},
            "warning_codes": ["sparse_history_overlap"],
        },
        "post_cycle_dataset_rows": 0,
        "post_cycle_dataset_input_summary": {},
        "coverage_warning_codes": ["sparse_family_horizon"],
        "forecast_oos_calibration_report": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "live_authorized": False,
            "canary_authorized": False,
            "candidate_segment_count": 0,
            "blocked_segment_count": 2,
            "label_counts": {
                "blocked_insufficient_oos_support": 1,
                "blocked_negative_oos_evidence": 1,
            },
            "blocker_counts": {
                "insufficient_distinct_markets": 2,
                "insufficient_independent_days": 2,
                "non_positive_after_cost_net_pnl_delta": 1,
                "non_positive_brier_improvement": 1,
                "non_positive_log_loss_improvement": 1,
            },
            "top_candidate_segments": [],
            "availability_blocker": "no_oos_calibration_candidate_segments",
            "next_action": "repair_blocked_oos_calibration_evidence_before_probability_gate_changes",
        },
        "top_rejected_segments": [
            {
                "segment": "f1@1",
                "rejection_reasons": ["non_positive_brier_improvement"],
                "metric_summary": {
                    "accepted": False,
                    "baseline_net_pnl_bps": 0.0,
                    "brier_improvement": -0.125679,
                    "hybrid_net_pnl_bps": -4.0,
                    "log_loss_improvement": -0.25,
                    "rows": 25,
                },
            },
            {
                "segment": "f2@1",
                "rejection_reasons": ["non_positive_net_pnl_delta"],
                "metric_summary": {
                    "accepted": False,
                    "baseline_net_pnl_bps": 0.0,
                    "brier_improvement": 0.01,
                    "hybrid_net_pnl_bps": -2.5,
                    "log_loss_improvement": 0.02,
                    "rows": 17,
                },
            },
        ],
        "forecast_repair_queue": [
            {
                "segment": "f1@1",
                "repair_label": "overfit_sparse_slice",
                "priority_score": 0.15,
                "rejection_reasons": ["non_positive_brier_improvement"],
                "metric_summary": {
                    "accepted": False,
                    "baseline_net_pnl_bps": 0.0,
                    "brier_improvement": -0.125679,
                    "hybrid_net_pnl_bps": -4.0,
                    "log_loss_improvement": -0.25,
                    "rows": 25,
                },
                "repair_diagnostics": {
                    "calibration_label": "forecast_harmful",
                    "calibration_root_cause_label": "model_probability_bias_from_market_baseline",
                    "suggested_repair_actions": [
                        "calibrate_hybrid_probability_against_market_baseline",
                        "cap_model_probability_delta_until_oos_brier_beats_market",
                    ],
                    "suggested_repair_experiment": {
                        "experiment_id": "market_baseline_calibration_shadow_experiment",
                        "objective": "reduce_hybrid_market_probability_gap_without_worsening_oos_brier",
                        "required_evidence": [
                            "out_of_sample_brier_improvement_vs_market",
                            "out_of_sample_log_loss_improvement_vs_market",
                            "after_cost_net_pnl_non_negative",
                            "independent_market_support",
                        ],
                        "success_criteria": {
                            "min_independent_days": 3,
                            "min_independent_markets": 20,
                            "min_oos_brier_improvement": 0.0,
                            "min_oos_log_loss_improvement": 0.0,
                            "min_net_pnl_bps": 0.0,
                        },
                        "advisory_only": True,
                        "not_for_runtime_policy": True,
                        "live_authorized": False,
                        "canary_authorized": False,
                    },
                    "repair_shadow_experiment_evidence": {
                        "advisory_only": True,
                        "not_for_runtime_policy": True,
                        "live_authorized": False,
                        "canary_authorized": False,
                        "support": {
                            "calibration_rows": 20,
                            "calibration_bucket_count": 1,
                            "evaluated_bucket_count": 1,
                            "independent_market_count": 0,
                        },
                        "metric_scope": "calibration_bucket_weighted_offline_shadow_proxy",
                        "shadow_trials": [
                            {
                                "trial_id": "market_baseline_passthrough_control",
                                "candidate_brier": 0.0,
                                "brier_improvement_vs_hybrid": 0.0361,
                                "brier_delta_vs_market": 0.0,
                                "candidate_log_loss": 0.056002,
                                "log_loss_improvement_vs_hybrid": 0.181005,
                                "log_loss_delta_vs_market": 0.0,
                                "candidate_net_pnl_bps": None,
                                "net_pnl_delta_vs_market_bps": None,
                                "after_cost_evidence_complete": False,
                                "max_probability_adjustment_abs": 0.19,
                                "beats_market_baseline": False,
                            },
                            {
                                "trial_id": "cap_hybrid_delta_0_02",
                                "candidate_brier": 0.0004,
                                "brier_improvement_vs_hybrid": 0.0357,
                                "brier_delta_vs_market": 0.0004,
                                "candidate_log_loss": 0.06522,
                                "log_loss_improvement_vs_hybrid": 0.171786,
                                "log_loss_delta_vs_market": 0.009219,
                                "candidate_net_pnl_bps": None,
                                "net_pnl_delta_vs_market_bps": None,
                                "after_cost_evidence_complete": False,
                                "max_probability_adjustment_abs": 0.17,
                                "beats_market_baseline": False,
                            },
                        ],
                        "recommended_trial_id": "market_baseline_passthrough_control",
                        "threshold_relaxation_authorized": False,
                        "readiness_label": "blocked_baseline_not_beaten",
                        "readiness_blockers": [
                            "after_cost_evidence_missing",
                            "candidate_does_not_beat_market_baseline_brier",
                            "candidate_does_not_beat_market_baseline_log_loss",
                            "candidate_does_not_beat_market_baseline_net_pnl",
                            "insufficient_independent_market_support",
                            "threshold_relaxation_requires_oos_baseline_outperformance",
                        ],
                        "next_action": "keep_market_baseline_as_control_until_calibrated_trial_beats_it",
                    },
                    "brier_harm": 0.1259,
                    "log_loss_harm": 0.25,
                    "net_pnl_bps": -4.0,
                    "worst_bucket": {
                        "bucket_index": 0,
                        "rows": 20,
                        "mean_hybrid_probability": 0.2,
                        "mean_market_probability": 0.01,
                        "realized_rate": 0.01,
                        "hybrid_minus_market_probability": 0.19,
                        "market_minus_realized_rate": 0.0,
                        "brier_improvement": -0.04,
                    },
                },
            },
            {
                "segment": "f2@1",
                "repair_label": "overfit_sparse_slice",
                "priority_score": 0.134,
                "rejection_reasons": ["non_positive_net_pnl_delta"],
                "metric_summary": {
                    "accepted": False,
                    "baseline_net_pnl_bps": 0.0,
                    "brier_improvement": 0.01,
                    "hybrid_net_pnl_bps": -2.5,
                    "log_loss_improvement": 0.02,
                    "rows": 17,
                },
            },
        ],
        "forecast_repair_experiment_summary": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "live_authorized": False,
            "canary_authorized": False,
            "experiment_counts": {"market_baseline_calibration_shadow_experiment": 1},
            "root_cause_counts": {"model_probability_bias_from_market_baseline": 1},
            "readiness_blocker_counts": {
                "after_cost_evidence_missing": 1,
                "candidate_does_not_beat_market_baseline_brier": 1,
                "candidate_does_not_beat_market_baseline_log_loss": 1,
                "candidate_does_not_beat_market_baseline_net_pnl": 1,
                "insufficient_independent_market_support": 1,
                "threshold_relaxation_requires_oos_baseline_outperformance": 1,
            },
            "top_experiment_id": "market_baseline_calibration_shadow_experiment",
            "top_segments": ["f1@1"],
            "next_action": "run_market_baseline_calibration_shadow_experiment_offline",
        },
        "availability_blocker": "no_accepted_forecast_scorecard_segments",
    }
    assert report["safety_summary"]["executions_submitted"] == 0
    assert report["safety_summary"]["live_readiness_blockers"] == ["kill_switch_enabled"]


def test_forecast_oos_calibration_report_fails_closed_and_overrides_raw_authorization() -> None:
    from src.reporting.observe_analytics import _forecast_oos_calibration_report

    missing = _forecast_oos_calibration_report({})
    assert missing == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "candidate_segment_count": 0,
        "blocked_segment_count": 0,
        "label_counts": {},
        "blocker_counts": {},
        "top_candidate_segments": [],
        "availability_blocker": "forecast_oos_calibration_report_missing",
        "next_action": "wait_for_forecast_oos_calibration_evidence",
    }

    report = _forecast_oos_calibration_report(
        {
            "forecast_oos_calibration_report": {
                "advisory_only": False,
                "not_for_runtime_policy": False,
                "live_authorized": True,
                "canary_authorized": True,
                "candidate_segment_count": 1,
                "blocked_segment_count": 2,
                "label_counts": {2: 1, "blocked": 2},
                "blocker_counts": {3: 1, "insufficient_support": 2},
                "top_candidate_segments": ["f1@1", ""],
            }
        }
    )
    assert report["advisory_only"] is True
    assert report["not_for_runtime_policy"] is True
    assert report["live_authorized"] is False
    assert report["canary_authorized"] is False
    assert report["label_counts"] == {"2": 1, "blocked": 2}
    assert report["blocker_counts"] == {"3": 1, "insufficient_support": 2}
    assert report["top_candidate_segments"] == ["f1@1"]
    assert report["availability_blocker"] is None
    assert report["next_action"] == "review_oos_calibration_candidates_before_any_gate_change"



def test_calibration_repair_experiments_are_advisory_only() -> None:
    from src.reporting.observe_analytics import _calibration_repair_experiment, _forecast_repair_experiment_summary

    expected_ids = {
        "model_probability_bias_from_market_baseline": "market_baseline_calibration_shadow_experiment",
        "market_baseline_label_mismatch": "market_baseline_label_audit",
        "negative_after_cost_forecast": "after_cost_forecast_threshold_shadow_experiment",
        "forecast_harmful_vs_baseline": "forecast_scorecard_input_audit",
    }

    for root_cause, experiment_id in expected_ids.items():
        experiment = _calibration_repair_experiment(root_cause)
        assert experiment["experiment_id"] == experiment_id
        assert experiment["advisory_only"] is True
        assert experiment["not_for_runtime_policy"] is True
        assert experiment["live_authorized"] is False
        assert experiment["canary_authorized"] is False
        assert experiment["required_evidence"]
        assert experiment["success_criteria"]

    summary = _forecast_repair_experiment_summary(
        [
            {
                "segment": "f1@1",
                "repair_diagnostics": {
                    "calibration_root_cause_label": "model_probability_bias_from_market_baseline",
                    "suggested_repair_experiment": _calibration_repair_experiment(
                        "model_probability_bias_from_market_baseline"
                    ),
                    "repair_shadow_experiment_evidence": {
                        "readiness_blockers": ["oos_evidence_not_computed"],
                    },
                },
            },
            {
                "segment": "f2@1",
                "repair_diagnostics": {
                    "calibration_root_cause_label": "forecast_harmful_vs_baseline",
                    "suggested_repair_experiment": _calibration_repair_experiment(
                        "forecast_harmful_vs_baseline"
                    ),
                },
            },
            {
                "segment": "f3@1",
                "repair_diagnostics": {
                    "calibration_root_cause_label": "forecast_harmful_vs_baseline",
                    "suggested_repair_experiment": _calibration_repair_experiment(
                        "forecast_harmful_vs_baseline"
                    ),
                },
            },
        ]
    )
    assert summary["advisory_only"] is True
    assert summary["not_for_runtime_policy"] is True
    assert summary["live_authorized"] is False
    assert summary["canary_authorized"] is False
    assert summary["experiment_counts"] == {
        "forecast_scorecard_input_audit": 2,
        "market_baseline_calibration_shadow_experiment": 1,
    }
    assert summary["top_experiment_id"] == "forecast_scorecard_input_audit"
    assert summary["readiness_blocker_counts"] == {"oos_evidence_not_computed": 1}

def test_observe_analytics_report_rolls_up_ev_availability_blockers_without_true_no_edge_leakage(tmp_path: Path) -> None:
    from src.reporting.observe_analytics import build_observe_analytics_report

    storage = tmp_path / "observe"
    storage.mkdir(parents=True)
    rows = [
        {"cycle_id": 1, "market_id": "missing-prob", "family": "f1", "forecast_probability": 0.0, "fee_source": "market_fee", "book_depth_notional": 100.0, "spread_bps": 10.0},
        {"cycle_id": 1, "market_id": "missing-fee", "family": "f1", "forecast_probability": 0.55, "fee_source": "missing_fee", "book_depth_notional": 100.0, "spread_bps": 10.0},
        {"cycle_id": 1, "market_id": "missing-capacity", "family": "f2", "forecast_probability": 0.55, "fee_source": "market_fee", "book_depth_notional": 0.0, "spread_bps": 10.0},
        {"cycle_id": 1, "market_id": "stale", "family": "f2", "forecast_probability": 0.55, "fee_source": "market_fee", "book_depth_notional": 100.0, "quote_age_ms": 30_000.0, "spread_bps": 10.0},
        {"cycle_id": 1, "market_id": "wide", "family": "f2", "forecast_probability": 0.55, "fee_source": "market_fee", "book_depth_notional": 100.0, "spread_bps": 1_500.0},
        {"cycle_id": 1, "market_id": "one-sided", "family": "f3", "forecast_probability": 0.55, "fee_source": "market_fee", "book_depth_notional": 100.0, "best_bid": 0.4},
        {"cycle_id": 1, "market_id": "negative", "family": "f3", "forecast_probability": 0.55, "fee_source": "market_fee", "book_depth_notional": 100.0, "spread_bps": 10.0, "ev": -0.01},
        {"cycle_id": 1, "market_id": "true-no-edge", "family": "f4", "forecast_probability": 0.55, "fee_source": "market_fee", "book_depth_notional": 100.0, "spread_bps": 10.0, "ev": 0.0, "edge_bps": 0.0},
        {"cycle_id": 1, "market_id": "positive", "family": "f4", "forecast_probability": 0.58, "fee_source": "market_fee", "book_depth_notional": 100.0, "spread_bps": 10.0, "ev": 0.02},
        {"cycle_id": 1, "market_id": "positive-plural-fees", "family": "f4", "forecast_probability": 0.58, "fees_bps": 0.0, "book_depth_notional": 100.0, "spread_bps": 10.0, "ev": 0.03},
    ]
    _write_jsonl(storage / "decision_journal.jsonl", rows)
    _write_jsonl(storage / "shadow_trade_observations.jsonl", [])

    summary = build_observe_analytics_report(storage)["decision_summary"]["ev_availability_summary"]

    assert summary["advisory_only"] is True
    assert summary["not_for_runtime_policy"] is True
    assert summary["row_count"] == 10
    assert summary["ev_complete_count"] == 4
    assert summary["positive_after_cost_count"] == 2
    assert summary["true_no_edge_count"] == 1
    assert summary["blocked_count"] == 7
    assert summary["blocker_counts"] == {
        "missing_probability": 1,
        "missing_fee": 1,
        "missing_capacity": 1,
        "stale_quote": 1,
        "too_wide_spread": 1,
        "one_sided_book": 1,
        "negative_after_cost_edge": 1,
    }
    assert summary["family_blocker_counts"]["f1"] == {"missing_probability": 1, "missing_fee": 1}
    assert summary["zero_ev_row_count"] == 8
    assert summary["zero_ev_primary_reason_counts"] == {
        "probability_unavailable": 1,
        "fee_missing_or_fallback": 1,
        "capacity_missing_or_nonpositive": 1,
        "quote_stale_or_future": 1,
        "spread_missing_or_invalid": 2,
        "after_cost_ev_nonpositive": 1,
        "true_no_edge_after_complete_evidence": 1,
    }
    assert summary["zero_ev_taxonomy_precedence"][0] == "artifact_invalid"
    assert "true_no_edge" not in summary["blocker_counts"]


def test_observe_analytics_report_fails_closed_on_missing_storage(tmp_path: Path) -> None:
    from src.reporting.observe_analytics import build_observe_analytics_report

    try:
        build_observe_analytics_report(tmp_path / "missing")
    except FileNotFoundError as exc:
        assert "decision_journal.jsonl" in str(exc)
    else:
        raise AssertionError("missing storage should fail closed")
