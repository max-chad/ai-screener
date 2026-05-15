from __future__ import annotations

import json
from collections.abc import Mapping

from src.reporting.monetization_report import (
    build_monetization_operator_report,
    main,
    render_monetization_operator_report_markdown,
)


def _segment(
    segment_id: str,
    label: str,
    *,
    action: str = "advisory_collect_more_evidence",
    sample_count: int = 100,
    evidence_count: int = 20,
    markout_30m: float = 0.0,
    markout_2h: float = 0.0,
    markout_mean_by_horizon: dict[str, float] | None = None,
    markout_count_by_horizon: dict[str, int] | None = None,
    gate_failures: list[str] | None = None,
    market_category: str = "politics",
    market_category_source: str = "polymarket_tags",
) -> dict[str, object]:
    means = markout_mean_by_horizon or {"30m": markout_30m, "2h": markout_2h}
    counts = markout_count_by_horizon or {horizon: evidence_count for horizon in means}
    return {
        "segment_id": segment_id,
        "profitability_label": label,
        "market_category": market_category,
        "market_category_source": market_category_source,
        "recommended_action": action,
        "sample_count": sample_count,
        "resolved_or_markout_sample_count": evidence_count,
        "resolved_count": 0,
        "entry_edge_mean_bps": 12.5,
        "net_pnl_mean": None,
        "net_pnl_median": None,
        "gate_failures": gate_failures or ["lower_confidence_bound_net_pnl"],
        "markout_observed_count_by_horizon": counts,
        "markout_mean_bps_by_horizon": means,
    }


def _artifact(
    cycle_id: int,
    segments: list[dict[str, object]],
    *,
    candidate_evidence: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "cycle_id": cycle_id,
        "execution_mode": "paper",
        "executor_dry_run": True,
        "live_submit_attempts_in_cycle": 0,
        "executions_submitted": 0,
        "live_allowed": 0,
        "scanned_hypotheses": 1000 + cycle_id,
        "promoted": 0,
        "monitored": 10,
        "rejected": 990 + cycle_id,
        "candidate_evidence": candidate_evidence or [],
        "candidate_evidence_available": bool(candidate_evidence),
        "candidate_evidence_count": len(candidate_evidence or []),
        "monetization_scorecard_version": 1,
        "monetization_advisory_only": True,
        "monetization_not_for_runtime_policy": True,
        "monetization_candidate_segments": segments,
        "monetization_live_readiness_blockers": ["execution_mode_not_live_canary", "kill_switch_enabled"],
        "category_rollups": [
            {
                "market_category": "politics",
                "market_category_source": "polymarket_tags",
                "replay_fill_qualified_count": 4,
                "independent_cycle_count": 4,
                "independent_day_count": 1,
                "market_family_count": 1,
                "advisory_only": True,
                "not_for_runtime_policy": True,
            }
        ],
    }


def _execution_replay_row(
    *,
    cycle_id: int,
    family: str,
    fill_ratio: float,
    requested_notional: float = 12.0,
    net_markout_by_horizon: dict[str, float] | None = None,
    net_resolution_pnl: float | None = None,
    resolved_win_loss: str = "win",
) -> dict[str, object]:
    executable_notional = requested_notional * fill_ratio
    row = {
        "execution_replay_version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "legacy_advisory": False,
        "cycle_id": cycle_id,
        "candidate_key": f"candidate-{cycle_id}",
        "case_id": f"case-{cycle_id}",
        "market_id": "mkt",
        "token_id": "tok",
        "family": family,
        "trade_side": "buy",
        "source_event_type": "observation",
        "source_observation_status": "observed",
        "order_identity": f"shadow-replay:case-{cycle_id}",
        "run_id": "test-run",
        "quote_timestamp": 100.0,
        "receive_timestamp": 101.0,
        "bid_levels_used": [],
        "ask_levels_used": [[0.5, executable_notional / 0.5]] if executable_notional > 0.0 else [],
        "intended_notional": requested_notional,
        "fee_source": "explicit_fee_bps",
        "capacity_source": "ask_book_levels",
        "adverse_selection_source": "quote_timestamp_vs_receive_timestamp",
        "requested_notional": requested_notional,
        "executable_notional": executable_notional,
        "unfilled_notional": requested_notional - executable_notional,
        "fill_ratio": fill_ratio,
        "average_fill_price": 0.5,
        "levels_consumed": 1,
        "capacity_notional": 100.0,
        "fee_bps": 5.0,
        "fee_notional": requested_notional * 5.0 / 10000,
        "spread_slippage_bps": 1.0,
        "quote_age_seconds": 1.0,
        "status": "full",
        "reasons": [],
        "fill_qualified": True,
        "markout_eligible": True,
    }
    if net_markout_by_horizon is not None:
        row["net_markout_after_entry_cost_bps_by_horizon"] = net_markout_by_horizon
        row["observed_markout_bps_by_horizon"] = {
            horizon: value + 6.0 for horizon, value in net_markout_by_horizon.items()
        }
        row["markout_status_by_horizon"] = {horizon: "observed" for horizon in net_markout_by_horizon}
        row["observed_markout_horizon_count"] = len(net_markout_by_horizon)
    if net_resolution_pnl is not None:
        row["resolution_status"] = "resolved"
        row["resolution_price"] = 1.0 if resolved_win_loss == "win" else 0.0
        row["resolved_win_loss"] = resolved_win_loss
        row["gross_resolution_pnl"] = net_resolution_pnl + 0.05
        row["net_resolution_pnl"] = net_resolution_pnl
        row["outcome_source"] = "fixture-outcome-feed"
        row["outcome_checked_ts"] = 1000.0 + cycle_id
    return row


def _execution_replay_artifact(cycle_id: int, rows: list[dict[str, object]]) -> dict[str, object]:
    return {
        "schema_version": 1,
        "schema_name": "shadow_execution_replay_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "cycle_id": cycle_id,
        "execution_replay_version": 1,
        "row_count": len(rows),
        "rows": rows,
    }


def _strategy_family_contract(family: str) -> dict[str, object]:
    normalized = family.removeprefix("family:")
    return {
        "family": family,
        "family_id": f"family:{normalized}",
        "signal_definition": "positive after-cost EV from complete advisory evidence",
        "data_requirements": ("trusted_probability", "fresh_quote", "cost_capacity", "oos_forecast"),
        "entry_rule": "candidate only after allowlist review and complete evidence gates",
        "exit_or_markout_rule": "deprioritize when EV decays, forecast is harmful, or resolution risk rises",
        "cost_model": "spread + fee + slippage/capacity model",
        "capacity_model": "book-depth bounded simulated notional only",
        "known_failure_modes": ("stale_quotes", "forecast_leakage", "resolution_ambiguity", "thin_book"),
        "oos_test": "time-ordered holdout with leakage checks",
        "promotion_gate": "human review required before any policy/runtime change",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _ev_candidate_row(
    family: str,
    net_ev_bps: float,
) -> dict[str, object]:
    return {
        "family": family,
        "expected_value_diagnostics": {
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "probability_ev_available": True,
            "economics_evidence_complete": True,
            "quote_freshness_ready": True,
            "net_ev_bps": net_ev_bps,
            "positive_after_cost": net_ev_bps > 0,
            "forecast_brier_score": 0.35,
            "forecast_baseline_brier_score": 0.45,
            "forecast_log_loss": 0.75,
            "forecast_baseline_log_loss": 0.9,
            "calibration_error": 0.05,
            "forecast_metric_sample_count": 10,
            "calibration_bucket_count": 2,
            "forecast_metrics_advisory_only": True,
            "forecast_metrics_not_for_runtime_policy": True,
            "forecast_evaluation_mode": "out_of_sample",
            "forecast_split_mode": "out_of_sample",
            "time_split_mode": "out_of_sample",
            "train_window_end_cycle_id": 1,
            "evaluation_cycle_id": 2,
            "leakage_check_passed": True,
            "leak_check_passed": True,
            "semantic_ambiguity_blocked": False,
            "semantic_ambiguity_score": 0.1,
            "semantic_risk_score": 0.1,
            "resolution_risk_score": 0.1,
            "resolution_ambiguity_level": "low",
            "resolution_risk_label": "low",
            "forecast_quality_label": "forecast_positive",
        },
    }


def _phase5_complete_regime_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "segment_id": "family:momentum_exhaustion_reversal",
        "liquidity": "high",
        "volatility": "medium",
        "time_to_resolution": "near_resolution",
        "event_context": "major_news_event",
        "spread": "tight_spread",
        "freshness_risk": "normal_freshness",
        "venue_overlap": "direct_cross_venue_overlap",
        "complete_evidence": True,
        "positive_after_cost": True,
        "fee_provenance_ready": True,
        "quote_freshness_ready": True,
        "capacity_ready": True,
        "fill_qualified_replay_count": 3,
        "after_cost_ev_ready_count": 3,
        "net_after_cost_ev_bps": 12.5,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
    }
    row.update(overrides)
    return row


def _phase5_complete_leaderboard_controls(**overrides: object) -> dict[str, object]:
    controls: dict[str, object] = {
        "pre_registered_segment_definitions": True,
        "train_observe_holdout_separation": True,
        "frozen_metrics_before_evaluation": True,
        "no_losing_row_removal_after_inspection": True,
        "all_tested_segments_reported": True,
        "multiple_hypothesis_warning": True,
        "minimum_sample_size_per_segment": True,
        "uncertainty_interval_reported": True,
        "oos_expiry_or_refresh_policy": True,
        "excluded_row_notes_complete": True,
        "holdout_positive_after_cost_complete_evidence": True,
        "advisory_only": True,
        "paper_only": True,
        "not_for_runtime_policy": True,
    }
    controls.update(overrides)
    return controls


def test_monetization_operator_report_rolls_up_labels_and_safety() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                10,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "insufficient_evidence",
                        markout_30m=30.0,
                        markout_2h=25.0,
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        markout_30m=80.0,
                        markout_2h=-500.0,
                    ),
                ],
            ),
            _artifact(
                11,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        action="advisory_watch_positive_edge",
                        sample_count=180,
                        evidence_count=80,
                        markout_30m=70.0,
                        markout_2h=45.0,
                        gate_failures=["live_readiness_clear"],
                    ),
                    _segment(
                        "family:orderbook_imbalance_reversion",
                        "negative_edge_kill",
                        action="advisory_kill_negative_edge",
                        sample_count=250,
                        evidence_count=140,
                        markout_30m=-35.0,
                        markout_2h=-60.0,
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        sample_count=300,
                        evidence_count=120,
                        markout_30m=90.0,
                        markout_2h=-450.0,
                    ),
                ],
            ),
        ]
    )

    payload = report.to_dict()

    assert payload["version"] == 1
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["cycle_ids"] == [10, 11]
    assert payload["safety"]["live_submit_attempts_in_cycle"] == 0
    assert payload["safety"]["executions_submitted"] == 0
    assert payload["action_plan"]["live_canary_allowed"] is False
    assert "do_not_enable_live_from_report" in payload["action_plan"]["blockers"]

    assert payload["positive_watch_segments"] == ["family:momentum_exhaustion_reversal"]
    assert payload["negative_edge_segments"] == ["family:orderbook_imbalance_reversion"]
    assert "family:spread_dislocation_mean_reversion" in payload["noisy_monitor_segments"]

    by_segment = {row["segment_id"]: row for row in payload["segments"]}
    momentum = by_segment["family:momentum_exhaustion_reversal"]
    assert momentum["latest_label"] == "positive_watch"
    assert momentum["label_counts"] == {"insufficient_evidence": 1, "positive_watch": 1}
    assert momentum["latest_markout_mean_bps_by_horizon"]["2h"] == 45.0

    spread = by_segment["family:spread_dislocation_mean_reversion"]
    assert spread["latest_label"] == "noisy_monitor"
    assert spread["trend_flags"] == ["decays_after_30m"]
    assert spread["latest_gate_failures"] == ["lower_confidence_bound_net_pnl"]


def test_monetization_report_adds_execution_replay_oos_empty_summary_when_missing_artifacts() -> None:
    report = build_monetization_operator_report(
        [_artifact(10, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])]
    )
    payload = report.to_dict()

    assert payload["execution_replay_oos_cycle_ids"] == []
    assert payload["execution_replay_oos_cycle_count"] == 0
    assert payload["execution_replay_oos_family_count"] == 0
    assert payload["execution_replay_oos_family_label_counts"] == {}
    assert payload["execution_replay_oos_insufficient_family_count"] == 0
    assert payload["execution_replay_oos_artifact_count"] == 0
    assert payload["execution_replay_oos_artifact_loaded_row_count"] == 0
    assert payload["execution_replay_oos_artifact_skipped_row_count"] == 0
    assert payload["execution_replay_oos_evidence_complete"] is False
    assert payload["execution_replay_oos_advisory_only"] is True
    assert payload["execution_replay_oos_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_paper_evidence_gate_counts"] == {}
    assert payload["execution_replay_oos_paper_candidate_watch_family_count"] == 0
    assert payload["execution_replay_oos_paper_evidence_gate_advisory_only"] is True
    assert payload["execution_replay_oos_paper_evidence_gate_not_for_runtime_policy"] is True


def test_monetization_report_markdown_is_operator_readable() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                12,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        action="advisory_watch_positive_edge",
                        markout_30m=72.0,
                        markout_2h=40.0,
                    ),
                ],
            )
        ]
    )

    markdown = render_monetization_operator_report_markdown(report)

    assert "Monetization operator report" in markdown
    assert "candidate_live_canary: 0" in markdown
    assert "positive_watch: 1" in markdown
    assert "family:momentum_exhaustion_reversal" in markdown
    assert "do_not_enable_live_from_report" in markdown


def test_monetization_report_markdown_warns_sparse_taxonomy_is_not_proof() -> None:
    report = build_monetization_operator_report(
        [_artifact(12, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])],
        phase3_governance_summary={
            "phase3_governance_advisory_only": True,
            "phase3_governance_not_for_runtime_policy": True,
            "phase3_family_governance_rows": [
                {
                    "family": "momentum_exhaustion_reversal",
                    "governance_label": "advisory_positive_watch",
                    "strategy_taxonomy_label": "high_conviction_sparse",
                    "operator_caution_notes": [
                        "leaderboard_pnl_is_taxonomy_not_proof",
                        "positive_result_is_sparse_high_conviction_anecdote",
                        "positive_result_dominated_by_single_category",
                    ],
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                }
            ],
            "phase3_advisory_allowlist_review_families": [],
            "phase3_advisory_kill_review_families": [],
            "phase3_advisory_suppressed_families": [],
            "phase3_advisory_watch_families": ["momentum_exhaustion_reversal"],
            "phase3_insufficient_evidence_families": [],
        },
    )

    markdown = render_monetization_operator_report_markdown(report)

    assert "Phase 3 leaderboard caution notes:" in markdown
    assert "momentum_exhaustion_reversal: taxonomy=high_conviction_sparse" in markdown
    assert "leaderboard_pnl_is_taxonomy_not_proof" in markdown
    assert "positive_result_is_sparse_high_conviction_anecdote" in markdown
    assert "advisory-only; not runtime policy" in markdown


def test_monetization_report_adds_advisory_out_of_sample_stability() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                13,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        evidence_count=80,
                        markout_mean_by_horizon={"30m": 20.0, "2h": 10.0},
                        markout_count_by_horizon={"30m": 80, "2h": 80},
                        gate_failures=["live_readiness_clear"],
                    )
                ],
            ),
            _artifact(
                14,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        evidence_count=90,
                        markout_mean_by_horizon={"30m": 25.0, "2h": 12.0},
                        markout_count_by_horizon={"30m": 90, "2h": 90},
                        gate_failures=["live_readiness_clear"],
                    )
                ],
            ),
            _artifact(
                15,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        evidence_count=100,
                        markout_mean_by_horizon={"30m": 30.0, "2h": 15.0},
                        markout_count_by_horizon={"30m": 100, "2h": 100},
                        gate_failures=["live_readiness_clear"],
                    )
                ],
            ),
        ]
    )

    payload = report.to_dict()
    [stability] = payload["out_of_sample_stability"]

    assert payload["out_of_sample_stability_version"] == 1
    assert payload["out_of_sample_stability_advisory_only"] is True
    assert payload["out_of_sample_stability_not_for_runtime_policy"] is True
    assert stability["segment_id"] == "family:momentum_exhaustion_reversal"
    assert stability["stability_label"] == "stable_positive"
    assert stability["best_exit_horizon"] == "30m"
    assert stability["window_cycle_ids"] == [13, 14, 15]
    assert stability["window_net_markout_bps"] == [15.0, 20.0, 25.0]
    assert stability["positive_window_count"] == 3
    assert stability["windows_not_decaying"] is True
    assert stability["advisory_only"] is True
    assert stability["not_for_runtime_policy"] is True

    markdown = render_monetization_operator_report_markdown(report)
    assert "Out-of-sample stability:" in markdown
    assert "family:momentum_exhaustion_reversal: stable_positive" in markdown


def test_monetization_report_blocks_decaying_positive_out_of_sample_windows() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                16,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        markout_mean_by_horizon={"30m": 50.0},
                        markout_count_by_horizon={"30m": 80},
                        gate_failures=["live_readiness_clear"],
                    )
                ],
            ),
            _artifact(
                17,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        markout_mean_by_horizon={"30m": 40.0},
                        markout_count_by_horizon={"30m": 80},
                        gate_failures=["live_readiness_clear"],
                    )
                ],
            ),
            _artifact(
                18,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "positive_watch",
                        markout_mean_by_horizon={"30m": 30.0},
                        markout_count_by_horizon={"30m": 80},
                        gate_failures=["live_readiness_clear"],
                    )
                ],
            ),
        ]
    )

    [stability] = report.to_dict()["out_of_sample_stability"]

    assert stability["window_net_markout_bps"] == [45.0, 35.0, 25.0]
    assert stability["positive_window_count"] == 3
    assert stability["windows_not_decaying"] is False
    assert stability["stability_label"] == "negative_or_decaying"
    assert "decaying_positive_windows" in stability["stability_blockers"]
    assert stability["not_for_runtime_policy"] is True


def test_monetization_report_flags_unexpected_live_activity() -> None:
    bad_artifact = _artifact(
        13,
        [_segment("family:orderbook_imbalance_reversion", "negative_edge_kill")],
    )
    bad_artifact["live_submit_attempts_in_cycle"] = 2
    bad_artifact["executions_submitted"] = 1
    bad_artifact["live_allowed"] = 3

    report = build_monetization_operator_report([bad_artifact])

    blockers = set(report.to_dict()["action_plan"]["blockers"])
    assert "unexpected_live_submit_attempts_detected" in blockers
    assert "unexpected_executions_submitted_detected" in blockers
    assert "unexpected_live_allowed_detected" in blockers
    assert report.to_dict()["action_plan"]["live_canary_allowed"] is False


def test_monetization_report_surfaces_artifact_readiness_blocker_summaries() -> None:
    first = _artifact(19, [_segment("family:blocked-a", "positive_watch")])
    first.update(
        {
            "profitability_live_readiness_blockers": [
                " runtime_heartbeat_unknown ",
                "legacy_transport_active",
            ],
            "profitability_live_readiness_blocked_families": ["family:blocked-a"],
            "profitability_live_readiness_blocked_family_count": 1,
            "profitability_live_readiness_blocker_family_counts": {
                "runtime_heartbeat_unknown": 1,
                "legacy_transport_active": 1,
            },
            "window_stability_live_readiness_blockers": ["runtime_heartbeat_unknown"],
            "window_stability_live_readiness_blocked_families": ["family:blocked-a"],
            "window_stability_live_readiness_blocked_family_count": 1,
            "window_stability_live_readiness_blocker_family_counts": {
                "runtime_heartbeat_unknown": 1,
            },
        }
    )
    second = _artifact(20, [_segment("family:blocked-b", "positive_watch")])
    second.update(
        {
            "profitability_live_readiness_blockers": [
                "runtime_heartbeat_unknown",
                "capacity_probe_unavailable",
            ],
            "profitability_live_readiness_blocked_families": ["family:blocked-b"],
            "profitability_live_readiness_blocked_family_count": 1,
            "profitability_live_readiness_blocker_family_counts": {
                "runtime_heartbeat_unknown": 1,
                "capacity_probe_unavailable": 1,
            },
            "window_stability_live_readiness_blockers": [
                "legacy_transport_active",
                "capacity_probe_unavailable",
            ],
            "window_stability_live_readiness_blocked_families": ["family:blocked-b"],
            "window_stability_live_readiness_blocked_family_count": 1,
            "window_stability_live_readiness_blocker_family_counts": {
                "legacy_transport_active": 1,
                "capacity_probe_unavailable": 1,
            },
        }
    )

    report = build_monetization_operator_report([first, second])
    payload = report.to_dict()
    diagnostics = payload["readiness_blocker_diagnostics"]

    assert payload["readiness_blocker_diagnostics_version"] == 1
    assert payload["readiness_blocker_diagnostics_advisory_only"] is True
    assert payload["readiness_blocker_diagnostics_not_for_runtime_policy"] is True
    assert diagnostics["profitability_live_readiness_blockers"] == [
        "capacity_probe_unavailable",
        "legacy_transport_active",
        "runtime_heartbeat_unknown",
    ]
    assert diagnostics["profitability_live_readiness_blocked_families"] == [
        "family:blocked-a",
        "family:blocked-b",
    ]
    assert diagnostics["profitability_live_readiness_blocked_family_count"] == 2
    assert diagnostics["profitability_live_readiness_blocker_family_counts"] == {
        "capacity_probe_unavailable": 1,
        "legacy_transport_active": 1,
        "runtime_heartbeat_unknown": 2,
    }
    assert diagnostics["window_stability_live_readiness_blockers"] == [
        "capacity_probe_unavailable",
        "legacy_transport_active",
        "runtime_heartbeat_unknown",
    ]
    assert diagnostics["window_stability_live_readiness_blocked_families"] == [
        "family:blocked-a",
        "family:blocked-b",
    ]
    assert diagnostics["window_stability_live_readiness_blocked_family_count"] == 2
    assert diagnostics["window_stability_live_readiness_blocker_family_counts"] == {
        "capacity_probe_unavailable": 1,
        "legacy_transport_active": 1,
        "runtime_heartbeat_unknown": 1,
    }
    assert "runtime_heartbeat_unknown" in payload["action_plan"]["blockers"]
    assert payload["development_status"]["readiness_blocker_families"] == [
        "family:blocked-a",
        "family:blocked-b",
    ]
    assert payload["development_status"]["readiness_blockers"] == [
        "capacity_probe_unavailable",
        "legacy_transport_active",
        "runtime_heartbeat_unknown",
    ]
    assert "readiness_blockers_prevent_live_canary" in payload["development_status"]["primary_bottlenecks"]
    assert "resolve_readiness_blockers_before_canary_review" in payload["development_status"]["operator_todos"]
    assert payload["development_status"]["next_engineering_slice"] == "resolve_readiness_blockers_before_canary_review"

    markdown = render_monetization_operator_report_markdown(report)
    assert "Readiness blocker diagnostics:" in markdown
    assert "profitability blocked families: 2" in markdown
    assert "window-stability blocked families: 2" in markdown
    assert "runtime_heartbeat_unknown" in markdown


def test_monetization_report_builds_readiness_blocker_resolution_queue_from_artifacts() -> None:
    first = _artifact(19, [_segment("family:blocked-a", "positive_watch")])
    first.update(
        {
            "target_adapter_runtime_enabled": True,
            "profitability_live_readiness_blockers": [
                "runtime_heartbeat_unknown",
                "legacy_transport_active",
            ],
            "profitability_live_readiness_blocked_families": ["family:blocked-a"],
            "profitability_live_readiness_blocker_family_counts": {
                "runtime_heartbeat_unknown": 1,
                "legacy_transport_active": 1,
            },
            "window_stability_live_readiness_blockers": ["runtime_heartbeat_unknown"],
            "window_stability_live_readiness_blocked_families": ["family:blocked-a"],
            "window_stability_live_readiness_blocker_family_counts": {
                "runtime_heartbeat_unknown": 1,
            },
        }
    )
    second = _artifact(20, [_segment("family:blocked-b", "positive_watch")])
    second.update(
        {
            "target_adapter_runtime_enabled": False,
            "profitability_live_readiness_blockers": [
                "runtime_heartbeat_unknown",
                "capacity_probe_unavailable",
            ],
            "profitability_live_readiness_blocked_families": ["family:blocked-b"],
            "profitability_live_readiness_blocker_family_counts": {
                "runtime_heartbeat_unknown": 1,
                "capacity_probe_unavailable": 1,
            },
            "window_stability_live_readiness_blockers": [
                "legacy_transport_active",
                "capacity_probe_unavailable",
            ],
            "window_stability_live_readiness_blocked_families": ["family:blocked-b"],
            "window_stability_live_readiness_blocker_family_counts": {
                "legacy_transport_active": 1,
                "capacity_probe_unavailable": 1,
            },
        }
    )

    report = build_monetization_operator_report([first, second])
    payload = report.to_dict()
    queue = payload["readiness_blocker_resolution_queue"]

    assert payload["readiness_blocker_resolution_queue_version"] == 1
    assert payload["readiness_blocker_resolution_queue_advisory_only"] is True
    assert payload["readiness_blocker_resolution_queue_not_for_runtime_policy"] is True
    assert [row["blocker"] for row in queue] == [
        "runtime_heartbeat_unknown",
        "capacity_probe_unavailable",
        "legacy_transport_active",
    ]
    heartbeat = queue[0]
    assert heartbeat == {
        "blocker": "runtime_heartbeat_unknown",
        "source_sections": ["profitability", "window_stability"],
        "profitability_blocked_family_count": 2,
        "window_stability_blocked_family_count": 1,
        "total_blocked_family_count": 3,
        "resolution_action": "investigate_artifact_readiness_blocker_source",
        "canary_policy_effect": "blocks_canary_review_only",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }
    assert payload["development_status"]["top_readiness_blocker"] == "runtime_heartbeat_unknown"
    assert payload["development_status"]["top_readiness_blocker_source_sections"] == [
        "profitability",
        "window_stability",
    ]
    assert payload["development_status"]["top_readiness_blocker_resolution_action"] == (
        "investigate_artifact_readiness_blocker_source"
    )
    assert payload["development_status"]["readiness_blocker_resolution_queue_size"] == 3
    assert payload["development_status"]["latest_target_adapter_runtime_gate_status"] == "disabled"
    assert payload["development_status"]["target_adapter_runtime_enabled_cycles"] == 1
    assert payload["development_status"]["target_adapter_runtime_disabled_cycles"] == 1
    assert payload["target_runtime_gate_diagnostics_version"] == 1
    assert payload["target_runtime_gate_diagnostics_advisory_only"] is True
    assert payload["target_runtime_gate_diagnostics_not_for_runtime_policy"] is True
    assert payload["target_runtime_gate_diagnostics"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "source": "cycle_target_adapter_runtime_enabled_v1",
        "cycles_with_target_adapter_runtime_enabled": 1,
        "cycles_with_target_adapter_runtime_disabled": 1,
        "cycles_missing_target_adapter_runtime_gate": 0,
        "latest_target_adapter_runtime_enabled": False,
        "latest_target_adapter_runtime_gate_status": "disabled",
    }

    markdown = render_monetization_operator_report_markdown(report)
    assert "Readiness blocker resolution queue:" in markdown
    assert "runtime_heartbeat_unknown" in markdown
    assert "sources=profitability,window_stability" in markdown
    assert "action=investigate_artifact_readiness_blocker_source" in markdown
    assert "- top_readiness_blocker: runtime_heartbeat_unknown" in markdown
    assert "- top_readiness_blocker_action: investigate_artifact_readiness_blocker_source" in markdown
    assert "- latest_target_adapter_runtime_gate_status: disabled" in markdown
    assert "Target runtime gate diagnostics:" in markdown
    assert "- latest_target_adapter_runtime_gate_status: disabled" in markdown
    assert "- enabled_cycles: 1" in markdown
    assert "- disabled_cycles: 1" in markdown
    assert "advisory-only; not runtime policy" in markdown


def test_monetization_report_surfaces_canary_evidence_manifest_diagnostics() -> None:
    cycle = _artifact(31, [_segment("family:canary", "positive_watch")])
    cycle["target_adapter_runtime_enabled"] = True
    manifest = {
        "schema_version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "cycle_id": 31,
        "execution_mode": "live_canary",
        "executor_dry_run": True,
        "target_adapter_runtime_enabled": True,
        "preflight_operationally_ready": True,
        "preflight_blockers": [],
        "preflight_artifact_path": "/tmp/artifacts/preflight-31.json",
        "cycle_artifact_path": "/tmp/artifacts/cycle-31.json",
        "cycle_artifact_validated": True,
        "preflight_artifact_validated": True,
    }

    report = build_monetization_operator_report([cycle], canary_evidence_manifests=[manifest])
    payload = report.to_dict()

    assert payload["canary_evidence_manifest_diagnostics_version"] == 1
    assert payload["canary_evidence_manifest_diagnostics_advisory_only"] is True
    assert payload["canary_evidence_manifest_diagnostics_not_for_runtime_policy"] is True
    assert payload["canary_evidence_manifest_diagnostics"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "source": "canary_evidence_manifest_v1",
        "manifest_count": 1,
        "manifest_cycle_ids": [31],
        "latest_manifest_cycle_id": 31,
        "latest_target_adapter_runtime_enabled": True,
        "latest_preflight_operationally_ready": True,
        "latest_cycle_artifact_validated": True,
        "latest_preflight_artifact_validated": True,
        "latest_preflight_blockers": [],
        "latest_manifest_path": "<memory:0>",
        "latest_preflight_artifact_path": "/tmp/artifacts/preflight-31.json",
        "latest_cycle_artifact_path": "/tmp/artifacts/cycle-31.json",
        "latest_loaded_cycle_id": 31,
        "cycle_ids_without_canary_evidence_manifest": [],
        "manifest_cycle_ids_without_loaded_cycle_artifact": [],
        "latest_manifest_matches_latest_cycle": True,
    }
    assert payload["development_status"]["canary_evidence_manifest_count"] == 1
    assert payload["development_status"]["latest_canary_evidence_cycle_id"] == 31
    assert payload["development_status"]["latest_canary_evidence_preflight_ready"] is True

    markdown = render_monetization_operator_report_markdown(report)
    assert "Canary evidence manifest diagnostics:" in markdown
    assert "- manifest_count: 1" in markdown
    assert "- latest_manifest_cycle_id: 31" in markdown
    assert "- latest_preflight_operationally_ready: true" in markdown
    assert "- latest_target_adapter_runtime_enabled: true" in markdown
    assert "- advisory-only; not runtime policy" in markdown


def test_monetization_report_flags_canary_evidence_manifest_cycle_coverage_gaps() -> None:
    cycles = [
        _artifact(50, [_segment("family:covered", "positive_watch")]),
        _artifact(51, [_segment("family:missing-manifest", "positive_watch")]),
    ]
    manifests = [
        {
            "schema_version": 1,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "cycle_id": 50,
            "execution_mode": "live_canary",
            "executor_dry_run": True,
            "target_adapter_runtime_enabled": True,
            "preflight_operationally_ready": True,
            "preflight_blockers": [],
            "preflight_artifact_path": "/tmp/artifacts/preflight-50.json",
            "cycle_artifact_path": "/tmp/artifacts/cycle-50.json",
            "cycle_artifact_validated": True,
            "preflight_artifact_validated": True,
        },
        {
            "schema_version": 1,
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "cycle_id": 52,
            "execution_mode": "live_canary",
            "executor_dry_run": True,
            "target_adapter_runtime_enabled": True,
            "preflight_operationally_ready": True,
            "preflight_blockers": [],
            "preflight_artifact_path": "/tmp/artifacts/preflight-52.json",
            "cycle_artifact_path": "/tmp/artifacts/cycle-52.json",
            "cycle_artifact_validated": True,
            "preflight_artifact_validated": True,
        },
    ]

    report = build_monetization_operator_report(cycles, canary_evidence_manifests=manifests)
    diagnostics = report.to_dict()["canary_evidence_manifest_diagnostics"]

    assert diagnostics["cycle_ids_without_canary_evidence_manifest"] == [51]
    assert diagnostics["manifest_cycle_ids_without_loaded_cycle_artifact"] == [52]
    assert diagnostics["latest_manifest_matches_latest_cycle"] is False
    assert diagnostics["latest_loaded_cycle_id"] == 51
    development_status = report.to_dict()["development_status"]
    assert development_status["canary_evidence_manifest_coverage_gap_count"] == 2
    assert "canary_evidence_manifest_coverage_gap" in development_status["primary_bottlenecks"]
    assert "reconcile_canary_evidence_manifest_coverage" in development_status["operator_todos"]
    assert development_status["next_engineering_slice"] == "reconcile_canary_evidence_manifest_coverage"

    markdown = render_monetization_operator_report_markdown(report)
    assert "- cycles_missing_manifest: 51" in markdown
    assert "- manifests_without_cycle: 52" in markdown
    assert "- latest_manifest_matches_latest_cycle: false" in markdown


def test_monetization_report_cli_loads_canary_evidence_manifests(tmp_path, capsys) -> None:
    cycle = _artifact(41, [_segment("family:cli", "positive_watch")])
    cycle["target_adapter_runtime_enabled"] = True
    (tmp_path / "cycle-41.json").write_text(json.dumps(cycle), encoding="utf-8")
    (tmp_path / "canary-evidence-41.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "cycle_id": 41,
                "execution_mode": "live_canary",
                "executor_dry_run": True,
                "target_adapter_runtime_enabled": True,
                "preflight_operationally_ready": True,
                "preflight_blockers": [],
                "preflight_artifact_path": str(tmp_path / "preflight-41.json"),
                "cycle_artifact_path": str(tmp_path / "cycle-41.json"),
                "cycle_artifact_validated": True,
                "preflight_artifact_validated": True,
            }
        ),
        encoding="utf-8",
    )

    assert main([str(tmp_path), "--latest-n", "1", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["canary_evidence_manifest_diagnostics"]["manifest_count"] == 1
    assert payload["canary_evidence_manifest_diagnostics"]["latest_manifest_cycle_id"] == 41
    assert payload["canary_evidence_manifest_diagnostics"]["latest_preflight_operationally_ready"] is True


def test_monetization_report_cli_loads_execution_replay_oos_summary(tmp_path, capsys) -> None:
    (tmp_path / "cycle-50.json").write_text(
        json.dumps(_artifact(50, [_segment("family:cli", "positive_watch")])),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-50.json").write_text(
        json.dumps(
            _execution_replay_artifact(
                50,
                [
                    _execution_replay_row(
                        cycle_id=50,
                        family="family:cli",
                        fill_ratio=1.0,
                        net_markout_by_horizon={"5m": 8.0, "2h": -2.0},
                        net_resolution_pnl=1.25,
                        resolved_win_loss="win",
                    )
                ],
            )
        ),
        encoding="utf-8",
    )
    (tmp_path / "cycle-51.json").write_text(
        json.dumps(_artifact(51, [_segment("family:cli", "positive_watch")])),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-51.json").write_text(
        json.dumps(
            _execution_replay_artifact(
                51,
                [
                    _execution_replay_row(
                        cycle_id=51,
                        family="family:cli",
                        fill_ratio=1.0,
                        net_markout_by_horizon={"5m": 12.0, "2h": 2.0},
                        net_resolution_pnl=-0.25,
                        resolved_win_loss="loss",
                    )
                ],
            )
        ),
        encoding="utf-8",
    )

    assert main([str(tmp_path), "--latest-n", "2", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["execution_replay_oos_cycle_ids"] == [50, 51]
    assert payload["execution_replay_oos_cycle_count"] == 2
    assert payload["execution_replay_oos_family_count"] == 1
    assert payload["execution_replay_oos_artifact_count"] == 2
    assert payload["execution_replay_oos_artifact_loaded_row_count"] == 2
    assert payload["execution_replay_oos_artifact_declared_row_count"] == 2
    assert payload["execution_replay_oos_artifact_skipped_row_count"] == 0
    assert payload["execution_replay_oos_artifact_row_counter_mismatch"] is False
    assert payload["execution_replay_oos_evidence_complete"] is True
    assert payload["execution_replay_oos_family_label_counts"] == {"stable_positive": 1}
    assert payload["execution_replay_oos_paper_evidence_gate_counts"] == {"blocked_or_insufficient": 1}
    assert payload["execution_replay_oos_paper_candidate_watch_family_count"] == 0
    assert payload["execution_replay_oos_cost_adjusted_markout_family_count"] == 1
    assert payload["execution_replay_oos_cost_adjusted_markout_advisory_only"] is True
    assert payload["execution_replay_oos_cost_adjusted_markout_not_for_runtime_policy"] is True
    assert len(payload["execution_replay_oos_top_family_rollups"]) == 1
    assert payload["execution_replay_oos_top_family_rollups"][0]["family"] == "family:cli"
    assert payload["execution_replay_oos_top_family_rollups"][0]["execution_quality_label"] == "stable_positive"
    assert payload["execution_replay_oos_top_family_rollups"][0]["paper_evidence_label"] == "blocked_or_insufficient"
    assert payload["execution_replay_oos_top_family_rollups"][0]["paper_evidence_blockers"] == [
        "min_cycle_count",
        "min_holdout_row_count",
    ]
    assert payload["execution_replay_oos_top_family_rollups"][0]["observed_markout_count_by_horizon"] == {
        "2h": 2,
        "5m": 2,
    }
    assert payload["execution_replay_oos_top_family_rollups"][0][
        "mean_net_markout_after_entry_cost_bps_by_horizon"
    ] == {"2h": 0.0, "5m": 10.0}
    assert payload["execution_replay_oos_top_family_rollups"][0]["best_net_markout_horizon"] == "5m"
    assert payload["execution_replay_oos_top_family_rollups"][0]["best_net_markout_after_entry_cost_bps"] == 10.0
    assert payload["execution_replay_oos_resolved_outcome_family_count"] == 1
    assert payload["execution_replay_oos_resolution_profitability_label_counts"] == {"positive_resolution_watch": 1}
    assert payload["execution_replay_oos_segment_scorecard_label_counts"] == {"blocked_or_insufficient_segment_evidence": 1}
    assert payload["execution_replay_oos_family_suppression_label_counts"] == {"monitor_only_pending_clean_replay": 1}
    assert payload["execution_replay_oos_survival_label_counts"] == {
        "blocked_negative_after_cost": 1,
        "closeout_positive": 1,
    }
    assert payload["execution_replay_oos_survival_blocker_counts"] == {"negative_after_cost_evidence": 1}
    assert payload["execution_replay_oos_survival_blocker_advisory_only"] is True
    assert payload["execution_replay_oos_survival_blocker_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_survival_funnel_counts"] == {
        "raw_candidate_rows": 2,
        "observed_quote_or_replay_evidence": 2,
        "quote_checked": 2,
        "book_walk_fill_qualified": 2,
        "markout_observed": 2,
        "positive_markout_after_cost": 2,
        "closeout_resolved_after_markout": 2,
        "positive_closeout_after_markout": 1,
    }
    assert payload["execution_replay_oos_survival_funnel_rates"] == {
        "observed_quote_or_replay_evidence_rate": 1.0,
        "quote_checked_rate": 1.0,
        "book_walk_fill_qualified_rate": 1.0,
        "markout_observed_rate": 1.0,
        "positive_markout_after_cost_rate": 1.0,
        "closeout_resolved_after_markout_rate": 1.0,
        "positive_closeout_after_markout_rate": 0.5,
    }
    assert payload["execution_replay_oos_survival_stage_skip_blocker_counts"] == {}
    assert payload["execution_replay_oos_survival_funnel_advisory_only"] is True
    assert payload["execution_replay_oos_survival_funnel_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_survival_label_rollups"] == [
        {
            "family": "family:cli",
            "category": "unknown",
            "source": "observation",
            "row_count": 2,
            "label_counts": {"blocked_negative_after_cost": 1, "closeout_positive": 1},
            "blocker_counts": {"negative_after_cost_evidence": 1},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    ]
    assert payload["execution_replay_oos_survival_label_advisory_only"] is True
    assert payload["execution_replay_oos_survival_label_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_phase2_closeout_label"] == "phase2_closeout_blocked"
    assert payload["execution_replay_oos_phase2_closeout_blockers"] == ["no_candidate_phase3_governance_family"]
    assert payload["execution_replay_oos_phase2_closeout_advisory_only"] is True
    assert payload["execution_replay_oos_phase2_closeout_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_resolution_profitability_advisory_only"] is True
    assert payload["execution_replay_oos_resolution_profitability_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_resolved_outcome_advisory_only"] is True
    assert payload["execution_replay_oos_resolved_outcome_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolved_outcome_sample_count"] == 2
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolved_outcome_win_count"] == 1
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolved_outcome_loss_count"] == 1
    assert payload["execution_replay_oos_top_family_rollups"][0]["total_net_resolution_pnl"] == 1.0
    assert payload["execution_replay_oos_top_family_rollups"][0]["mean_net_resolution_pnl"] == 0.5
    assert payload["execution_replay_oos_top_family_rollups"][0]["median_net_resolution_pnl"] == 0.5
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolved_outcome_win_rate"] == 0.5
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolved_outcome_loss_rate"] == 0.5
    assert payload["execution_replay_oos_top_family_rollups"][0]["max_resolution_drawdown_pnl"] == 0.25
    assert payload["execution_replay_oos_top_family_rollups"][0]["lower_confidence_bound_net_resolution_pnl"] is not None
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolution_profitability_label"] == "positive_resolution_watch"
    assert payload["execution_replay_oos_top_family_rollups"][0]["segment_scorecard_label"] == "blocked_or_insufficient_segment_evidence"
    assert payload["execution_replay_oos_top_family_rollups"][0]["segment_scorecard_blockers"] == [
        "lower_confidence_bound_below_zero",
        "min_cycle_count",
        "min_holdout_row_count",
        "paper_evidence_not_candidate_watch",
    ]
    assert payload["execution_replay_oos_top_family_rollups"][0]["family_suppression_label"] == "monitor_only_pending_clean_replay"
    assert payload["execution_replay_oos_top_family_rollups"][0]["family_suppression_reasons"] == [
        "insufficient_clean_replay_evidence"
    ]
    assert payload["execution_replay_oos_top_family_rollups"][0]["family_suppression_advisory_only"] is True
    assert payload["execution_replay_oos_top_family_rollups"][0]["family_suppression_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolution_profitability_advisory_only"] is True
    assert payload["execution_replay_oos_top_family_rollups"][0]["resolution_profitability_not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_top_family_rollups"][0]["outcome_sources"] == ["fixture-outcome-feed"]


def test_monetization_report_markdown_renders_execution_replay_survival_dashboard(tmp_path, capsys) -> None:
    (tmp_path / "cycle-60.json").write_text(
        json.dumps(_artifact(60, [_segment("family:cli", "positive_watch")])),
        encoding="utf-8",
    )
    raw_only = _execution_replay_row(
        cycle_id=60,
        family="family:raw-only",
        fill_ratio=0.0,
        requested_notional=0.0,
        net_markout_by_horizon={},
    )
    raw_only.update(
        {
            "resolution_status": "unresolved",
            "resolution_price": None,
            "resolved_win_loss": "",
            "gross_resolution_pnl": None,
            "net_resolution_pnl": None,
            "outcome_source": "",
            "outcome_checked_ts": None,
        }
    )
    replay_payload = _execution_replay_artifact(
        60,
        [
            _execution_replay_row(
                cycle_id=60,
                family="family:cli",
                fill_ratio=1.0,
                net_markout_by_horizon={"5m": 4.0},
                net_resolution_pnl=1.0,
                resolved_win_loss="win",
            ),
            raw_only,
        ],
    )
    (tmp_path / "shadow-execution-replay-cycle-60.json").write_text(
        json.dumps(replay_payload),
        encoding="utf-8",
    )

    assert main([str(tmp_path), "--latest-n", "1", "--format", "markdown"]) == 0

    markdown = capsys.readouterr().out
    assert "Execution replay OOS survival funnel:" in markdown
    assert "- raw_candidate_rows: 2" in markdown
    assert "- quote_checked: 1" in markdown
    assert "- markout_observed: 1" in markdown
    assert "- positive_closeout_after_markout: 1" in markdown
    assert "- stage_skip_blockers: none" in markdown
    assert "- scope: advisory-only; not runtime policy; no canary/live authorization" in markdown


def test_monetization_report_survival_dashboard_blocks_stage_skips(tmp_path, capsys) -> None:
    (tmp_path / "cycle-61.json").write_text(
        json.dumps(_artifact(61, [_segment("family:cli", "positive_watch")])),
        encoding="utf-8",
    )
    raw_closeout = _execution_replay_row(
        cycle_id=61,
        family="family:cli",
        fill_ratio=1.0,
        net_markout_by_horizon={},
    )
    raw_closeout["resolution_status"] = "resolved"
    raw_closeout["resolution_price"] = 1.0
    raw_closeout["resolved_win_loss"] = "win"
    raw_closeout["net_resolution_pnl"] = 1.0
    raw_closeout["gross_resolution_pnl"] = 1.05
    raw_closeout["outcome_source"] = "fixture-outcome-feed"
    raw_closeout["outcome_checked_ts"] = 1061.0
    (tmp_path / "shadow-execution-replay-cycle-61.json").write_text(
        json.dumps(_execution_replay_artifact(61, [raw_closeout])),
        encoding="utf-8",
    )

    assert main([str(tmp_path), "--latest-n", "1", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["execution_replay_oos_survival_label_counts"] == {"closeout_positive": 1}
    assert payload["execution_replay_oos_survival_funnel_counts"]["closeout_resolved_after_markout"] == 0
    assert payload["execution_replay_oos_survival_funnel_counts"]["positive_closeout_after_markout"] == 0
    assert payload["execution_replay_oos_survival_stage_skip_blocker_counts"] == {
        "closeout_without_markout_evidence": 1,
        "positive_closeout_without_markout_evidence": 1,
    }


def test_monetization_report_cli_builds_phase3_governance_summaries(tmp_path, capsys) -> None:
    cycle_ids = (50, 51, 52, 53)

    for cycle_id in cycle_ids:
        segment = _segment("family:alpha", "candidate_live_canary")
        segment["gate_failures"] = []
        cycle = _artifact(
            cycle_id,
            [segment],
            candidate_evidence=[
                _ev_candidate_row("family:alpha", 10.0 + cycle_id * 0.1),
                _ev_candidate_row("family:alpha", 12.0 + cycle_id * 0.1),
            ],
        )
        cycle["phase3_strategy_family_contract_rows"] = [_strategy_family_contract("family:alpha")]
        cycle["monetization_live_readiness_blockers"] = []
        (tmp_path / f"cycle-{cycle_id}.json").write_text(json.dumps(cycle), encoding="utf-8")
        (tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json").write_text(
            json.dumps(
                _execution_replay_artifact(
                    cycle_id,
                    [
                        _execution_replay_row(
                            cycle_id=cycle_id,
                            family="family:alpha",
                            fill_ratio=1.0,
                            net_markout_by_horizon={"5m": 10.0, "2h": 12.0},
                            net_resolution_pnl=1.0,
                        )
                    ],
                )
            ),
            encoding="utf-8",
        )

    assert main([str(tmp_path), "--latest-n", "4", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["phase3_advisory_allowlist_review_families"] == ["alpha"]
    assert payload["phase3_ev_candidate_ev_governance_families"] == ["alpha"]
    assert payload["phase3_governance_advisory_only"] is True
    assert payload["phase3_governance_not_for_runtime_policy"] is True
    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_governance_not_for_runtime_policy"] is True
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["execution_replay_oos_evidence_complete"] is True
    assert payload["execution_replay_oos_phase2_closeout_label"] == "phase2_candidate_ready_for_phase3_governance"
    assert set(
        key for key in payload if key.startswith("ev_") and not key.startswith("phase3_ev_")
    ) == set()


def test_monetization_report_cli_preserves_cycle_readiness_blockers_for_phase3_bridge(tmp_path, capsys) -> None:
    cycle_ids = (60, 61, 62, 63)

    for cycle_id in cycle_ids:
        segment = _segment("family:alpha", "candidate_live_canary")
        segment["gate_failures"] = []
        segment.pop("live_readiness_blockers", None)
        cycle = _artifact(
            cycle_id,
            [segment],
            candidate_evidence=[
                _ev_candidate_row("family:alpha", 10.0 + cycle_id * 0.1),
                _ev_candidate_row("family:alpha", 12.0 + cycle_id * 0.1),
            ],
        )
        cycle["monetization_live_readiness_blockers"] = ["legacy_transport_active"]
        (tmp_path / f"cycle-{cycle_id}.json").write_text(json.dumps(cycle), encoding="utf-8")
        (tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json").write_text(
            json.dumps(
                _execution_replay_artifact(
                    cycle_id,
                    [
                        _execution_replay_row(
                            cycle_id=cycle_id,
                            family="family:alpha",
                            fill_ratio=1.0,
                            net_markout_by_horizon={"5m": 10.0, "2h": 12.0},
                            net_resolution_pnl=1.0,
                        )
                    ],
                )
            ),
            encoding="utf-8",
        )

    assert main([str(tmp_path), "--latest-n", "4", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "advisory_positive_watch"
    assert "profitability_live_readiness_blocked" in row["governance_gate_failures"]
    assert row["profitability_live_readiness_blockers"] == ["legacy_transport_active"]
    assert payload["phase3_ev_candidate_ev_governance_families"] == []
    assert payload["phase3_ev_positive_ev_watch_families"] == ["alpha"]


def test_monetization_report_cli_fails_closed_when_phase3_source_flags_missing(tmp_path, capsys) -> None:
    cycle_ids = (70, 71, 72, 73)

    for cycle_id in cycle_ids:
        segment = _segment("family:alpha", "candidate_live_canary")
        segment["gate_failures"] = []
        cycle = _artifact(
            cycle_id,
            [segment],
            candidate_evidence=[
                _ev_candidate_row("family:alpha", 10.0 + cycle_id * 0.1),
                _ev_candidate_row("family:alpha", 12.0 + cycle_id * 0.1),
            ],
        )
        cycle["phase3_strategy_family_contract_rows"] = [_strategy_family_contract("family:alpha")]
        cycle["monetization_live_readiness_blockers"] = []
        cycle.pop("monetization_advisory_only")
        cycle.pop("monetization_not_for_runtime_policy")
        (tmp_path / f"cycle-{cycle_id}.json").write_text(json.dumps(cycle), encoding="utf-8")
        (tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json").write_text(
            json.dumps(
                _execution_replay_artifact(
                    cycle_id,
                    [
                        _execution_replay_row(
                            cycle_id=cycle_id,
                            family="family:alpha",
                            fill_ratio=1.0,
                            net_markout_by_horizon={"5m": 10.0, "2h": 12.0},
                            net_resolution_pnl=1.0,
                        )
                    ],
                )
            ),
            encoding="utf-8",
        )

    assert main([str(tmp_path), "--latest-n", "4", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "insufficient_evidence"
    assert "profitability_source_not_advisory_only" in row["governance_gate_failures"]
    assert "profitability_source_not_for_runtime_policy" in row["governance_gate_failures"]
    assert "profitability_payload_not_advisory_only" in row["governance_gate_failures"]
    assert "profitability_payload_not_for_runtime_policy" in row["governance_gate_failures"]
    assert payload["phase3_ev_candidate_ev_governance_families"] == []


def test_monetization_report_cli_renders_phase3_ev_governance_section_from_artifacts(tmp_path, capsys) -> None:
    cycle_ids = (50, 51, 52, 53)

    for cycle_id in cycle_ids:
        segment = _segment("family:alpha", "candidate_live_canary")
        segment["gate_failures"] = []
        cycle = _artifact(
            cycle_id,
            [segment],
            candidate_evidence=[
                _ev_candidate_row("family:alpha", 10.0 + cycle_id * 0.1),
                _ev_candidate_row("family:alpha", 12.0 + cycle_id * 0.1),
            ],
        )
        cycle["phase3_strategy_family_contract_rows"] = [_strategy_family_contract("family:alpha")]
        cycle["monetization_live_readiness_blockers"] = []
        (tmp_path / f"cycle-{cycle_id}.json").write_text(json.dumps(cycle), encoding="utf-8")
        (tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json").write_text(
            json.dumps(
                _execution_replay_artifact(
                    cycle_id,
                    [
                        _execution_replay_row(
                            cycle_id=cycle_id,
                            family="family:alpha",
                            fill_ratio=1.0,
                            net_markout_by_horizon={"5m": 10.0, "2h": 12.0},
                            net_resolution_pnl=1.0,
                        )
                    ],
                )
            ),
            encoding="utf-8",
        )

    assert main([str(tmp_path), "--latest-n", "4", "--format", "markdown"]) == 0

    markdown = capsys.readouterr().out
    assert "Phase 3 EV governance:" in markdown
    assert "candidate_ev_governance_families: alpha" in markdown


def test_monetization_report_marks_target_runtime_gate_missing_for_legacy_artifacts() -> None:
    report = build_monetization_operator_report([_artifact(21, [_segment("family:legacy", "positive_watch")])])

    payload = report.to_dict()

    assert payload["target_runtime_gate_diagnostics"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "source": "cycle_target_adapter_runtime_enabled_v1",
        "cycles_with_target_adapter_runtime_enabled": 0,
        "cycles_with_target_adapter_runtime_disabled": 0,
        "cycles_missing_target_adapter_runtime_gate": 1,
        "latest_target_adapter_runtime_enabled": None,
        "latest_target_adapter_runtime_gate_status": "missing",
    }
    assert payload["development_status"]["latest_target_adapter_runtime_gate_status"] == "missing"
    markdown = render_monetization_operator_report_markdown(report)
    assert "- latest_target_adapter_runtime_gate_status: missing" in markdown


def test_monetization_report_propagates_phase3_governance_summary() -> None:
    report = build_monetization_operator_report(
        [_artifact(21, [_segment("family:alpha", "candidate_live_canary")])],
        phase3_governance_summary={
            "advisory_only": False,
            "not_for_runtime_policy": False,
            "candidate_live_canary_segments": ["malicious_override"],
            "phase3_governance_schema_version": "phase3_family_governance_table_v1",
            "phase3_governance_gate_version": "phase3_profitability_replay_bridge_v1",
            "phase3_governance_advisory_only": True,
            "phase3_governance_not_for_runtime_policy": True,
            "phase3_family_governance_rows": [
                {
                    "family": "alpha",
                    "governance_label": "advisory_allowlist_review",
                    "governance_gate_failures": [],
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                }
            ],
            "phase3_advisory_allowlist_review_families": ["alpha"],
            "phase3_advisory_kill_review_families": [],
            "phase3_advisory_suppressed_families": [],
            "phase3_advisory_watch_families": [],
            "phase3_advisory_monitor_only_families": [],
            "phase3_insufficient_evidence_families": [],
        },
    )

    payload = report.to_dict()

    assert payload["phase3_governance_advisory_only"] is True
    assert payload["phase3_governance_not_for_runtime_policy"] is True
    assert payload["phase3_advisory_allowlist_review_families"] == ["alpha"]
    assert payload["phase3_family_governance_rows"][0]["governance_label"] == "advisory_allowlist_review"
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["candidate_live_canary_segments"] == ["family:alpha"]


def test_monetization_report_defaults_phase3_ev_governance_summary() -> None:
    report = build_monetization_operator_report([_artifact(21, [_segment("family:alpha", "candidate_live_canary")])])

    payload = report.to_dict()

    assert payload["phase3_ev_governance_schema_version"] == "phase3_family_ev_governance_table_v1"
    assert payload["phase3_ev_governance_gate_version"] == "phase3_expected_value_governance_v1"
    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_governance_not_for_runtime_policy"] is True
    assert payload["phase3_ev_family_governance_rows"] == []
    assert payload["phase3_ev_candidate_ev_governance_families"] == []
    assert payload["phase3_ev_positive_ev_watch_families"] == []
    assert payload["phase3_ev_ev_negative_or_decaying_families"] == []
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == []


def test_monetization_report_propagates_phase3_ev_governance_summary() -> None:
    report = build_monetization_operator_report(
        [_artifact(21, [_segment("family:alpha", "candidate_live_canary")])],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_family_governance_rows": [
                {
                    "family": "alpha",
                    "ev_sample_count": 5,
                    "train_sample_count": 3,
                    "holdout_sample_count": 2,
                    "mean_net_ev_bps": 10.0,
                    "median_net_ev_bps": 10.0,
                    "holdout_mean_net_ev_bps": 10.0,
                    "lower_confidence_bound_net_ev_bps": 10.0,
                    "holdout_lower_confidence_bound_net_ev_bps": 10.0,
                    "positive_after_cost_count": 5,
                    "negative_after_cost_count": 0,
                    "forecast_quality_label": "forecast_positive",
                    "ev_governance_label": "candidate_ev_governance",
                    "ev_governance_blockers": ("blocked",),
                }
            ],
            "phase3_ev_candidate_ev_governance_families": ("alpha",),
            "phase3_ev_positive_ev_watch_families": (),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_governance_label_counts": {
                "candidate_ev_governance": 1,
                "positive_ev_watch": 0,
                "ev_negative_or_decaying": 0,
                "insufficient_ev_evidence": 0,
            },
            "phase3_ev_rows_examined": 5,
            "phase3_ev_rows_valid": 5,
            "phase3_ev_rows_skipped": 0,
            "phase3_ev_rows_skipped_by_reason": {},
            "phase3_ev_governance_thresholds": {"min_total_samples": 5, "min_holdout_samples": 2},
        },
    )

    payload = report.to_dict()

    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_governance_not_for_runtime_policy"] is True
    assert payload["phase3_ev_family_governance_rows"][0]["ev_governance_label"] == "candidate_ev_governance"
    assert payload["phase3_ev_candidate_ev_governance_families"] == ("alpha",)
    assert payload["phase3_ev_governance_label_counts"]["candidate_ev_governance"] == 1


def test_monetization_report_renders_phase3_ev_governance_section_in_markdown() -> None:
    report = build_monetization_operator_report(
        [_artifact(21, [_segment("family:alpha", "candidate_live_canary")])],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_candidate_ev_governance_families": ("alpha",),
            "phase3_ev_positive_ev_watch_families": (),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_family_governance_rows": [],
            "phase3_ev_reviewer_decision_rows": [
                {
                    "family": "alpha",
                    "ev_governance_label": "candidate_ev_governance",
                    "reviewer_status": "ready_for_phase3_ev_review",
                    "reviewer_next_action": "review_candidate_ev_evidence_before_any_policy_change",
                    "blocker_groups": {
                        "ev": [],
                        "forecast_quality": [],
                        "oos_leakage": [],
                        "semantic_resolution": [],
                        "phase3_readiness": [],
                        "safety_flags": [],
                        "other": [],
                    },
                    "evidence_checklist": {"forecast_metrics_complete": True},
                }
            ],
            "phase3_ev_reviewer_status_counts": {"ready_for_phase3_ev_review": 1},
            "phase3_ev_reviewer_blocker_group_counts": {
                "ev": 0,
                "forecast_quality": 0,
                "oos_leakage": 0,
                "semantic_resolution": 0,
                "phase3_readiness": 0,
                "safety_flags": 0,
                "other": 0,
            },
            "phase3_ev_reviewer_next_action_counts": {
                "review_candidate_ev_evidence_before_any_policy_change": 1
            },
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_review_scope": {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "human_review_required_before_policy_change": True,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
            "phase3_ev_reviewer_evidence_gap_counts": {
                "net_ev_after_costs_positive": 0,
                "aggregate_lcb_positive": 0,
                "holdout_ev_positive": 0,
                "holdout_lcb_positive": 0,
                "forecast_metrics_complete": 0,
                "forecast_oos_time_split": 0,
                "forecast_leakage_clear": 0,
                "semantic_resolution_risk_clear": 0,
                "phase3_allowlist_ready": 0,
                "advisory_only_not_runtime_policy": 0,
            },
            "phase3_ev_reviewer_ready_family_count": 1,
            "phase3_ev_reviewer_blocked_family_count": 0,
            "phase3_ev_reviewer_human_review_required_family_count": 1,
            "phase3_ev_reviewer_evidence_gap_matrix": (),
            "phase3_ev_governance_label_counts": {
                "candidate_ev_governance": 1,
                "positive_ev_watch": 0,
                "ev_negative_or_decaying": 0,
                "insufficient_ev_evidence": 0,
            },
            "phase3_ev_rows_examined": 1,
            "phase3_ev_rows_valid": 1,
            "phase3_ev_rows_skipped": 0,
            "phase3_ev_rows_skipped_by_reason": {},
            "phase3_ev_governance_thresholds": {"min_total_samples": 5, "min_holdout_samples": 2},
        },
    )

    markdown = render_monetization_operator_report_markdown(report)
    assert "Phase 3 EV governance:" in markdown
    assert "candidate_ev_governance_families: alpha" in markdown
    assert "advisory_only: true" in markdown
    assert "Phase 3 EV reviewer queue:" in markdown
    assert "- status_counts: ready_for_phase3_ev_review=1" in markdown
    assert "- blocker_group_counts: none" in markdown
    assert "- next_action_counts: review_candidate_ev_evidence_before_any_policy_change=1" in markdown
    assert "- top_blockers: none" in markdown
    assert "- scope: advisory_only=true; not_for_runtime_policy=true; human review required before any policy change; promotion_authorized=false; live_execution_authorized=false; clob_submission_authorized=false; clob_cancellation_authorized=false" in markdown
    assert "- evidence_gap_counts: none" in markdown
    assert "- evidence_gap_matrix: none" in markdown
    assert "- wording_guardrail: no policy/live/promotion/CLOB authorization from this report; positive EV-like signals require complete advisory evidence chain before review" in markdown
    assert "- ready_family_count: 1" in markdown
    assert "- blocked_family_count: 0" in markdown
    assert "- human_review_required_family_count: 1" in markdown
    assert "alpha: ready_for_phase3_ev_review" in markdown
    assert "next=review_candidate_ev_evidence_before_any_policy_change" in markdown
    assert "Pre-Phase 4 readiness audit:" in markdown
    assert "- status: ready_for_phase4_planning_review_only" in markdown
    assert "- blockers: none" in markdown
    assert "- next_action: open_phase4_execution_readiness_planning_review" in markdown
    assert "- scope: advisory-only; not runtime policy; no live/promotion/CLOB authorization" in markdown
    assert "policy-ready" not in markdown.lower()
    assert "live-ready" not in markdown.lower()
    assert "promotion_authorized=true" not in markdown.lower()
    assert "live_execution_authorized=true" not in markdown.lower()


def test_monetization_report_renders_phase3_ev_scope_flags_fail_closed() -> None:
    report = build_monetization_operator_report(
        [_artifact(41, [_segment("alpha", "positive_watch")])],
        phase3_ev_governance_summary={
            "phase3_ev_reviewer_status_counts": {},
            "phase3_ev_reviewer_blocker_group_counts": {},
            "phase3_ev_reviewer_next_action_counts": {},
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_candidate_ev_governance_families": (),
            "phase3_ev_positive_ev_watch_families": (),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_reviewer_evidence_gap_counts": {},
            "phase3_ev_reviewer_ready_family_count": 0,
            "phase3_ev_reviewer_blocked_family_count": 0,
            "phase3_ev_reviewer_human_review_required_family_count": 0,
            "phase3_ev_review_scope": {
                "advisory_only": False,
                "not_for_runtime_policy": False,
                "human_review_required_before_policy_change": False,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
        },
    )

    markdown = render_monetization_operator_report_markdown(report)

    scope_line = next(line for line in markdown.splitlines() if line.startswith("- scope: "))
    assert "advisory_only=false" in scope_line
    assert "not_for_runtime_policy=false" in scope_line
    assert "human review requirement missing" in scope_line
    assert "advisory-only;" not in scope_line


def _phase4_operator_closeout_fields(status: str) -> dict[str, object]:
    if status in {
        "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_compare_only_evidence_blocked",
    }:
        closeout = "phase4_ev_operator_closeout_blocked"
    elif status == "phase4_compare_only_policy_ev_mismatch_detected":
        closeout = "phase4_ev_operator_closeout_review_required"
    elif status == "phase4_compare_only_policy_ev_aligned_for_review":
        closeout = "phase4_ev_operator_closeout_human_review_only"
    else:
        closeout = "phase4_ev_operator_closeout_blocked"
    if status == "phase4_compare_only_policy_ev_mismatch_detected":
        next_action = "review_ev_policy_alignment_without_changing_runtime_policy"
    elif status == "phase4_compare_only_policy_ev_aligned_for_review":
        next_action = "continue_phase4_compare_only_observation"
    else:
        next_action = "repair_expected_value_evidence_before_alignment_review"
    return {
        "phase4_ev_operator_closeout_source_status": status,
        "phase4_ev_operator_closeout_status": closeout,
        "phase4_ev_operator_closeout_next_action": next_action,
        "phase4_ev_operator_closeout_advisory_only": True,
        "phase4_ev_operator_closeout_not_for_runtime_policy": True,
        "phase4_ev_operator_closeout_runtime_policy_changed": False,
        "phase4_ev_operator_closeout_live_execution_authorized": False,
        "phase4_ev_operator_closeout_clob_submission_authorized": False,
        "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
    }


def test_monetization_report_renders_phase4_ev_compare_only_summary() -> None:
    first = _artifact(46, [_segment("alpha", "positive_watch")])
    first.update(
        {
            "phase4_ev_status": "phase4_compare_only_evidence_blocked",
            **_phase4_operator_closeout_fields("phase4_compare_only_evidence_blocked"),
            "phase4_ev_trusted_ev_row_count": 2,
            "phase4_ev_untrusted_or_missing_row_count": 1,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 2,
            "phase4_ev_overlap_count": 1,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 1,
            "phase4_ev_mismatch_count": 1,
            "phase4_ev_blocker_counts": {"missing_expected_value_diagnostics": 1},
            "phase4_ev_positive_family_counts": {"alpha": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )
    second = _artifact(47, [_segment("beta", "candidate_live_canary")])
    second.update(
        {
            "phase4_ev_status": "phase4_compare_only_policy_ev_mismatch_detected",
            **_phase4_operator_closeout_fields("phase4_compare_only_policy_ev_mismatch_detected"),
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 0,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 1,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 1,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {"beta": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    report = build_monetization_operator_report([first, second])
    payload = report.to_dict()

    summary = payload["phase4_ev_promotion_summary"]
    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["trusted_ev_row_count"] == 3
    assert summary["untrusted_or_missing_row_count"] == 1
    assert summary["mismatch_count"] == 2
    assert summary["blocker_counts"] == {"missing_expected_value_diagnostics": 1}
    assert summary["positive_family_counts"] == {"alpha": 1, "beta": 1}
    assert summary["reviewer_examples"] == [
        {
            "cycle_id": 46,
            "status": "phase4_compare_only_evidence_blocked",
            "review_focus": "repair_ev_evidence",
            "current_promoted_ev_negative_count": 0,
            "positive_not_promoted_count": 1,
            "untrusted_or_missing_row_count": 1,
            "blockers": {"missing_expected_value_diagnostics": 1},
            "positive_families": {"alpha": 1},
            "next_action": "repair_expected_value_evidence_before_alignment_review",
        },
        {
            "cycle_id": 47,
            "status": "phase4_compare_only_policy_ev_mismatch_detected",
            "review_focus": "policy_ev_mismatch",
            "current_promoted_ev_negative_count": 1,
            "positive_not_promoted_count": 0,
            "untrusted_or_missing_row_count": 0,
            "blockers": {},
            "positive_families": {"beta": 1},
            "next_action": "review_ev_policy_alignment_without_changing_runtime_policy",
        },
    ]
    assert summary["promotion_policy_changed"] is False
    assert summary["live_execution_authorized"] is False
    assert summary["clob_submission_authorized"] is False
    assert summary["clob_cancellation_authorized"] is False

    markdown = render_monetization_operator_report_markdown(report)
    assert "Phase 4 EV promotion diagnostics:" in markdown
    assert "- status: phase4_compare_only_evidence_blocked" in markdown
    assert "trusted_ev_rows=3" in markdown
    assert "untrusted_or_missing_rows=1" in markdown
    assert "current_promotes=2" in markdown
    assert "ev_positive_candidates=2" in markdown
    assert "mismatches=2" in markdown
    assert "- blockers: missing_expected_value_diagnostics=1" in markdown
    assert "- positive_family_counts: alpha=1, beta=1" in markdown
    assert "- scope: compare-only; advisory-only; not runtime policy; no promotion/live/CLOB authorization" in markdown
    assert "phase4_ev_promotion_policy_changed=true" not in markdown.lower()
    assert "phase4_ev_live_execution_authorized=true" not in markdown.lower()
    assert "phase4_ev_clob_submission_authorized=true" not in markdown.lower()


def test_monetization_report_phase4_summary_surfaces_reviewer_examples() -> None:
    mismatch = _artifact(52, [_segment("alpha", "candidate_live_canary")])
    mismatch.update(
        {
            "phase4_ev_status": "phase4_compare_only_policy_ev_mismatch_detected",
            "phase4_ev_trusted_ev_row_count": 2,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 1,
            "phase4_ev_positive_not_promoted_count": 1,
            "phase4_ev_mismatch_count": 2,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {"alpha": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )
    blocked = _artifact(53, [_segment("beta", "positive_watch")])
    blocked.update(
        {
            "phase4_ev_status": "phase4_compare_only_evidence_blocked",
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 2,
            "phase4_ev_current_promotes": 0,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 1,
            "phase4_ev_mismatch_count": 1,
            "phase4_ev_blocker_counts": {"missing_expected_value_diagnostics": 2},
            "phase4_ev_positive_family_counts": {"beta": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    report = build_monetization_operator_report([mismatch, blocked])
    summary = report.to_dict()["phase4_ev_promotion_summary"]

    assert summary["reviewer_examples"] == [
        {
            "cycle_id": 52,
            "status": "phase4_compare_only_policy_ev_mismatch_detected",
            "review_focus": "policy_ev_mismatch",
            "current_promoted_ev_negative_count": 1,
            "positive_not_promoted_count": 1,
            "untrusted_or_missing_row_count": 0,
            "blockers": {},
            "positive_families": {"alpha": 1},
            "next_action": "review_ev_policy_alignment_without_changing_runtime_policy",
        },
        {
            "cycle_id": 53,
            "status": "phase4_compare_only_evidence_blocked",
            "review_focus": "repair_ev_evidence",
            "current_promoted_ev_negative_count": 0,
            "positive_not_promoted_count": 1,
            "untrusted_or_missing_row_count": 2,
            "blockers": {"missing_expected_value_diagnostics": 2},
            "positive_families": {"beta": 1},
            "next_action": "repair_expected_value_evidence_before_alignment_review",
        },
    ]

    markdown = render_monetization_operator_report_markdown(report)
    assert "- reviewer_examples:" in markdown
    assert (
        "cycle=52 status=phase4_compare_only_policy_ev_mismatch_detected "
        "focus=policy_ev_mismatch current_promoted_ev_negative=1 ev_positive_not_promoted=1 "
        "untrusted_or_missing=0 blockers=none positive_families=alpha=1"
    ) in markdown
    assert (
        "cycle=53 status=phase4_compare_only_evidence_blocked "
        "focus=repair_ev_evidence current_promoted_ev_negative=0 ev_positive_not_promoted=1 "
        "untrusted_or_missing=2 blockers=missing_expected_value_diagnostics=2 positive_families=beta=1"
    ) in markdown
    assert "change_runtime_policy" not in markdown.lower()




def _phase4_cycle(
    cycle_id: int,
    status: str,
    *,
    trusted: int = 1,
    untrusted: int = 0,
    current_promotes: int = 0,
    positive_candidates: int = 0,
    overlap: int = 0,
    current_promoted_ev_negative: int = 0,
    positive_not_promoted: int = 0,
    mismatch: int = 0,
    blockers: Mapping[str, int] | None = None,
    families: Mapping[str, int] | None = None,
    safe_flags: bool = True,
) -> dict[str, object]:
    cycle = _artifact(cycle_id, [_segment(f"family_{cycle_id}", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_status": status,
            "phase4_ev_trusted_ev_row_count": trusted,
            "phase4_ev_untrusted_or_missing_row_count": untrusted,
            "phase4_ev_current_promotes": current_promotes,
            "phase4_ev_positive_candidates": positive_candidates,
            "phase4_ev_overlap_count": overlap,
            "phase4_ev_current_promoted_ev_negative_count": current_promoted_ev_negative,
            "phase4_ev_positive_not_promoted_count": positive_not_promoted,
            "phase4_ev_mismatch_count": mismatch,
            "phase4_ev_blocker_counts": dict(blockers or {}),
            "phase4_ev_positive_family_counts": dict(families or {}),
            "phase4_ev_compare_only_advisory_only": safe_flags,
            "phase4_ev_not_for_runtime_policy": safe_flags,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )
    return cycle


def test_monetization_report_phase4_operator_closeout_consistency_blocks_stale_emissions() -> None:
    stale_source = _phase4_cycle(
        81,
        "phase4_compare_only_policy_ev_aligned_for_review",
        trusted=1,
        current_promotes=1,
        positive_candidates=1,
        overlap=1,
        families={"aligned": 1},
    )
    stale_source.update(
        {
            "phase4_ev_operator_closeout_source_status": "phase4_compare_only_evidence_blocked",
            "phase4_ev_operator_closeout_status": "phase4_ev_operator_closeout_human_review_only",
            "phase4_ev_operator_closeout_next_action": "continue_phase4_compare_only_observation",
            "phase4_ev_operator_closeout_advisory_only": True,
            "phase4_ev_operator_closeout_not_for_runtime_policy": True,
            "phase4_ev_operator_closeout_runtime_policy_changed": False,
            "phase4_ev_operator_closeout_live_execution_authorized": False,
            "phase4_ev_operator_closeout_clob_submission_authorized": False,
            "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
        }
    )
    unsafe_closeout = _phase4_cycle(
        82,
        "phase4_compare_only_no_trusted_ev_evidence",
        trusted=0,
    )
    unsafe_closeout.update(
        {
            "phase4_ev_operator_closeout_source_status": "phase4_compare_only_no_trusted_ev_evidence",
            "phase4_ev_operator_closeout_status": "phase4_ev_operator_closeout_blocked",
            "phase4_ev_operator_closeout_next_action": "repair_expected_value_evidence_before_alignment_review",
            "phase4_ev_operator_closeout_advisory_only": "true",
            "phase4_ev_operator_closeout_not_for_runtime_policy": True,
            "phase4_ev_operator_closeout_runtime_policy_changed": False,
            "phase4_ev_operator_closeout_live_execution_authorized": False,
            "phase4_ev_operator_closeout_clob_submission_authorized": False,
            "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
        }
    )

    report = build_monetization_operator_report([stale_source, unsafe_closeout])
    payload = report.to_dict()
    summary = payload["phase4_ev_promotion_summary"]
    consistency = summary["operator_closeout_consistency_summary"]

    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["blocker_counts"]["phase4_ev_operator_closeout_inconsistent"] == 2
    assert consistency["status"] == "phase4_ev_operator_closeout_repair_required"
    assert consistency["checked_cycle_count"] == 2
    assert consistency["issue_counts"] == {
        "phase4_ev_operator_closeout_authorization_flags_unsafe": 1,
        "phase4_ev_operator_closeout_source_status_mismatch": 1,
    }
    assert consistency["reviewer_examples"] == [
        {
            "cycle_id": 81,
            "phase4_ev_status": "phase4_compare_only_policy_ev_aligned_for_review",
            "operator_closeout_source_status": "phase4_compare_only_evidence_blocked",
            "operator_closeout_status": "phase4_ev_operator_closeout_human_review_only",
            "operator_closeout_next_action": "continue_phase4_compare_only_observation",
            "expected_operator_closeout_status": "phase4_ev_operator_closeout_human_review_only",
            "expected_operator_closeout_next_action": "continue_phase4_compare_only_observation",
            "issues": ["phase4_ev_operator_closeout_source_status_mismatch"],
            "next_action": "repair_phase4_operator_closeout_emission_before_report_review",
        },
        {
            "cycle_id": 82,
            "phase4_ev_status": "phase4_compare_only_no_trusted_ev_evidence",
            "operator_closeout_source_status": "phase4_compare_only_no_trusted_ev_evidence",
            "operator_closeout_status": "phase4_ev_operator_closeout_blocked",
            "operator_closeout_next_action": "repair_expected_value_evidence_before_alignment_review",
            "expected_operator_closeout_status": "phase4_ev_operator_closeout_blocked",
            "expected_operator_closeout_next_action": "repair_expected_value_evidence_before_alignment_review",
            "issues": ["phase4_ev_operator_closeout_authorization_flags_unsafe"],
            "next_action": "repair_phase4_operator_closeout_emission_before_report_review",
        },
    ]

    markdown = render_monetization_operator_report_markdown(report)
    assert "- operator_closeout_consistency: status=phase4_ev_operator_closeout_repair_required" in markdown
    assert "issues=phase4_ev_operator_closeout_authorization_flags_unsafe=1, phase4_ev_operator_closeout_source_status_mismatch=1" in markdown
    assert "cycle=81" in markdown
    assert "phase4_ev_operator_closeout_runtime_policy_changed=true" not in markdown.lower()


def test_monetization_report_phase4_operator_closeout_consistency_fails_closed_when_emission_missing() -> None:
    cycle = _phase4_cycle(
        84,
        "phase4_compare_only_policy_ev_aligned_for_review",
        trusted=1,
        current_promotes=1,
        positive_candidates=1,
        overlap=1,
    )

    report = build_monetization_operator_report([cycle])
    summary = report.to_dict()["phase4_ev_promotion_summary"]
    consistency = summary["operator_closeout_consistency_summary"]

    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["blocker_counts"]["phase4_ev_operator_closeout_inconsistent"] == 5
    assert consistency["status"] == "phase4_ev_operator_closeout_repair_required"
    assert consistency["issue_counts"] == {
        "phase4_ev_operator_closeout_authorization_flags_unsafe": 1,
        "phase4_ev_operator_closeout_missing": 1,
        "phase4_ev_operator_closeout_source_status_missing": 1,
        "phase4_ev_operator_closeout_status_missing": 1,
        "phase4_ev_operator_closeout_next_action_missing": 1,
    }
    assert consistency["reviewer_examples"][0]["issues"] == [
        "phase4_ev_operator_closeout_missing",
        "phase4_ev_operator_closeout_source_status_missing",
        "phase4_ev_operator_closeout_status_missing",
        "phase4_ev_operator_closeout_next_action_missing",
        "phase4_ev_operator_closeout_authorization_flags_unsafe",
    ]


def test_monetization_report_phase4_operator_closeout_consistency_fails_closed_on_partial_phase4_payload() -> None:
    cycle = _artifact(85, [_segment("alpha", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_blocker_counts": {"missing_expected_value_diagnostics": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    summary = build_monetization_operator_report([cycle]).to_dict()["phase4_ev_promotion_summary"]
    consistency = summary["operator_closeout_consistency_summary"]

    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["blocker_counts"]["phase4_ev_operator_closeout_inconsistent"] == 6
    assert consistency["checked_cycle_count"] == 1
    assert consistency["issue_counts"] == {
        "phase4_ev_operator_closeout_authorization_flags_unsafe": 1,
        "phase4_ev_operator_closeout_missing": 1,
        "phase4_ev_operator_closeout_phase4_status_missing": 1,
        "phase4_ev_operator_closeout_source_status_missing": 1,
        "phase4_ev_operator_closeout_status_missing": 1,
        "phase4_ev_operator_closeout_next_action_missing": 1,
    }




def test_monetization_report_phase4_closeout_audit_allows_observe_only_collection_after_snapshot_closeout() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    def phase4_payload(cycle_id: int, status: str, **overrides: object) -> dict[str, object]:
        payload: dict[str, object] = {
            "cycle_id": cycle_id,
            "phase4_ev_status": status,
            "phase4_ev_next_action": _phase4_operator_closeout_fields(status)[
                "phase4_ev_operator_closeout_next_action"
            ],
            "phase4_ev_trusted_ev_row_count": 0,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 0,
            "phase4_ev_positive_candidates": 0,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            **_phase4_operator_closeout_fields(status),
        }
        payload.update(overrides)
        return payload

    cycles = [
        CycleArtifact(
            cycle_id=601,
            path=Path("cycle-601.json"),
            payload=phase4_payload(
                601,
                "phase4_compare_only_evidence_blocked",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_untrusted_or_missing_row_count=1,
                phase4_ev_blocker_counts={"missing_net_ev_after_costs": 1},
            ),
        ),
        CycleArtifact(
            cycle_id=602,
            path=Path("cycle-602.json"),
            payload=phase4_payload(602, "phase4_compare_only_no_trusted_ev_evidence"),
        ),
        CycleArtifact(
            cycle_id=603,
            path=Path("cycle-603.json"),
            payload=phase4_payload(
                603,
                "phase4_compare_only_policy_ev_aligned_for_review",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_current_promotes=1,
                phase4_ev_positive_candidates=1,
                phase4_ev_overlap_count=1,
                internal_debug_note="policy-ready is not rendered",
            ),
        ),
        CycleArtifact(
            cycle_id=604,
            path=Path("cycle-604.json"),
            payload=phase4_payload(
                604,
                "phase4_compare_only_policy_ev_mismatch_detected",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_positive_candidates=1,
                phase4_ev_positive_not_promoted_count=1,
                phase4_ev_mismatch_count=1,
            ),
        ),
    ]

    report = build_monetization_operator_report(cycles)
    payload = report.to_dict()
    closeout = payload["phase4_ev_phase_closeout_audit_summary"]
    nested_closeout = payload["phase4_ev_promotion_summary"]["phase_closeout_audit_summary"]
    markdown = render_monetization_operator_report_markdown(report)

    assert closeout == nested_closeout
    assert closeout["status"] == "phase4_ev_phase_closeout_complete_for_observe_only_collection"
    assert closeout["closeout_complete"] is True
    assert closeout["remaining_blocker_counts"] == {}
    assert closeout["observe_only_collection_allowed"] is True
    assert closeout["runtime_policy_changed"] is False
    assert closeout["promotion_authorized"] is False
    assert closeout["live_execution_authorized"] is False
    assert closeout["clob_submission_authorized"] is False
    assert closeout["clob_cancellation_authorized"] is False
    assert set(closeout["completed_checks"]) == {
        "regression_fixture_coverage",
        "operator_closeout_consistency",
        "generated_artifact_snapshot",
        "forbidden_readiness_wording_guardrail",
        "authorization_flags_false",
    }
    assert "- phase4_closeout_audit: status=phase4_ev_phase_closeout_complete_for_observe_only_collection complete=true" in markdown
    assert "- phase4_closeout_guardrail: forbidden_readiness_wording_present=false; observe_only_collection_allowed=true" in markdown
    assert "policy-ready" not in markdown.lower()
    assert "live-ready" not in markdown.lower()
    assert "promotion-ready" not in markdown.lower()



def test_monetization_report_phase4_closeout_audit_blocks_forbidden_readiness_wording() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    status = "phase4_compare_only_policy_ev_aligned_for_review"
    cycle = {
        "cycle_id": 611,
        "phase4_ev_status": status,
        "phase4_ev_next_action": "continue_phase4_compare_only_observation",
        "phase4_ev_trusted_ev_row_count": 1,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_current_promotes": 1,
        "phase4_ev_positive_candidates": 1,
        "phase4_ev_overlap_count": 1,
        "phase4_ev_current_promoted_ev_negative_count": 0,
        "phase4_ev_positive_not_promoted_count": 0,
        "phase4_ev_mismatch_count": 0,
        "phase4_ev_blocker_counts": {},
        "phase4_ev_positive_family_counts": {"policy-ready": 1},
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields(status),
    }

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=611, path=Path("cycle-611.json"), payload=cycle)]
    )

    closeout = report.to_dict()["phase4_ev_promotion_summary"]["phase_closeout_audit_summary"]

    assert closeout["status"] == "phase4_ev_phase_closeout_blocked"
    assert closeout["forbidden_readiness_wording_present"] is True
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_regression_fixture_coverage_incomplete": 1,
        "phase4_ev_forbidden_readiness_wording_present": 1,
    }



def test_monetization_report_phase4_closeout_audit_blocks_forbidden_readiness_wording_in_rendered_segments() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    status = "phase4_compare_only_policy_ev_aligned_for_review"
    cycle = {
        "cycle_id": 612,
        "monetization_candidate_segments": [
            {
                "segment_id": "policy-ready",
                "profitability_label": "positive_watch",
                "recommended_action": "advisory_watch_positive_edge",
                "sample_count": 10,
                "resolved_or_markout_sample_count": 10,
            }
        ],
        "phase4_ev_status": status,
        "phase4_ev_next_action": "continue_phase4_compare_only_observation",
        "phase4_ev_trusted_ev_row_count": 1,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_current_promotes": 1,
        "phase4_ev_positive_candidates": 1,
        "phase4_ev_overlap_count": 1,
        "phase4_ev_current_promoted_ev_negative_count": 0,
        "phase4_ev_positive_not_promoted_count": 0,
        "phase4_ev_mismatch_count": 0,
        "phase4_ev_blocker_counts": {},
        "phase4_ev_positive_family_counts": {},
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields(status),
    }

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=612, path=Path("cycle-612.json"), payload=cycle)]
    )

    closeout = report.to_dict()["phase4_ev_phase_closeout_audit_summary"]
    markdown = render_monetization_operator_report_markdown(report)

    assert "policy-ready" in markdown.lower()
    assert closeout["status"] == "phase4_ev_phase_closeout_blocked"
    assert closeout["forbidden_readiness_wording_present"] is True
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_regression_fixture_coverage_incomplete": 1,
        "phase4_ev_forbidden_readiness_wording_present": 1,
    }



def test_monetization_report_phase4_closeout_audit_blocks_forbidden_readiness_wording_in_rendered_subsegments() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    status = "phase4_compare_only_policy_ev_aligned_for_review"
    cycle = {
        "cycle_id": 613,
        "candidate_evidence": [
            {
                "family": "alpha",
                "source_type": "policy-ready",
                "trade_side": "buy",
                "expected_value_diagnostics": {},
                "expected_value_input_diagnostics": {},
            }
        ],
        "phase4_ev_status": status,
        "phase4_ev_next_action": "continue_phase4_compare_only_observation",
        "phase4_ev_trusted_ev_row_count": 1,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_current_promotes": 1,
        "phase4_ev_positive_candidates": 1,
        "phase4_ev_overlap_count": 1,
        "phase4_ev_current_promoted_ev_negative_count": 0,
        "phase4_ev_positive_not_promoted_count": 0,
        "phase4_ev_mismatch_count": 0,
        "phase4_ev_blocker_counts": {},
        "phase4_ev_positive_family_counts": {},
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields(status),
    }

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=613, path=Path("cycle-613.json"), payload=cycle)]
    )
    closeout = report.to_dict()["phase4_ev_phase_closeout_audit_summary"]
    markdown = render_monetization_operator_report_markdown(report)

    assert "source:policy-ready" in markdown.lower()
    assert closeout["forbidden_readiness_wording_present"] is True
    assert closeout["observe_only_collection_allowed"] is False


def test_monetization_report_phase4_closeout_audit_ignores_unrendered_forbidden_subsegments() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    status = "phase4_compare_only_policy_ev_aligned_for_review"
    rows = [
        {
            "family": f"alpha-{index:02d}",
            "source_type": "normal",
            "trade_side": "buy",
            "expected_value_diagnostics": {},
            "expected_value_input_diagnostics": {},
        }
        for index in range(20)
    ]
    rows.append(
        {
            "family": "zz-policy-ready",
            "source_type": "normal",
            "trade_side": "buy",
            "expected_value_diagnostics": {},
            "expected_value_input_diagnostics": {},
        }
    )
    cycle = {
        "cycle_id": 614,
        "candidate_evidence": rows,
        "phase4_ev_status": status,
        "phase4_ev_next_action": "continue_phase4_compare_only_observation",
        "phase4_ev_trusted_ev_row_count": 1,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_current_promotes": 1,
        "phase4_ev_positive_candidates": 1,
        "phase4_ev_overlap_count": 1,
        "phase4_ev_current_promoted_ev_negative_count": 0,
        "phase4_ev_positive_not_promoted_count": 0,
        "phase4_ev_mismatch_count": 0,
        "phase4_ev_blocker_counts": {},
        "phase4_ev_positive_family_counts": {},
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields(status),
    }

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=614, path=Path("cycle-614.json"), payload=cycle)]
    )
    closeout = report.to_dict()["phase4_ev_phase_closeout_audit_summary"]
    markdown = render_monetization_operator_report_markdown(report)

    assert "policy-ready" not in markdown.lower()
    assert closeout["forbidden_readiness_wording_present"] is False
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_regression_fixture_coverage_incomplete": 1,
    }


def test_monetization_report_phase4_closeout_audit_blocks_forbidden_readiness_wording_in_rendered_manifest_fields() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    def phase4_payload(cycle_id: int, status: str, **overrides: object) -> dict[str, object]:
        payload: dict[str, object] = {
            "cycle_id": cycle_id,
            "phase4_ev_status": status,
            "phase4_ev_next_action": _phase4_operator_closeout_fields(status)[
                "phase4_ev_operator_closeout_next_action"
            ],
            "phase4_ev_trusted_ev_row_count": 0,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 0,
            "phase4_ev_positive_candidates": 0,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            **_phase4_operator_closeout_fields(status),
        }
        payload.update(overrides)
        return payload

    cycles = [
        CycleArtifact(
            cycle_id=601,
            path=Path("cycle-601.json"),
            payload=phase4_payload(
                601,
                "phase4_compare_only_evidence_blocked",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_untrusted_or_missing_row_count=1,
                phase4_ev_blocker_counts={"missing_net_ev_after_costs": 1},
            ),
        ),
        CycleArtifact(
            cycle_id=602,
            path=Path("cycle-602.json"),
            payload=phase4_payload(602, "phase4_compare_only_no_trusted_ev_evidence"),
        ),
        CycleArtifact(
            cycle_id=603,
            path=Path("cycle-603.json"),
            payload=phase4_payload(
                603,
                "phase4_compare_only_policy_ev_aligned_for_review",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_current_promotes=1,
                phase4_ev_positive_candidates=1,
                phase4_ev_overlap_count=1,
                internal_debug_note="policy-ready is not rendered",
            ),
        ),
        CycleArtifact(
            cycle_id=604,
            path=Path("cycle-604.json"),
            payload=phase4_payload(
                604,
                "phase4_compare_only_policy_ev_mismatch_detected",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_positive_candidates=1,
                phase4_ev_positive_not_promoted_count=1,
                phase4_ev_mismatch_count=1,
            ),
        ),
    ]

    report = build_monetization_operator_report(
        cycles,
        canary_evidence_manifests=[
            {
                "cycle_id": cycles[-1].cycle_id,
                "preflight_blockers": ["live-ready"],
                "target_adapter_runtime_enabled": False,
                "preflight_operationally_ready": False,
                "cycle_artifact_validated": True,
                "preflight_artifact_validated": True,
            }
        ],
    )
    closeout = report.to_dict()["phase4_ev_promotion_summary"]["phase_closeout_audit_summary"]

    assert "live-ready" in render_monetization_operator_report_markdown(report).lower()
    assert closeout["forbidden_readiness_wording_present"] is True
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_forbidden_readiness_wording_present": 1,
    }



def test_monetization_report_phase4_closeout_audit_blocks_forbidden_readiness_wording_in_phase3_rendered_surface() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact
    from src.reporting.monetization_report import _empty_phase3_ev_governance_summary

    def phase4_payload(cycle_id: int, status: str, **overrides: object) -> dict[str, object]:
        payload: dict[str, object] = {
            "cycle_id": cycle_id,
            "phase4_ev_status": status,
            "phase4_ev_next_action": _phase4_operator_closeout_fields(status)[
                "phase4_ev_operator_closeout_next_action"
            ],
            "phase4_ev_trusted_ev_row_count": 0,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 0,
            "phase4_ev_positive_candidates": 0,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            **_phase4_operator_closeout_fields(status),
        }
        payload.update(overrides)
        return payload

    cycles = [
        CycleArtifact(
            cycle_id=641,
            path=Path("cycle-641.json"),
            payload=phase4_payload(
                641,
                "phase4_compare_only_evidence_blocked",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_untrusted_or_missing_row_count=1,
                phase4_ev_blocker_counts={"missing_net_ev_after_costs": 1},
            ),
        ),
        CycleArtifact(
            cycle_id=642,
            path=Path("cycle-642.json"),
            payload=phase4_payload(642, "phase4_compare_only_no_trusted_ev_evidence"),
        ),
        CycleArtifact(
            cycle_id=643,
            path=Path("cycle-643.json"),
            payload=phase4_payload(
                643,
                "phase4_compare_only_policy_ev_aligned_for_review",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_current_promotes=1,
                phase4_ev_positive_candidates=1,
                phase4_ev_overlap_count=1,
            ),
        ),
        CycleArtifact(
            cycle_id=644,
            path=Path("cycle-644.json"),
            payload=phase4_payload(
                644,
                "phase4_compare_only_policy_ev_mismatch_detected",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_positive_candidates=1,
                phase4_ev_positive_not_promoted_count=1,
                phase4_ev_mismatch_count=1,
            ),
        ),
    ]
    phase3_ev = _empty_phase3_ev_governance_summary()
    phase3_ev.update(
        {
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_positive_ev_watch_families": ("policy-ready",),
        }
    )

    report = build_monetization_operator_report(cycles, phase3_ev_governance_summary=phase3_ev)
    closeout = report.to_dict()["phase4_ev_promotion_summary"]["phase_closeout_audit_summary"]

    assert "policy-ready" in render_monetization_operator_report_markdown(report).lower()
    assert closeout["forbidden_readiness_wording_present"] is True
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_forbidden_readiness_wording_present": 1,
    }



def test_monetization_report_phase4_closeout_audit_requires_generated_artifact_regression_coverage() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    generated_status = "phase4_compare_only_policy_ev_aligned_for_review"
    generated_cycle = {
        "cycle_id": 621,
        "phase4_ev_status": generated_status,
        "phase4_ev_next_action": "continue_phase4_compare_only_observation",
        "phase4_ev_trusted_ev_row_count": 1,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_current_promotes": 1,
        "phase4_ev_positive_candidates": 1,
        "phase4_ev_overlap_count": 1,
        "phase4_ev_current_promoted_ev_negative_count": 0,
        "phase4_ev_positive_not_promoted_count": 0,
        "phase4_ev_mismatch_count": 0,
        "phase4_ev_blocker_counts": {},
        "phase4_ev_positive_family_counts": {},
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields(generated_status),
    }
    synthetic_statuses = [
        "phase4_compare_only_evidence_blocked",
        "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_compare_only_policy_ev_mismatch_detected",
    ]
    synthetic_cycles = [
        {
            "cycle_id": 622 + index,
            "phase4_ev_status": status,
            "phase4_ev_next_action": _phase4_operator_closeout_fields(status)[
                "phase4_ev_operator_closeout_next_action"
            ],
            "phase4_ev_trusted_ev_row_count": 1 if "mismatch" in status else 0,
            "phase4_ev_untrusted_or_missing_row_count": (
                1 if status == "phase4_compare_only_evidence_blocked" else 0
            ),
            "phase4_ev_current_promotes": 0,
            "phase4_ev_positive_candidates": 1 if "mismatch" in status else 0,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 1 if "mismatch" in status else 0,
            "phase4_ev_mismatch_count": 1 if "mismatch" in status else 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            **_phase4_operator_closeout_fields(status),
        }
        for index, status in enumerate(synthetic_statuses)
    ]

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=621, path=Path("cycle-621.json"), payload=generated_cycle), *synthetic_cycles]
    )

    closeout = report.to_dict()["phase4_ev_promotion_summary"]["phase_closeout_audit_summary"]

    assert report.to_dict()["phase4_ev_promotion_summary"]["regression_fixture_summary"]["coverage_complete"] is True
    assert closeout["status"] == "phase4_ev_phase_closeout_blocked"
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_regression_fixture_coverage_incomplete": 1
    }



def test_monetization_report_phase4_closeout_audit_uses_generated_classified_coverage() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    def stale_labeled_payload(cycle_id: int, declared_status: str) -> dict[str, object]:
        return {
            "cycle_id": cycle_id,
            "phase4_ev_status": declared_status,
            "phase4_ev_next_action": _phase4_operator_closeout_fields(declared_status)[
                "phase4_ev_operator_closeout_next_action"
            ],
            "phase4_ev_trusted_ev_row_count": 0,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 0,
            "phase4_ev_positive_candidates": 0,
            "phase4_ev_overlap_count": 0,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            **_phase4_operator_closeout_fields(declared_status),
        }

    cycles = [
        CycleArtifact(
            cycle_id=631 + index,
            path=Path(f"cycle-{631 + index}.json"),
            payload=stale_labeled_payload(631 + index, status),
        )
        for index, status in enumerate(
            [
                "phase4_compare_only_evidence_blocked",
                "phase4_compare_only_no_trusted_ev_evidence",
                "phase4_compare_only_policy_ev_aligned_for_review",
                "phase4_compare_only_policy_ev_mismatch_detected",
            ]
        )
    ]

    closeout = build_monetization_operator_report(cycles).to_dict()[
        "phase4_ev_phase_closeout_audit_summary"
    ]

    assert closeout["status"] == "phase4_ev_phase_closeout_blocked"
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_regression_fixture_coverage_incomplete": 1,
    }



def test_monetization_report_phase4_closeout_audit_blocks_generated_artifact_repairs() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=701, path=Path("cycle-701.json"), payload={"cycle_id": 701})]
    )

    closeout = report.to_dict()["phase4_ev_promotion_summary"]["phase_closeout_audit_summary"]

    assert closeout["status"] == "phase4_ev_phase_closeout_blocked"
    assert closeout["closeout_complete"] is False
    assert closeout["observe_only_collection_allowed"] is False
    assert closeout["remaining_blocker_counts"] == {
        "phase4_ev_regression_fixture_coverage_incomplete": 1,
        "phase4_ev_generated_artifact_snapshot_repair_required": 1,
    }



def test_monetization_report_generated_snapshot_ignores_in_memory_closeout_issues() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    generated_payload = {
        "cycle_id": 401,
        "phase4_ev_status": "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_ev_next_action": "repair_expected_value_evidence_before_alignment_review",
        "phase4_ev_trusted_ev_row_count": 0,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields("phase4_compare_only_no_trusted_ev_evidence"),
    }
    stale_memory_payload = {
        "cycle_id": 402,
        "phase4_ev_status": "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_ev_next_action": "repair_expected_value_evidence_before_alignment_review",
        "phase4_ev_trusted_ev_row_count": 0,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        "phase4_ev_operator_closeout_source_status": "phase4_compare_only_policy_ev_aligned_for_review",
        "phase4_ev_operator_closeout_status": "phase4_ev_operator_closeout_human_review_only",
        "phase4_ev_operator_closeout_next_action": "continue_phase4_compare_only_observation",
        "phase4_ev_operator_closeout_advisory_only": True,
        "phase4_ev_operator_closeout_not_for_runtime_policy": True,
        "phase4_ev_operator_closeout_runtime_policy_changed": False,
        "phase4_ev_operator_closeout_live_execution_authorized": False,
        "phase4_ev_operator_closeout_clob_submission_authorized": False,
        "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
    }

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=401, path=Path("cycle-401.json"), payload=generated_payload), stale_memory_payload]
    )
    promotion = report.to_dict()["phase4_ev_promotion_summary"]
    snapshot = promotion["generated_artifact_snapshot_summary"]

    assert promotion["operator_closeout_consistency_summary"]["status"] == "phase4_ev_operator_closeout_repair_required"
    assert snapshot["status"] == "phase4_ev_generated_artifact_snapshot_consistent"
    assert snapshot["generated_cycle_count"] == 1
    assert snapshot["consistent_generated_cycle_count"] == 1
    assert snapshot["inconsistent_generated_cycle_count"] == 0
    assert snapshot["issue_counts"] == {}




def test_monetization_report_generated_snapshot_uses_artifact_cycle_id_and_sorted_latest() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    older = {
        "phase4_ev_status": "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_ev_next_action": "repair_expected_value_evidence_before_alignment_review",
        "phase4_ev_trusted_ev_row_count": 0,
        "phase4_ev_untrusted_or_missing_row_count": 0,
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
        **_phase4_operator_closeout_fields("phase4_compare_only_no_trusted_ev_evidence"),
    }
    newer = {"cycle_id": None}

    report = build_monetization_operator_report(
        [
            CycleArtifact(cycle_id=502, path=Path("cycle-502.json"), payload=newer),
            CycleArtifact(cycle_id=501, path=Path("cycle-501.json"), payload=older),
        ]
    )

    snapshot = report.to_dict()["phase4_ev_promotion_summary"]["generated_artifact_snapshot_summary"]

    assert snapshot["status"] == "phase4_ev_generated_artifact_snapshot_repair_required"
    assert snapshot["generated_cycle_count"] == 2
    assert snapshot["consistent_generated_cycle_count"] == 1
    assert snapshot["inconsistent_generated_cycle_count"] == 1
    assert snapshot["latest_cycle_id"] == 502
    assert snapshot["latest_phase4_ev_status"] == ""
    assert snapshot["issue_counts"] == {"phase4_ev_generated_artifact_phase4_payload_missing": 1}


def test_monetization_report_generated_snapshot_fails_closed_for_generated_artifact_without_phase4() -> None:
    from pathlib import Path

    from src.reporting.cycle_artifacts import CycleArtifact

    report = build_monetization_operator_report(
        [CycleArtifact(cycle_id=501, path=Path("cycle-501.json"), payload={"cycle_id": 501})]
    )

    snapshot = report.to_dict()["phase4_ev_promotion_summary"]["generated_artifact_snapshot_summary"]

    assert snapshot["status"] == "phase4_ev_generated_artifact_snapshot_repair_required"
    assert snapshot["generated_cycle_count"] == 1
    assert snapshot["consistent_generated_cycle_count"] == 0
    assert snapshot["inconsistent_generated_cycle_count"] == 1
    assert snapshot["latest_cycle_id"] == 501
    assert snapshot["latest_phase4_ev_status"] == ""
    assert snapshot["issue_counts"] == {"phase4_ev_generated_artifact_phase4_payload_missing": 1}


def test_monetization_report_generated_snapshot_ignores_in_memory_phase4_rows() -> None:
    report = build_monetization_operator_report(
        [
            {
                "cycle_id": 321,
                "phase4_ev_status": "phase4_compare_only_no_trusted_ev_evidence",
                "phase4_ev_next_action": "repair_expected_value_evidence_before_alignment_review",
                "phase4_ev_trusted_ev_row_count": 0,
                "phase4_ev_untrusted_or_missing_row_count": 0,
                "phase4_ev_compare_only_advisory_only": True,
                "phase4_ev_not_for_runtime_policy": True,
                "phase4_ev_promotion_policy_changed": False,
                "phase4_ev_live_execution_authorized": False,
                "phase4_ev_clob_submission_authorized": False,
                "phase4_ev_clob_cancellation_authorized": False,
                **_phase4_operator_closeout_fields("phase4_compare_only_no_trusted_ev_evidence"),
            }
        ]
    )

    snapshot = report.to_dict()["phase4_ev_promotion_summary"]["generated_artifact_snapshot_summary"]

    assert snapshot["status"] == "phase4_ev_generated_artifact_snapshot_consistent"
    assert snapshot["generated_cycle_count"] == 0
    assert snapshot["consistent_generated_cycle_count"] == 0
    assert snapshot["inconsistent_generated_cycle_count"] == 0
    assert snapshot["latest_cycle_id"] == 0
    assert snapshot["latest_phase4_ev_status"] == "missing"
    assert snapshot["promotion_authorized"] is False
    assert snapshot["live_execution_authorized"] is False


def test_monetization_report_phase4_operator_closeout_consistency_blocks_stale_next_action() -> None:
    cycle = _artifact(86, [_segment("alpha", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_status": "phase4_compare_only_policy_ev_mismatch_detected",
            "phase4_ev_next_action": "review_ev_policy_alignment_without_changing_runtime_policy",
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 2,
            "phase4_ev_overlap_count": 1,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 1,
            "phase4_ev_mismatch_count": 1,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {"alpha": 2},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            "phase4_ev_operator_closeout_status": "phase4_ev_operator_closeout_review_required",
            "phase4_ev_operator_closeout_source_status": "phase4_compare_only_policy_ev_mismatch_detected",
            "phase4_ev_operator_closeout_next_action": "continue_phase4_compare_only_observation",
            "phase4_ev_operator_closeout_advisory_only": True,
            "phase4_ev_operator_closeout_not_for_runtime_policy": True,
            "phase4_ev_operator_closeout_runtime_policy_changed": False,
            "phase4_ev_operator_closeout_live_execution_authorized": False,
            "phase4_ev_operator_closeout_clob_submission_authorized": False,
            "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
        }
    )

    summary = build_monetization_operator_report([cycle]).to_dict()["phase4_ev_promotion_summary"]
    consistency = summary["operator_closeout_consistency_summary"]

    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["blocker_counts"]["phase4_ev_operator_closeout_inconsistent"] == 1
    assert consistency["issue_counts"] == {"phase4_ev_operator_closeout_next_action_mismatch": 1}
    assert consistency["reviewer_examples"][0]["expected_operator_closeout_next_action"] == (
        "review_ev_policy_alignment_without_changing_runtime_policy"
    )


def test_monetization_report_phase4_operator_closeout_consistency_passes_generated_closeout() -> None:
    generated = _phase4_cycle(
        83,
        "phase4_compare_only_policy_ev_mismatch_detected",
        trusted=1,
        current_promotes=1,
        positive_candidates=1,
        mismatch=1,
    )
    generated.update(
        {
            "phase4_ev_operator_closeout_source_status": "phase4_compare_only_policy_ev_mismatch_detected",
            "phase4_ev_operator_closeout_status": "phase4_ev_operator_closeout_review_required",
            "phase4_ev_operator_closeout_next_action": "review_ev_policy_alignment_without_changing_runtime_policy",
            "phase4_ev_operator_closeout_advisory_only": True,
            "phase4_ev_operator_closeout_not_for_runtime_policy": True,
            "phase4_ev_operator_closeout_runtime_policy_changed": False,
            "phase4_ev_operator_closeout_live_execution_authorized": False,
            "phase4_ev_operator_closeout_clob_submission_authorized": False,
            "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
        }
    )

    report = build_monetization_operator_report([generated])
    consistency = report.to_dict()["phase4_ev_promotion_summary"]["operator_closeout_consistency_summary"]

    assert consistency["status"] == "phase4_ev_operator_closeout_consistent"
    assert consistency["issue_counts"] == {}
    assert consistency["reviewer_examples"] == []


def test_monetization_report_phase4_regression_fixture_coverage_complete() -> None:
    report = build_monetization_operator_report(
        [
            _phase4_cycle(
                61,
                "phase4_compare_only_policy_ev_aligned_for_review",
                trusted=1,
                current_promotes=1,
                positive_candidates=1,
                overlap=1,
                families={"aligned": 1},
            ),
            _phase4_cycle(
                62,
                "phase4_compare_only_evidence_blocked",
                trusted=1,
                untrusted=1,
                positive_candidates=1,
                positive_not_promoted=1,
                mismatch=1,
                blockers={"missing_expected_value_diagnostics": 1},
                families={"blocked": 1},
            ),
            _phase4_cycle(
                63,
                "phase4_compare_only_policy_ev_mismatch_detected",
                trusted=2,
                current_promotes=1,
                positive_candidates=1,
                current_promoted_ev_negative=1,
                positive_not_promoted=1,
                mismatch=2,
                families={"mismatch": 1},
            ),
            _phase4_cycle(
                64,
                "phase4_compare_only_no_trusted_ev_evidence",
                trusted=0,
            ),
        ]
    )

    payload = report.to_dict()
    coverage = payload["phase4_ev_regression_fixture_summary"]

    assert coverage == {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "coverage_complete": True,
        "coverage_status": "phase4_ev_regression_fixture_coverage_complete",
        "next_action": "continue_phase4_cli_snapshot_regression",
        "production_like_cycle_count": 4,
        "required_cases": [
            "phase4_compare_only_evidence_blocked",
            "phase4_compare_only_no_trusted_ev_evidence",
            "phase4_compare_only_policy_ev_aligned_for_review",
            "phase4_compare_only_policy_ev_mismatch_detected",
        ],
        "observed_cases": [
            "phase4_compare_only_evidence_blocked",
            "phase4_compare_only_no_trusted_ev_evidence",
            "phase4_compare_only_policy_ev_aligned_for_review",
            "phase4_compare_only_policy_ev_mismatch_detected",
        ],
        "missing_cases": [],
        "status_counts": {
            "phase4_compare_only_evidence_blocked": 1,
            "phase4_compare_only_no_trusted_ev_evidence": 1,
            "phase4_compare_only_policy_ev_aligned_for_review": 1,
            "phase4_compare_only_policy_ev_mismatch_detected": 1,
        },
        "runtime_policy_changed": False,
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
    }

    markdown = render_monetization_operator_report_markdown(report)
    assert "- regression_fixture_coverage: complete=true" in markdown
    assert "missing=none" in markdown
    assert "observed=phase4_compare_only_evidence_blocked" in markdown
    assert "promotion_authorized=true" not in markdown.lower()
    assert "live_execution_authorized=true" not in markdown.lower()


def test_monetization_report_phase4_regression_fixture_coverage_fails_closed_when_cases_missing() -> None:
    report = build_monetization_operator_report(
        [
            _phase4_cycle(
                65,
                "phase4_compare_only_evidence_blocked",
                trusted=1,
                untrusted=1,
                blockers={"unsafe_expected_value_scope_flags": 1},
            )
        ]
    )

    payload = report.to_dict()
    coverage = payload["phase4_ev_regression_fixture_summary"]

    assert coverage["coverage_complete"] is False
    assert coverage["observed_cases"] == ["phase4_compare_only_evidence_blocked"]
    assert coverage["missing_cases"] == [
        "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_compare_only_policy_ev_aligned_for_review",
        "phase4_compare_only_policy_ev_mismatch_detected",
    ]
    assert coverage["promotion_authorized"] is False
    assert coverage["runtime_policy_changed"] is False

    markdown = render_monetization_operator_report_markdown(report)
    assert "- regression_fixture_coverage: complete=false" in markdown
    assert "missing=phase4_compare_only_no_trusted_ev_evidence" in markdown
    assert "promotion-ready" not in markdown.lower()
    assert "execution-ready" not in markdown.lower()




def test_monetization_report_phase4_regression_fixture_coverage_uses_classified_status() -> None:
    stale_aligned = _phase4_cycle(
        66,
        "phase4_compare_only_policy_ev_aligned_for_review",
        trusted=1,
        untrusted=1,
        current_promotes=1,
        positive_candidates=1,
        overlap=1,
        families={"stale": 1},
    )

    summary = build_monetization_operator_report([stale_aligned]).to_dict()[
        "phase4_ev_regression_fixture_summary"
    ]

    assert summary["observed_cases"] == ["phase4_compare_only_evidence_blocked"]
    assert summary["status_counts"] == {"phase4_compare_only_evidence_blocked": 1}
    assert "phase4_compare_only_policy_ev_aligned_for_review" in summary["missing_cases"]




def test_monetization_report_phase4_regression_fixture_coverage_uses_mismatch_count() -> None:
    mismatch_only = _phase4_cycle(
        67,
        "",
        trusted=1,
        mismatch=1,
    )
    stale_mismatch = _phase4_cycle(
        68,
        "phase4_compare_only_policy_ev_aligned_for_review",
        trusted=1,
        mismatch=1,
    )

    observed = build_monetization_operator_report([mismatch_only, stale_mismatch]).to_dict()[
        "phase4_ev_regression_fixture_summary"
    ]

    assert observed["observed_cases"] == ["phase4_compare_only_policy_ev_mismatch_detected"]
    assert observed["status_counts"] == {"phase4_compare_only_policy_ev_mismatch_detected": 2}




def test_monetization_report_phase4_regression_fixture_coverage_ignores_legacy_cycles() -> None:
    legacy = _artifact(69, [_segment("legacy", "positive_watch")])
    aligned = _phase4_cycle(70, "phase4_compare_only_policy_ev_aligned_for_review", trusted=1)
    blocked = _phase4_cycle(
        71,
        "phase4_compare_only_evidence_blocked",
        trusted=1,
        untrusted=1,
        blockers={"missing_expected_value_diagnostics": 1},
    )
    mismatch = _phase4_cycle(
        72,
        "phase4_compare_only_policy_ev_mismatch_detected",
        trusted=1,
        mismatch=1,
    )

    summary = build_monetization_operator_report([legacy, aligned, blocked, mismatch]).to_dict()[
        "phase4_ev_regression_fixture_summary"
    ]

    assert summary["coverage_complete"] is False
    assert summary["missing_cases"] == ["phase4_compare_only_no_trusted_ev_evidence"]
    assert summary["observed_cases"] == [
        "phase4_compare_only_evidence_blocked",
        "phase4_compare_only_policy_ev_aligned_for_review",
        "phase4_compare_only_policy_ev_mismatch_detected",
    ]




def test_monetization_report_phase4_regression_fixture_coverage_blocks_unsafe_no_trusted_fixture() -> None:
    unsafe_no_trusted = _phase4_cycle(
        73,
        "",
        trusted=0,
        safe_flags=False,
    )
    safe_no_trusted = _phase4_cycle(
        74,
        "",
        trusted=0,
    )

    summary = build_monetization_operator_report([unsafe_no_trusted, safe_no_trusted]).to_dict()[
        "phase4_ev_regression_fixture_summary"
    ]

    assert summary["observed_cases"] == [
        "phase4_compare_only_evidence_blocked",
        "phase4_compare_only_no_trusted_ev_evidence",
    ]
    assert summary["status_counts"] == {
        "phase4_compare_only_evidence_blocked": 1,
        "phase4_compare_only_no_trusted_ev_evidence": 1,
    }




def test_monetization_report_cli_renders_phase4_production_like_fixture_snapshot_json(tmp_path, capsys) -> None:
    fixtures = [
        _phase4_cycle(
            81,
            "phase4_compare_only_policy_ev_aligned_for_review",
            trusted=1,
            current_promotes=1,
            positive_candidates=1,
            overlap=1,
            families={"aligned": 1},
        ),
        _phase4_cycle(
            82,
            "phase4_compare_only_evidence_blocked",
            trusted=1,
            untrusted=1,
            blockers={"missing_expected_value_diagnostics": 1},
            families={"blocked": 1},
        ),
        _phase4_cycle(
            83,
            "phase4_compare_only_policy_ev_mismatch_detected",
            trusted=1,
            mismatch=1,
            families={"mismatch": 1},
        ),
        _phase4_cycle(84, "phase4_compare_only_no_trusted_ev_evidence", trusted=0),
    ]
    for fixture in fixtures:
        (tmp_path / f"cycle-{fixture['cycle_id']}.json").write_text(json.dumps(fixture), encoding="utf-8")

    assert main([str(tmp_path), "--latest-n", "4", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    fixture_summary = payload["phase4_ev_regression_fixture_summary"]
    nested_fixture_summary = payload["phase4_ev_promotion_summary"]["regression_fixture_summary"]

    assert fixture_summary["coverage_complete"] is True
    assert fixture_summary["coverage_status"] == "phase4_ev_regression_fixture_coverage_complete"
    assert fixture_summary["next_action"] == "continue_phase4_cli_snapshot_regression"
    assert fixture_summary["production_like_cycle_count"] == 4
    assert nested_fixture_summary == fixture_summary
    assert payload["phase4_ev_promotion_summary"]["status"] == "phase4_compare_only_evidence_blocked"
    assert payload["phase4_ev_promotion_summary"]["promotion_policy_changed"] is False
    assert payload["phase4_ev_promotion_summary"]["live_execution_authorized"] is False
    assert payload["phase4_ev_promotion_summary"]["clob_submission_authorized"] is False
    assert payload["phase4_ev_promotion_summary"]["clob_cancellation_authorized"] is False


def test_monetization_report_cli_renders_phase4_fixture_snapshot_markdown_next_action(tmp_path, capsys) -> None:
    aligned = _phase4_cycle(
        85,
        "phase4_compare_only_policy_ev_aligned_for_review",
        trusted=1,
        current_promotes=1,
        positive_candidates=1,
        overlap=1,
    )
    blocked = _phase4_cycle(
        86,
        "phase4_compare_only_evidence_blocked",
        trusted=1,
        untrusted=1,
        blockers={"missing_expected_value_diagnostics": 1},
    )
    for fixture in (aligned, blocked):
        (tmp_path / f"cycle-{fixture['cycle_id']}.json").write_text(json.dumps(fixture), encoding="utf-8")

    assert main([str(tmp_path), "--latest-n", "2", "--format", "markdown"]) == 0

    markdown = capsys.readouterr().out
    assert "- regression_fixture_coverage: complete=false" in markdown
    assert "status=phase4_ev_regression_fixture_coverage_incomplete" in markdown
    assert "next=add_missing_phase4_regression_fixture_cases" in markdown
    assert "production_like_cycles=2" in markdown
    assert "missing=phase4_compare_only_no_trusted_ev_evidence" in markdown
    forbidden_ready_tokens = [f"{prefix}-ready" for prefix in ("promotion", "live", "execution", "clob")]
    assert all(token not in markdown.lower() for token in forbidden_ready_tokens)

def test_monetization_report_phase4_summary_handles_legacy_no_evidence_without_unsafe_auth_blocker() -> None:
    report = build_monetization_operator_report([_artifact(48, [_segment("alpha", "positive_watch")])])

    summary = report.to_dict()["phase4_ev_promotion_summary"]

    assert summary["status"] == "phase4_compare_only_no_trusted_ev_evidence"
    assert summary["blocker_counts"] == {}
    assert summary["trusted_ev_row_count"] == 0
    assert summary["promotion_policy_changed"] is False


def test_monetization_report_phase4_summary_uses_canonical_aligned_status() -> None:
    cycle = _artifact(49, [_segment("alpha", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_status": "phase4_compare_only_policy_ev_aligned_for_review",
            **_phase4_operator_closeout_fields("phase4_compare_only_policy_ev_aligned_for_review"),
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_overlap_count": 1,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {"alpha": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    summary = build_monetization_operator_report([cycle]).to_dict()["phase4_ev_promotion_summary"]

    assert summary["status"] == "phase4_compare_only_policy_ev_aligned_for_review"
    assert summary["blocker_counts"] == {}


def test_monetization_report_phase4_summary_blocks_unsafe_source_scope_flags() -> None:
    cycle = _artifact(50, [_segment("alpha", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_status": "phase4_compare_only_policy_ev_aligned_for_review",
            **_phase4_operator_closeout_fields("phase4_compare_only_policy_ev_aligned_for_review"),
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_overlap_count": 1,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {"alpha": 1},
            "phase4_ev_compare_only_advisory_only": False,
            "phase4_ev_not_for_runtime_policy": False,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    summary = build_monetization_operator_report([cycle]).to_dict()["phase4_ev_promotion_summary"]

    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["blocker_counts"] == {"phase4_ev_authorization_flags_unsafe": 1}


def test_monetization_report_phase4_summary_blocks_untrusted_rows_without_blocker_counts() -> None:
    cycle = _artifact(51, [_segment("alpha", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_status": "phase4_compare_only_policy_ev_aligned_for_review",
            **_phase4_operator_closeout_fields("phase4_compare_only_policy_ev_aligned_for_review"),
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 2,
            "phase4_ev_current_promotes": 1,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_overlap_count": 1,
            "phase4_ev_current_promoted_ev_negative_count": 0,
            "phase4_ev_positive_not_promoted_count": 0,
            "phase4_ev_mismatch_count": 0,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_positive_family_counts": {"alpha": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    summary = build_monetization_operator_report([cycle]).to_dict()["phase4_ev_promotion_summary"]

    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["blocker_counts"] == {"untrusted_or_missing_ev_rows_present": 2}
    assert summary["reviewer_examples"] == [
        {
            "cycle_id": 51,
            "status": "phase4_compare_only_policy_ev_aligned_for_review",
            "review_focus": "repair_ev_evidence",
            "current_promoted_ev_negative_count": 0,
            "positive_not_promoted_count": 0,
            "untrusted_or_missing_row_count": 2,
            "blockers": {"untrusted_or_missing_ev_rows_present": 2},
            "positive_families": {"alpha": 1},
            "next_action": "repair_expected_value_evidence_before_alignment_review",
        }
    ]


def test_monetization_report_pre_phase4_audit_blocks_unsafe_phase3_scope() -> None:
    report = build_monetization_operator_report(
        [_artifact(44, [_segment("alpha", "positive_watch")])],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": False,
            "phase3_ev_governance_not_for_runtime_policy": False,
            "phase3_ev_candidate_ev_governance_families": ("alpha",),
            "phase3_ev_positive_ev_watch_families": (),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_reviewer_decision_rows": (),
            "phase3_ev_reviewer_status_counts": {"ready_for_phase3_ev_review": 1},
            "phase3_ev_reviewer_blocker_group_counts": {},
            "phase3_ev_reviewer_next_action_counts": {},
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_review_scope": {
                "advisory_only": False,
                "not_for_runtime_policy": False,
                "human_review_required_before_policy_change": False,
                "promotion_authorized": True,
                "live_execution_authorized": True,
                "clob_submission_authorized": True,
                "clob_cancellation_authorized": True,
            },
            "phase3_ev_reviewer_evidence_gap_counts": {},
            "phase3_ev_reviewer_ready_family_count": 1,
            "phase3_ev_reviewer_blocked_family_count": 0,
            "phase3_ev_reviewer_human_review_required_family_count": 1,
            "phase3_ev_reviewer_evidence_gap_matrix": (),
        },
    )

    audit = report.to_dict()["phase3_ev_pre_phase4_readiness_summary"]
    assert audit["status"] == "blocked_before_phase4_planning"
    assert audit["blockers"] == ["phase3_ev_scope_flags_unsafe"]
    assert audit["phase4_execution_authorized"] is False
    assert audit["live_execution_authorized"] is False


def test_monetization_report_pre_phase4_audit_blocks_readiness_blocker_names_without_families() -> None:
    cycle = _artifact(45, [_segment("alpha", "candidate_live_canary")])
    cycle["profitability_live_readiness_blockers"] = ["legacy_transport_active"]
    cycle["profitability_live_readiness_blocked_families"] = []

    report = build_monetization_operator_report(
        [cycle],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_candidate_ev_governance_families": ("alpha",),
            "phase3_ev_positive_ev_watch_families": (),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_reviewer_decision_rows": (),
            "phase3_ev_reviewer_status_counts": {"ready_for_phase3_ev_review": 1},
            "phase3_ev_reviewer_blocker_group_counts": {},
            "phase3_ev_reviewer_next_action_counts": {},
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_review_scope": {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "human_review_required_before_policy_change": True,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
            "phase3_ev_reviewer_evidence_gap_counts": {},
            "phase3_ev_reviewer_ready_family_count": 1,
            "phase3_ev_reviewer_blocked_family_count": 0,
            "phase3_ev_reviewer_human_review_required_family_count": 1,
            "phase3_ev_reviewer_evidence_gap_matrix": (),
        },
    )

    audit = report.to_dict()["phase3_ev_pre_phase4_readiness_summary"]
    assert audit["status"] == "blocked_before_phase4_planning"
    assert audit["blockers"] == ["monetization_readiness_blockers_present"]


def test_monetization_report_pre_phase4_audit_blocks_missing_reviewer_diagnostics() -> None:
    report = build_monetization_operator_report(
        [_artifact(46, [_segment("alpha", "positive_watch")])],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_candidate_ev_governance_families": ("alpha",),
            "phase3_ev_review_scope": {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "human_review_required_before_policy_change": True,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
            "phase3_ev_reviewer_ready_family_count": 1,
        },
    )

    audit = report.to_dict()["phase3_ev_pre_phase4_readiness_summary"]
    assert audit["status"] == "blocked_before_phase4_planning"
    assert audit["blockers"] == ["phase3_ev_reviewer_diagnostics_missing"]


def test_monetization_report_pre_phase4_audit_blocks_missing_phase3_evidence() -> None:
    report = build_monetization_operator_report(
        [_artifact(43, [_segment("alpha", "positive_watch")])],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_candidate_ev_governance_families": (),
            "phase3_ev_positive_ev_watch_families": ("alpha",),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_reviewer_decision_rows": (),
            "phase3_ev_reviewer_status_counts": {"blocked_oos_or_leakage_evidence": 1},
            "phase3_ev_reviewer_blocker_group_counts": {"oos_leakage": 1},
            "phase3_ev_reviewer_next_action_counts": {
                "repair_oos_leakage_evidence_before_ev_review": 1
            },
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_review_scope": {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "human_review_required_before_policy_change": True,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
            "phase3_ev_reviewer_evidence_gap_counts": {
                "forecast_oos_time_split": 1,
                "forecast_leakage_clear": 1,
            },
            "phase3_ev_reviewer_ready_family_count": 0,
            "phase3_ev_reviewer_blocked_family_count": 1,
            "phase3_ev_reviewer_human_review_required_family_count": 0,
            "phase3_ev_reviewer_evidence_gap_matrix": (),
        },
    )

    payload = report.to_dict()
    audit = payload["phase3_ev_pre_phase4_readiness_summary"]
    assert audit["status"] == "blocked_before_phase4_planning"
    assert audit["advisory_only"] is True
    assert audit["not_for_runtime_policy"] is True
    assert audit["phase4_execution_authorized"] is False
    assert audit["live_execution_authorized"] is False
    assert audit["clob_submission_authorized"] is False
    assert audit["blockers"] == [
        "no_ready_phase3_ev_review_family",
        "phase3_ev_evidence_gaps_present",
        "phase3_ev_blocked_families_present",
    ]
    assert audit["next_action"] == "repair_phase3_ev_evidence_before_phase4_planning"

    markdown = render_monetization_operator_report_markdown(report)
    assert "Pre-Phase 4 readiness audit:" in markdown
    assert "- status: blocked_before_phase4_planning" in markdown
    assert "- blockers: no_ready_phase3_ev_review_family, phase3_ev_blocked_families_present, phase3_ev_evidence_gaps_present" in markdown
    assert "- next_action: repair_phase3_ev_evidence_before_phase4_planning" in markdown
    assert "phase4_execution_authorized=true" not in markdown.lower()


def test_monetization_report_renders_phase3_ev_evidence_gap_matrix_with_fail_closed_wording() -> None:
    report = build_monetization_operator_report(
        [_artifact(42, [_segment("alpha", "positive_watch"), _segment("beta", "positive_watch")])],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_candidate_ev_governance_families": (),
            "phase3_ev_positive_ev_watch_families": ("alpha", "beta"),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_reviewer_decision_rows": (),
            "phase3_ev_reviewer_status_counts": {"blocked_safety_flags": 1, "blocked_oos_or_leakage_evidence": 1},
            "phase3_ev_reviewer_blocker_group_counts": {"safety_flags": 1, "oos_leakage": 1},
            "phase3_ev_reviewer_next_action_counts": {
                "restore_advisory_not_runtime_policy_flags_before_review": 1,
                "repair_oos_leakage_evidence_before_ev_review": 1,
            },
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_review_scope": {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "human_review_required_before_policy_change": True,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
            "phase3_ev_reviewer_evidence_gap_counts": {
                "advisory_only_not_runtime_policy": 1,
                "forecast_oos_time_split": 1,
                "forecast_leakage_clear": 1,
            },
            "phase3_ev_reviewer_ready_family_count": 0,
            "phase3_ev_reviewer_blocked_family_count": 2,
            "phase3_ev_reviewer_human_review_required_family_count": 0,
            "phase3_ev_reviewer_evidence_gap_matrix": (
                {
                    "family": "alpha",
                    "reviewer_status": "blocked_safety_flags",
                    "missing_evidence": ("advisory_only_not_runtime_policy",),
                },
                {
                    "family": "beta",
                    "reviewer_status": "blocked_oos_or_leakage_evidence",
                    "missing_evidence": ("forecast_oos_time_split", "forecast_leakage_clear"),
                },
            ),
        },
    )

    markdown = render_monetization_operator_report_markdown(report, top_n=5)

    assert "- evidence_gap_matrix: alpha blocked_safety_flags missing=advisory_only_not_runtime_policy; beta blocked_oos_or_leakage_evidence missing=forecast_oos_time_split,forecast_leakage_clear" in markdown
    assert "repair before advisory EV review" in markdown
    assert "- wording_guardrail: no policy/live/promotion/CLOB authorization from this report; positive EV-like signals require complete advisory evidence chain before review" in markdown
    assert "positive_ev_watch_families: alpha, beta" in markdown
    forbidden_phrases = (
        "policy-ready",
        "live-ready",
        "ready for live",
        "ready for policy",
        "promote to live",
        "authorize clob",
    )
    lowered = markdown.lower()
    for phrase in forbidden_phrases:
        assert phrase not in lowered
    assert "promotion_authorized=true" not in lowered
    assert "clob_submission_authorized=true" not in lowered


def test_monetization_report_full_phase3_ev_output_never_promotes_positive_watch() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                50,
                [
                    _segment("family:tempting_positive", "positive_watch"),
                    _segment("family:blocked", "positive_watch"),
                ],
            )
        ],
        phase3_ev_governance_summary={
            "phase3_ev_governance_advisory_only": True,
            "phase3_ev_governance_not_for_runtime_policy": True,
            "phase3_ev_candidate_ev_governance_families": (),
            "phase3_ev_positive_ev_watch_families": ("tempting_positive", "blocked"),
            "phase3_ev_ev_negative_or_decaying_families": (),
            "phase3_ev_insufficient_ev_evidence_families": (),
            "phase3_ev_reviewer_decision_rows": [
                {
                    "family": "tempting_positive",
                    "ev_governance_label": "positive_ev_watch",
                    "reviewer_status": "watch_collect_more_evidence",
                    "reviewer_next_action": "collect_more_phase3_ev_evidence_before_review",
                    "blocker_groups": {"ev": ["insufficient_holdout_lcb_positive"]},
                },
                {
                    "family": "blocked",
                    "ev_governance_label": "positive_ev_watch",
                    "reviewer_status": "blocked_before_review",
                    "reviewer_next_action": "repair_blockers_before_ev_review",
                    "blocker_groups": {"forecast_quality": ["missing_brier_or_log_loss_improvement"]},
                },
            ],
            "phase3_ev_reviewer_status_counts": {
                "watch_collect_more_evidence": 1,
                "blocked_before_review": 1,
            },
            "phase3_ev_reviewer_blocker_group_counts": {"ev": 1, "forecast_quality": 1},
            "phase3_ev_reviewer_next_action_counts": {
                "collect_more_phase3_ev_evidence_before_review": 1,
                "repair_blockers_before_ev_review": 1,
            },
            "phase3_ev_reviewer_top_blockers": (),
            "phase3_ev_review_scope": {
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "human_review_required_before_policy_change": True,
                "promotion_authorized": False,
                "live_execution_authorized": False,
                "clob_submission_authorized": False,
                "clob_cancellation_authorized": False,
            },
            "phase3_ev_reviewer_evidence_gap_counts": {
                "holdout_lcb_positive": 1,
                "forecast_metrics_complete": 1,
            },
            "phase3_ev_reviewer_ready_family_count": 0,
            "phase3_ev_reviewer_blocked_family_count": 1,
            "phase3_ev_reviewer_human_review_required_family_count": 0,
            "phase3_ev_reviewer_evidence_gap_matrix": (
                {
                    "family": "tempting_positive",
                    "reviewer_status": "watch_collect_more_evidence",
                    "missing_evidence": ("holdout_lcb_positive",),
                },
                {
                    "family": "blocked",
                    "reviewer_status": "blocked_before_review",
                    "missing_evidence": ("forecast_metrics_complete",),
                },
            ),
        },
    )

    markdown = render_monetization_operator_report_markdown(report, top_n=10)
    lowered = markdown.lower()

    assert "positive_ev_watch_families: tempting_positive, blocked" in markdown
    assert "positive EV-like signals require complete advisory evidence chain before review" in markdown
    assert "tempting_positive watch_collect_more_evidence missing=holdout_lcb_positive" in markdown
    assert "blocked blocked_before_review missing=forecast_metrics_complete" in markdown
    assert "candidate_ev_governance_families: none" in markdown
    for forbidden_phrase in (
        "policy-ready",
        "live-ready",
        "ready for live",
        "ready for policy",
        "promote to live",
        "authorize clob",
        "approved for execution",
    ):
        assert forbidden_phrase not in lowered


def test_monetization_report_cli_reads_latest_artifacts(tmp_path, capsys) -> None:
    (tmp_path / "cycle-20.json").write_text(
        json.dumps(_artifact(20, [_segment("family:old", "negative_edge_kill")])),
        encoding="utf-8",
    )
    (tmp_path / "cycle-21.json").write_text(
        json.dumps(_artifact(21, [_segment("family:new", "positive_watch")])),
        encoding="utf-8",
    )

    assert main([str(tmp_path), "--latest-n", "1", "--format", "json"]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["cycle_ids"] == [21]
    assert payload["positive_watch_segments"] == ["family:new"]


def test_monetization_report_adds_horizon_drilldown_and_kill_guidance() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                30,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"5m": 20.0, "30m": 73.0, "2h": 44.0, "24h": 0.0},
                        markout_count_by_horizon={"5m": 0, "30m": 107, "2h": 107, "24h": 0},
                        gate_failures=["mean_net_shadow_pnl_positive", "live_readiness_clear"],
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        sample_count=3000,
                        evidence_count=195,
                        markout_mean_by_horizon={"5m": 0.0, "30m": 75.0, "2h": -737.0, "24h": 0.0},
                        markout_count_by_horizon={"5m": 0, "30m": 86, "2h": 151, "24h": 0},
                        gate_failures=["lower_confidence_bound_net_pnl", "live_readiness_clear"],
                    ),
                    _segment(
                        "family:orderbook_imbalance_reversion",
                        "noisy_monitor",
                        sample_count=900,
                        evidence_count=124,
                        markout_mean_by_horizon={"5m": 0.0, "30m": -46.0, "2h": -60.0, "24h": 0.0},
                        markout_count_by_horizon={"5m": 0, "30m": 123, "2h": 116, "24h": 0},
                    ),
                    _segment(
                        "family:liquidity_vacuum_dislocation",
                        "insufficient_evidence",
                        sample_count=600,
                        evidence_count=14,
                        markout_mean_by_horizon={"30m": 111.0, "2h": -29.0},
                        markout_count_by_horizon={"30m": 14, "2h": 10},
                        gate_failures=["min_resolved_or_markout_samples", "live_readiness_clear"],
                    ),
                ],
            )
        ]
    )

    payload = report.to_dict()

    assert payload["horizon_drilldown_version"] == 1
    assert payload["horizon_drilldown_advisory_only"] is True
    assert payload["horizon_drilldown_not_for_runtime_policy"] is True
    assert payload["best_horizon_watch_segments"] == [
        "family:momentum_exhaustion_reversal",
        "family:spread_dislocation_mean_reversion",
    ]
    assert payload["kill_or_deprioritize_segments"] == ["family:orderbook_imbalance_reversion"]
    assert [row["segment_id"] for row in payload["best_segments"]] == ["family:momentum_exhaustion_reversal"]
    assert [row["segment_id"] for row in payload["watch_segments"]] == [
        "family:momentum_exhaustion_reversal",
        "family:spread_dislocation_mean_reversion",
    ]
    assert [row["segment_id"] for row in payload["kill_segments"]] == ["family:orderbook_imbalance_reversion"]
    assert "do_not_enable_live_from_report" in payload["canary_blockers"]
    assert "no_positive_net_horizon" in payload["canary_blockers"]

    by_segment = {row["segment_id"]: row for row in payload["horizon_drilldowns"]}
    momentum = by_segment["family:momentum_exhaustion_reversal"]
    assert momentum["best_exit_horizon"] == "30m"
    assert momentum["best_net_markout_mean_bps"] == 68.0
    assert momentum["best_horizon_observed_count"] == 107
    assert momentum["horizon_edge_label"] == "positive_horizon_watch"
    assert "live_readiness_clear" in momentum["canary_blockers"]
    assert momentum["confidence_method"] == "aggregate_markout_lcb_floor_stderr_v1"
    assert momentum["lower_confidence_bound_net_markout_bps_by_horizon"]["30m"] > 0

    spread = by_segment["family:spread_dislocation_mean_reversion"]
    assert spread["best_exit_horizon"] == "30m"
    assert spread["horizon_edge_label"] == "short_horizon_watch"
    assert "later_horizon_decay" in spread["horizon_drilldown_flags"]

    orderbook = by_segment["family:orderbook_imbalance_reversion"]
    assert orderbook["horizon_edge_label"] == "deprioritize_or_kill"
    assert "no_positive_net_horizon" in orderbook["canary_blockers"]

    liquidity = by_segment["family:liquidity_vacuum_dislocation"]
    assert liquidity["best_exit_horizon"] == "30m"
    assert liquidity["horizon_edge_label"] == "insufficient_horizon_evidence"
    assert "min_resolved_or_markout_samples" in liquidity["canary_blockers"]


def test_monetization_report_candidate_subsegment_drilldown_is_distribution_only() -> None:
    candidate_evidence = [
        {
            "family": "momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "official",
            "decision": "reject",
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
            "validation_overlay_reasons": ["forecast_shadow_mixed_penalty"],
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": False},
            "expected_value_diagnostics": {
                "price": 0.42,
                "spread_cost_probability_bps": 12.0,
                "positive_after_cost": None,
                "status": "unavailable",
            },
        },
        {
            "family": "momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "official",
            "decision": "monitor",
            "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
            "validation_overlay_reasons": [],
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": True},
            "expected_value_diagnostics": {
                "price": 0.44,
                "spread_cost_probability_bps": 18.0,
                "economics_evidence_complete": True,
                "positive_after_cost": True,
                "status": "available",
            },
        },
        {
            "family": "momentum_exhaustion_reversal",
            "trade_side": "sell",
            "source_type": "secondary",
            "reference_price": 0.83,
            "decision": "reject",
            "promotion_block_reasons": ["low_capacity"],
            "validation_overlay_reasons": ["weak_family"],
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": False},
            "expected_value_diagnostics": {
                "spread_cost_probability_bps": 175.0,
                "positive_after_cost": False,
                "status": "available",
            },
        },
    ]
    report = build_monetization_operator_report(
        [
            _artifact(
                31,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        markout_30m=73.0,
                        markout_2h=44.0,
                    )
                ],
                candidate_evidence=candidate_evidence,
            )
        ]
    )

    payload = report.to_dict()

    assert payload["subsegment_drilldown_version"] == 1
    assert payload["subsegment_drilldown_advisory_only"] is True
    assert payload["subsegment_drilldown_not_for_runtime_policy"] is True
    assert payload["subsegment_drilldown_granularity"] == "candidate_distribution_only"

    first = payload["subsegment_drilldowns"][0]
    assert first["segment_id"] == "family:momentum_exhaustion_reversal"
    assert first["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:official|"
        "price:mid_30_70|spread:0_25bps"
    )
    assert first["candidate_count"] == 2
    assert first["probability_available_count"] == 1
    assert first["missing_probability_count"] == 1
    assert first["positive_ev_count"] == 1
    assert first["decision_counts"] == {"monitor": 1, "reject": 1}
    assert first["promotion_block_reason_counts"] == {"forecast_global_shadow_not_accepted": 2}
    assert first["monetization_granularity"] == "candidate_distribution_only"
    assert payload["action_plan"]["live_canary_allowed"] is False


def test_monetization_report_priority_matrix_ranks_directions_for_monetization() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                40,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                        gate_failures=["live_readiness_clear"],
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        sample_count=3000,
                        evidence_count=86,
                        markout_mean_by_horizon={"30m": 75.0, "2h": -737.0},
                        markout_count_by_horizon={"30m": 86, "2h": 86},
                    ),
                    _segment(
                        "family:orderbook_imbalance_reversion",
                        "noisy_monitor",
                        sample_count=900,
                        evidence_count=123,
                        markout_mean_by_horizon={"30m": -46.0, "2h": -60.0},
                        markout_count_by_horizon={"30m": 123, "2h": 123},
                    ),
                    _segment(
                        "family:liquidity_vacuum_dislocation",
                        "insufficient_evidence",
                        sample_count=600,
                        evidence_count=14,
                        markout_mean_by_horizon={"30m": 111.0, "2h": -29.0},
                        markout_count_by_horizon={"30m": 14, "2h": 10},
                        gate_failures=["min_resolved_or_markout_samples"],
                    ),
                ],
            )
        ]
    )

    payload = report.to_dict()

    assert payload["monetization_priority_matrix_version"] == 1
    assert payload["monetization_priority_matrix_advisory_only"] is True
    assert payload["monetization_priority_matrix_not_for_runtime_policy"] is True

    matrix = payload["monetization_priority_matrix"]
    assert [row["segment_id"] for row in matrix] == [
        "family:momentum_exhaustion_reversal",
        "family:spread_dislocation_mean_reversion",
        "family:liquidity_vacuum_dislocation",
    ]
    assert [row["priority_tier"] for row in matrix] == ["P1", "P2", "P4"]

    low_priority_sink = payload["low_priority_sink_segments"]
    assert [row["segment_id"] for row in low_priority_sink] == ["family:orderbook_imbalance_reversion"]
    assert low_priority_sink[0]["sink_label"] == "low_priority_negative_edge_sink"
    assert low_priority_sink[0]["collection_policy"] == "suppress_from_focus_evidence_collection"
    assert low_priority_sink[0]["operator_next_step"] == "exclude_from_monetization_focus_or_use_as_negative_filter"
    assert low_priority_sink[0]["advisory_only"] is True
    assert low_priority_sink[0]["not_for_runtime_policy"] is True

    momentum = matrix[0]
    assert momentum["priority_label"] == "primary_monetization_focus"
    assert momentum["operator_next_step"] == "rank_focused_subsegments_for_paper_canary"
    assert momentum["best_exit_horizon"] == "30m"
    assert momentum["best_net_markout_mean_bps"] == 68.0
    assert momentum["evidence_count"] == 107
    assert momentum["advisory_only"] is True
    assert momentum["not_for_runtime_policy"] is True

    spread = matrix[1]
    assert spread["priority_label"] == "short_horizon_experiment"
    assert spread["operator_next_step"] == "test_30m_only_exit_and_latency_sensitivity"
    assert "later_horizon_decay" in spread["rationale_flags"]

    liquidity = matrix[2]
    assert liquidity["priority_label"] == "evidence_backlog"
    assert liquidity["operator_next_step"] == "collect_more_evidence_before_priority_upgrade"



def test_monetization_report_focused_subsegment_ranking_is_investigation_only() -> None:
    candidate_evidence = [
        *[
            {
                "family": "momentum_exhaustion_reversal",
                "trade_side": "buy",
                "source_type": "official",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": True},
                "expected_value_diagnostics": {
                    "price": 0.43,
                    "spread_cost_probability_bps": 12.0,
                    "economics_evidence_complete": True,
                    "positive_after_cost": True,
                },
            }
            for _ in range(3)
        ],
        *[
            {
                "family": "momentum_exhaustion_reversal",
                "trade_side": "sell",
                "source_type": "media_or_other",
                "decision": "reject",
                "expected_value_input_diagnostics": {"probability_available": False},
                "expected_value_diagnostics": {
                    "price": 0.22,
                    "spread_cost_probability_bps": 80.0,
                    "positive_after_cost": False,
                },
            }
            for _ in range(2)
        ],
        *[
            {
                "family": "spread_dislocation_mean_reversion",
                "trade_side": "buy",
                "source_type": "official",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": True},
                "expected_value_diagnostics": {
                    "price": 0.51,
                    "spread_cost_probability_bps": 18.0,
                    "economics_evidence_complete": True,
                    "positive_after_cost": True,
                },
            }
            for _ in range(2)
        ],
    ]
    report = build_monetization_operator_report(
        [
            _artifact(
                41,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        sample_count=3000,
                        evidence_count=86,
                        markout_mean_by_horizon={"30m": 75.0, "2h": -737.0},
                        markout_count_by_horizon={"30m": 86, "2h": 86},
                    ),
                ],
                candidate_evidence=candidate_evidence,
            )
        ]
    )

    payload = report.to_dict()

    assert payload["focused_subsegment_ranking_version"] == 1
    assert payload["focused_subsegment_ranking_advisory_only"] is True
    assert payload["focused_subsegment_ranking_not_for_runtime_policy"] is True
    assert payload["focused_subsegment_ranking_granularity"] == "candidate_distribution_only"

    ranking = payload["focused_subsegment_rankings"]
    assert ranking
    assert ranking[0]["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:official|price:mid_30_70|spread:0_25bps"
    )
    assert ranking[0]["parent_priority_tier"] == "P1"
    assert ranking[0]["parent_priority_label"] == "primary_monetization_focus"
    assert ranking[0]["candidate_count"] == 3
    assert ranking[0]["probability_available_count"] == 3
    assert ranking[0]["positive_ev_count"] == 3
    assert ranking[0]["ranking_basis"] == "parent_priority_then_candidate_distribution"
    assert ranking[0]["ranking_intent"] == "investigate_first_not_runtime_policy"
    assert ranking[0]["advisory_only"] is True
    assert ranking[0]["not_for_runtime_policy"] is True

    assert all(row["parent_priority_tier"] in {"P1", "P2"} for row in ranking)
    assert any(
        row["subsegment_id"].startswith("family:spread_dislocation_mean_reversion")
        and row["parent_priority_tier"] == "P2"
        for row in ranking
    )



def test_monetization_report_adds_advisory_fill_capacity_diagnostics_for_focused_rows() -> None:
    artifact = _artifact(
        42,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            )
        ],
    )
    artifact["monetization_candidate_distribution_version"] = 1
    artifact["monetization_candidate_distribution_advisory_only"] = True
    artifact["monetization_candidate_distribution_not_for_runtime_policy"] = True
    artifact["monetization_candidate_distribution_rows"] = [
        {
            "candidate_key": "mom-supported",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.43,
            "requested_notional": 5.0,
            "executable_notional": 5.0,
            "capacity_notional": 40.0,
            "spread_bps": 18.0,
            "expected_value_input_diagnostics": {"probability_available": True},
            "expected_value_diagnostics": {
                "price": 0.43,
                "spread_cost_probability_bps": 12.0,
                "economics_evidence_complete": True,
                "positive_after_cost": True,
            },
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
        {
            "candidate_key": "mom-weak-liquidity",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.44,
            "requested_notional": 5.0,
            "executable_notional": 2.0,
            "capacity_notional": 10.0,
            "spread_bps": 75.0,
            "expected_value_input_diagnostics": {"probability_available": True},
            "expected_value_diagnostics": {
                "price": 0.44,
                "spread_cost_probability_bps": 75.0,
                "positive_after_cost": False,
            },
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
    ]

    report = build_monetization_operator_report([artifact])
    payload = report.to_dict()

    assert payload["fill_capacity_diagnostic_version"] == 1
    assert payload["fill_capacity_diagnostic_advisory_only"] is True
    assert payload["fill_capacity_diagnostic_not_for_runtime_policy"] is True
    diagnostics = payload["fill_capacity_diagnostics"]
    constrained = [
        row for row in diagnostics if row["fill_capacity_label"] == "capacity_constrained"
    ]
    assert constrained
    diagnostic = constrained[0]
    assert diagnostic["segment_id"] == "family:momentum_exhaustion_reversal"
    assert diagnostic["fill_input_available_count"] == 1
    assert diagnostic["weak_liquidity_count"] == 1
    assert diagnostic["executable_fill_ratio_mean"] == 0.4
    assert diagnostic["depth_utilization_mean"] == 0.5
    assert diagnostic["spread_bps_mean"] == 75.0
    assert diagnostic["fill_capacity_blockers"] == [
        "high_depth_utilization",
        "insufficient_executable_fill_ratio",
        "wide_spread",
    ]
    assert diagnostic["advisory_only"] is True
    assert diagnostic["not_for_runtime_policy"] is True
    assert any(row["fill_capacity_label"] == "capacity_supported" for row in diagnostics)

    markdown = render_monetization_operator_report_markdown(report)
    assert "Fill/capacity diagnostics:" in markdown
    assert "family:momentum_exhaustion_reversal: capacity_constrained" in markdown



def test_monetization_report_focused_subsegment_gaps_explain_missing_primary_focus_evidence() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                42,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        sample_count=3000,
                        evidence_count=86,
                        markout_mean_by_horizon={"30m": 75.0, "2h": -737.0},
                        markout_count_by_horizon={"30m": 86, "2h": 86},
                    ),
                ],
                candidate_evidence=[
                    {
                        "family": "spread_dislocation_mean_reversion",
                        "trade_side": "buy",
                        "source_type": "official",
                        "decision": "monitor",
                        "expected_value_input_diagnostics": {"probability_available": True},
                        "expected_value_diagnostics": {
                            "price": 0.51,
                            "spread_cost_probability_bps": 18.0,
                            "economics_evidence_complete": True,
                            "positive_after_cost": True,
                        },
                    }
                ],
            )
        ]
    )

    payload = report.to_dict()

    assert payload["focused_subsegment_gap_version"] == 1
    assert payload["focused_subsegment_gap_advisory_only"] is True
    assert payload["focused_subsegment_gap_not_for_runtime_policy"] is True
    assert payload["focused_subsegment_gaps"] == [
        {
            "segment_id": "family:momentum_exhaustion_reversal",
            "priority_tier": "P1",
            "priority_label": "primary_monetization_focus",
            "gap_label": "missing_candidate_distribution_for_priority_segment",
            "operator_next_step": "collect_or_persist_candidate_distribution_for_priority_segment",
            "ranking_basis": "priority_segment_without_candidate_distribution_rows",
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    ]



def test_monetization_report_uses_persisted_shadow_distribution_for_primary_focus() -> None:
    artifact = _artifact(
        43,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            ),
            _segment(
                "family:spread_dislocation_mean_reversion",
                "noisy_monitor",
                sample_count=3000,
                evidence_count=86,
                markout_mean_by_horizon={"30m": 75.0, "2h": -737.0},
                markout_count_by_horizon={"30m": 86, "2h": 86},
            ),
        ],
        candidate_evidence=[
            {
                "family": "spread_dislocation_mean_reversion",
                "trade_side": "buy",
                "source_type": "official",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": True},
                "expected_value_diagnostics": {
                    "price": 0.51,
                    "spread_cost_probability_bps": 18.0,
                    "economics_evidence_complete": True,
                    "positive_after_cost": True,
                },
            }
        ],
    )
    artifact["monetization_candidate_distribution_version"] = 1
    artifact["monetization_candidate_distribution_advisory_only"] = True
    artifact["monetization_candidate_distribution_not_for_runtime_policy"] = True
    artifact["monetization_candidate_distribution_granularity"] = "shadow_observation_distribution_only"
    artifact["monetization_candidate_distribution_rows"] = [
        {
            "candidate_key": "mom-buy",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.43,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": True},
            "expected_value_diagnostics": {
                "price": 0.43,
                "spread_cost_probability_bps": 12.0,
                "total_probability_cost_bps": 18.0,
                "break_even_probability": 0.4318,
                "probability_margin_bps": 1882.0,
                "economics_evidence_complete": True,
                "positive_after_cost": True,
                "status": "shadow_observation_distribution",
            },
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    ]

    payload = build_monetization_operator_report([artifact]).to_dict()

    assert payload["focused_subsegment_gaps"] == []
    assert payload["focused_subsegment_rankings"][0]["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:shadow_trade_observation|"
        "price:mid_30_70|spread:0_25bps"
    )
    assert payload["focused_subsegment_rankings"][0]["parent_priority_tier"] == "P1"
    assert payload["focused_subsegment_rankings"][0]["candidate_count"] == 1
    assert payload["focused_subsegment_rankings"][0]["probability_available_count"] == 1
    assert payload["focused_subsegment_rankings"][0]["positive_ev_count"] == 1
    assert payload["focused_subsegment_rankings"][0]["after_cost_ev_available_count"] == 1
    assert payload["focused_subsegment_rankings"][0]["after_cost_ev_mean_total_probability_cost_bps"] == 18.0
    assert payload["focused_subsegment_rankings"][0]["after_cost_ev_mean_probability_margin_bps"] == 1882.0
    assert payload["focused_subsegment_rankings"][0]["after_cost_ev_mean_break_even_probability"] == 0.4318
    assert payload["focused_subsegment_rankings"][0]["after_cost_ev_not_for_runtime_policy"] is True
    assert payload["focused_subsegment_rankings"][0]["advisory_only"] is True
    assert payload["focused_subsegment_rankings"][0]["not_for_runtime_policy"] is True


def test_monetization_report_focused_positive_ev_requires_complete_economics_evidence() -> None:
    artifact = _artifact(
        43,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            )
        ],
    )
    artifact["monetization_candidate_distribution_version"] = 1
    artifact["monetization_candidate_distribution_advisory_only"] = True
    artifact["monetization_candidate_distribution_not_for_runtime_policy"] = True
    artifact["monetization_candidate_distribution_granularity"] = "shadow_observation_distribution_only"
    artifact["monetization_candidate_distribution_rows"] = [
        {
            "candidate_key": "mom-buy",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.43,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": True},
            "expected_value_diagnostics": {
                "price": 0.43,
                "spread_cost_probability_bps": 12.0,
                "total_probability_cost_bps": 18.0,
                "break_even_probability": 0.4318,
                "probability_margin_bps": 1882.0,
                "positive_after_cost": True,
                "status": "shadow_observation_distribution",
            },
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    ]

    payload = build_monetization_operator_report([artifact]).to_dict()
    focused = payload["focused_subsegment_rankings"][0]

    assert focused["candidate_count"] == 1
    assert focused["probability_available_count"] == 1
    assert focused["economics_evidence_complete_count"] == 0
    assert focused["missing_economics_evidence_count"] == 1
    assert focused["positive_ev_count"] == 0
    assert focused["after_cost_ev_available_count"] == 0
    assert focused["after_cost_ev_mean_total_probability_cost_bps"] is None



def test_monetization_report_enriches_focused_momentum_pockets_with_shadow_outcome_proxy() -> None:
    artifact = _artifact(
        44,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            )
        ],
    )
    artifact["monetization_candidate_distribution_version"] = 1
    artifact["monetization_candidate_distribution_advisory_only"] = True
    artifact["monetization_candidate_distribution_not_for_runtime_policy"] = True
    artifact["monetization_candidate_distribution_granularity"] = "shadow_observation_distribution_only"
    artifact["monetization_candidate_distribution_rows"] = [
        {
            "cycle_id": 44,
            "candidate_key": "mom-buy-a",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.43,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": False},
            "expected_value_diagnostics": {
                "price": 0.43,
                "spread_cost_probability_bps": 10.0,
                "positive_after_cost": None,
                "status": "missing_probability",
            },
            "markout_mean_bps_by_horizon": {"30m": 80.0, "2h": -20.0},
            "markout_status_by_horizon": {"30m": "observed", "2h": "observed"},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
        {
            "cycle_id": 44,
            "candidate_key": "mom-buy-b",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.44,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": False},
            "expected_value_diagnostics": {
                "price": 0.44,
                "spread_cost_probability_bps": 10.0,
                "positive_after_cost": None,
                "status": "missing_probability",
            },
            "markout_mean_bps_by_horizon": {"30m": 60.0, "2h": 10.0},
            "markout_status_by_horizon": {"30m": "observed", "2h": "observed"},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
    ]

    report = build_monetization_operator_report([artifact])
    payload = report.to_dict()
    focused = payload["focused_subsegment_rankings"][0]

    assert focused["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:shadow_trade_observation|"
        "price:mid_30_70|spread:0_25bps"
    )
    assert focused["probability_available_count"] == 0
    assert focused["positive_ev_count"] == 0
    assert focused["shadow_outcome_ev_proxy_available"] is True
    assert focused["shadow_outcome_ev_proxy_label"] == "positive_shadow_markout_proxy"
    assert focused["shadow_outcome_observed_count_by_horizon"] == {"2h": 2, "30m": 2}
    assert focused["shadow_outcome_mean_markout_bps_by_horizon"] == {"2h": -5.0, "30m": 70.0}
    assert focused["shadow_outcome_mean_net_markout_bps_by_horizon"] == {"2h": -15.0, "30m": 60.0}
    assert focused["shadow_outcome_positive_count_by_horizon"] == {"30m": 2}
    assert focused["shadow_outcome_positive_rate_by_horizon"] == {"2h": 0.0, "30m": 1.0}
    assert focused["best_shadow_outcome_horizon"] == "30m"
    assert focused["best_shadow_outcome_net_markout_bps"] == 60.0
    assert focused["best_shadow_outcome_positive_rate"] == 1.0
    assert focused["shadow_outcome_ev_proxy_basis"] == "observed_shadow_markout_minus_entry_cost"
    assert focused["shadow_outcome_ev_proxy_not_for_runtime_policy"] is True

    markdown = render_monetization_operator_report_markdown(report)
    assert "shadow_best=30m" in markdown
    assert "shadow_net=60.00bps" in markdown


def test_monetization_report_focus_plan_requests_explicit_probability_after_markout() -> None:
    artifact = _artifact(
        45,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            )
        ],
    )
    artifact["monetization_candidate_distribution_version"] = 1
    artifact["monetization_candidate_distribution_advisory_only"] = True
    artifact["monetization_candidate_distribution_not_for_runtime_policy"] = True
    artifact["monetization_candidate_distribution_granularity"] = "shadow_observation_distribution_only"
    artifact["monetization_candidate_distribution_rows"] = [
        {
            "cycle_id": 45,
            "candidate_key": "mom-buy-a",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "market_id": "market-a",
            "condition_id": "cond-a",
            "token_id": "tok-a",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.43,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": False},
            "expected_value_diagnostics": {
                "price": 0.43,
                "spread_cost_probability_bps": 10.0,
                "positive_after_cost": None,
                "status": "missing_probability",
            },
            "markout_mean_bps_by_horizon": {"30m": 80.0, "2h": -20.0},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
        {
            "cycle_id": 45,
            "candidate_key": "mom-buy-b",
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "market_id": "market-b",
            "condition_id": "cond-b",
            "token_id": "tok-b",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "shadow_observation",
            "reference_price": 0.44,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": False},
            "expected_value_diagnostics": {
                "price": 0.44,
                "spread_cost_probability_bps": 10.0,
                "positive_after_cost": None,
                "status": "missing_probability",
            },
            "markout_mean_bps_by_horizon": {"30m": 60.0, "2h": 10.0},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
    ]

    payload = build_monetization_operator_report([artifact]).to_dict()

    assert payload["focused_subsegment_evidence_plan_version"] == 1
    assert payload["focused_subsegment_evidence_plan_advisory_only"] is True
    assert payload["focused_subsegment_evidence_plan_not_for_runtime_policy"] is True

    plan = payload["focused_subsegment_evidence_plan"]
    assert plan
    row = plan[0]
    assert row["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:shadow_trade_observation|"
        "price:mid_30_70|spread:0_25bps"
    )
    assert row["parent_priority_tier"] == "P1"
    assert row["segment_id"] == "family:momentum_exhaustion_reversal"
    assert row["evidence_action"] == "derive_or_attach_explicit_forecast_probability"
    assert row["probability_gap_count"] == 2
    assert row["positive_ev_count"] == 0
    assert row["best_shadow_outcome_horizon"] == "30m"
    assert row["best_shadow_outcome_net_markout_bps"] == 60.0
    assert row["best_shadow_outcome_observed_count"] == 2
    assert row["required_probability_sources"] == [
        "model_probability",
        "predicted_probability",
        "forecast_probability",
        "hybrid_probability",
    ]
    assert "confidence" not in row["required_probability_sources"]
    assert "probability" not in row["required_probability_sources"]
    assert row["polymarket_docs_basis"] == "polymarket_docs_llms_clob_openapi_data_api_2026_05"
    assert row["polymarket_identifier_requirements"] == ["token_id_asset_id", "condition_id"]
    assert row["probability_feature_next_step"] == (
        "build_doc_aligned_momentum_probability_features_from_token_history_book_and_trade_flow"
    )
    assert row["probability_feature_layer_version"] == 1
    assert row["probability_feature_layer_advisory_only"] is True
    assert row["probability_feature_layer_not_for_runtime_policy"] is True
    assert row["probability_feature_source"] == "doc_aligned_polymarket_market_microstructure_v1"
    assert row["probability_feature_input_coverage"] == {
        "token_id_available_count": 2,
        "token_id_missing_count": 0,
        "condition_id_available_count": 2,
        "condition_id_missing_count": 0,
        "condition_id_inferred_from_token_count": 0,
        "candidate_count": 2,
        "price_history_batch_request_count": 1,
        "max_price_history_batch_size": 20,
        "readiness_label": "token_and_condition_ready",
    }
    assert row["price_history_token_ids"] == ["tok-a", "tok-b"]
    assert row["book_token_ids"] == ["tok-a", "tok-b"]
    assert row["trade_condition_ids"] == ["cond-a", "cond-b"]
    assert row["clob_market_condition_ids"] == ["cond-a", "cond-b"]
    assert row["probability_feature_missing_requirements"] == []
    assert row["probability_feature_endpoint_sequence"] == [
        "GET /prices-history?market=<token_id_asset_id>",
        "GET /book?token_id=<token_id_asset_id>",
        "GET /clob-markets/{condition_id}",
        "GET data-api /trades?market=<condition_id>",
    ]
    requirements = row["polymarket_market_data_requirements"]
    assert requirements[0] == {
        "endpoint": "GET /prices-history",
        "identifier": "token_id_asset_id",
        "purpose": "momentum_price_path_and_30m_markout_cross_check",
        "doc_note": "market_query_parameter_is_asset_id_token_id_not_condition_id",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }
    assert {
        "endpoint": "POST /batch-prices-history",
        "identifier": "token_id_asset_id",
        "purpose": "bulk_price_path_for_top_focused_tokens",
        "doc_note": "maximum_20_asset_ids_per_request",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    } in requirements
    assert {
        "endpoint": "GET data-api /trades",
        "identifier": "condition_id",
        "purpose": "trade_flow_side_timestamp_sanity_check",
        "doc_note": "market_filter_uses_condition_ids",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    } in requirements
    assert row["advisory_only"] is True
    assert row["not_for_runtime_policy"] is True


def test_monetization_report_infers_focused_condition_ids_from_same_token_distribution_rows() -> None:
    artifact = _artifact(
        461,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            )
        ],
        candidate_evidence=[
            {
                "family": "momentum_exhaustion_reversal",
                "trade_side": "buy",
                "source_type": "shadow_trade_observation",
                "reference_price": 0.22,
                "token_id": "tok-shared-a",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": False},
                "expected_value_diagnostics": {
                    "positive_after_cost": False,
                    "spread_cost_probability_bps": 12.0,
                    "shadow_outcome_markout_bps_by_horizon": {"30m": 70.0},
                    "shadow_outcome_net_markout_bps_by_horizon": {"30m": 58.0},
                },
            },
            {
                "family": "momentum_exhaustion_reversal",
                "trade_side": "buy",
                "source_type": "relaxed_paper_shadow_observation",
                "reference_price": 0.22,
                "token_id": "tok-shared-a",
                "condition_id": "cond-shared-a",
                "decision": "relaxed_paper_discovery",
                "expected_value_input_diagnostics": {"probability_available": False},
                "expected_value_diagnostics": {"positive_after_cost": False, "spread_cost_probability_bps": 12.0},
            },
        ],
    )

    payload = build_monetization_operator_report([artifact]).to_dict()
    strict_row = next(
        row
        for row in payload["focused_subsegment_evidence_plan"]
        if row["subsegment_id"]
        == "family:momentum_exhaustion_reversal|side:buy|source:shadow_trade_observation|price:low_0_30|spread:0_25bps"
    )

    assert strict_row["trade_condition_ids"] == ["cond-shared-a"]
    assert strict_row["clob_market_condition_ids"] == ["cond-shared-a"]
    assert strict_row["probability_feature_input_coverage"]["condition_id_available_count"] == 1
    assert strict_row["probability_feature_input_coverage"]["condition_id_missing_count"] == 0
    assert strict_row["probability_feature_input_coverage"]["condition_id_inferred_from_token_count"] == 1
    assert strict_row["probability_feature_input_coverage"]["readiness_label"] == "token_and_condition_ready"
    assert strict_row["probability_feature_missing_requirements"] == []
    assert strict_row["advisory_only"] is True
    assert strict_row["not_for_runtime_policy"] is True


def test_monetization_report_builds_probability_feature_collection_queue_for_ready_focused_candidates() -> None:
    artifact = _artifact(
        462,
        [
            _segment(
                "family:momentum_exhaustion_reversal",
                "noisy_monitor",
                sample_count=220,
                evidence_count=107,
                markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                markout_count_by_horizon={"30m": 107, "2h": 107},
            ),
            _segment(
                "family:orderbook_imbalance_reversion",
                "negative_edge_kill",
                sample_count=250,
                evidence_count=140,
                markout_mean_by_horizon={"30m": -40.0, "2h": -60.0},
                markout_count_by_horizon={"30m": 140, "2h": 140},
            ),
        ],
        candidate_evidence=[
            {
                "family": "momentum_exhaustion_reversal",
                "trade_side": "buy",
                "source_type": "shadow_trade_observation",
                "reference_price": 0.22,
                "token_id": "tok-ready-a",
                "condition_id": "cond-ready-a",
                "market_id": "market-ready-a",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": False},
                "expected_value_diagnostics": {
                    "positive_after_cost": False,
                    "spread_cost_probability_bps": 12.0,
                },
                "shadow_outcome_ev_diagnostics": {
                    "entry_cost_bps": 12.0,
                    "markout_bps_by_horizon": {"30m": 70.0},
                    "net_markout_after_entry_cost_bps_by_horizon": {"30m": 58.0},
                },
            },
            {
                "family": "momentum_exhaustion_reversal",
                "trade_side": "buy",
                "source_type": "shadow_trade_observation",
                "reference_price": 0.23,
                "token_id": "tok-missing-condition",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": False},
                "expected_value_diagnostics": {
                    "positive_after_cost": False,
                    "spread_cost_probability_bps": 9.0,
                    "shadow_outcome_markout_bps_by_horizon": {"30m": 65.0},
                    "shadow_outcome_net_markout_bps_by_horizon": {"30m": 56.0},
                },
            },
            {
                "family": "orderbook_imbalance_reversion",
                "trade_side": "buy",
                "source_type": "shadow_trade_observation",
                "reference_price": 0.40,
                "token_id": "tok-p3",
                "condition_id": "cond-p3",
                "decision": "monitor",
                "expected_value_input_diagnostics": {"probability_available": False},
                "expected_value_diagnostics": {
                    "positive_after_cost": False,
                    "spread_cost_probability_bps": 7.0,
                    "shadow_outcome_markout_bps_by_horizon": {"30m": -30.0},
                    "shadow_outcome_net_markout_bps_by_horizon": {"30m": -37.0},
                },
            },
        ],
    )

    report = build_monetization_operator_report([artifact])
    payload = report.to_dict()

    assert payload["probability_feature_collection_queue_version"] == 1
    assert payload["probability_feature_collection_queue_advisory_only"] is True
    assert payload["probability_feature_collection_queue_not_for_runtime_policy"] is True
    queue = payload["probability_feature_collection_queue"]
    assert len(queue) == 1
    row = queue[0]
    assert row["segment_id"] == "family:momentum_exhaustion_reversal"
    assert row["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:shadow_trade_observation|price:low_0_30|spread:0_25bps"
    )
    assert row["token_id_asset_id"] == "tok-ready-a"
    assert row["condition_id"] == "cond-ready-a"
    assert row["market_id"] == "market-ready-a"
    assert row["collection_action"] == "collect_doc_aligned_probability_features"
    assert row["probability_gap_count"] == 1
    assert row["best_shadow_outcome_horizon"] == "30m"
    assert row["best_shadow_outcome_net_markout_bps"] == 58.0
    assert row["endpoint_sequence"] == [
        "GET /prices-history?market=<token_id_asset_id>",
        "GET /book?token_id=<token_id_asset_id>",
        "GET /clob-markets/{condition_id}",
        "GET data-api /trades?market=<condition_id>",
    ]
    assert row["advisory_only"] is True
    assert row["not_for_runtime_policy"] is True

    markdown = render_monetization_operator_report_markdown(report)
    assert "Probability feature collection queue:" in markdown
    assert "collect_doc_aligned_probability_features" in markdown
    assert "token=tok-ready-a" in markdown
    assert "condition=cond-ready-a" in markdown


def test_monetization_report_focus_plan_collects_markout_before_probability_ev() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                46,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    )
                ],
                candidate_evidence=[
                    {
                        "family": "momentum_exhaustion_reversal",
                        "trade_side": "buy",
                        "source_type": "shadow_trade_observation",
                        "reference_price": 0.22,
                        "decision": "monitor",
                        "expected_value_input_diagnostics": {"probability_available": False},
                        "expected_value_diagnostics": {"positive_after_cost": False},
                    }
                ],
            )
        ]
    )

    row = report.to_dict()["focused_subsegment_evidence_plan"][0]

    assert row["evidence_action"] == "collect_markout_first"
    assert row["probability_gap_count"] == 1
    assert row["best_shadow_outcome_horizon"] is None
    assert row["best_shadow_outcome_observed_count"] == 0
    assert row["advisory_only"] is True
    assert row["not_for_runtime_policy"] is True


def test_monetization_report_markdown_includes_focused_evidence_plan() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                47,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    )
                ],
                candidate_evidence=[
                    {
                        "family": "momentum_exhaustion_reversal",
                        "trade_side": "buy",
                        "source_type": "shadow_trade_observation",
                        "reference_price": 0.22,
                        "decision": "monitor",
                        "expected_value_input_diagnostics": {"probability_available": False},
                        "expected_value_diagnostics": {"positive_after_cost": False},
                    }
                ],
            )
        ]
    )

    markdown = render_monetization_operator_report_markdown(report)

    assert "Focused evidence plan:" in markdown
    assert "collect_markout_first" in markdown
    assert "poly_data=prices_history_token,book_token,clob_market_info,trades_condition" in markdown
    assert "feature_ready=missing_token_and_condition" in markdown
    assert "feature_missing=condition_id,token_id_asset_id" in markdown



def test_monetization_report_dedupes_cumulative_shadow_distribution_by_cycle_and_key() -> None:
    def distribution_row(cycle_id: int, candidate_key: str, *, advisory_only: bool = True) -> dict[str, object]:
        return {
            "cycle_id": cycle_id,
            "candidate_key": candidate_key,
            "family": "momentum_exhaustion_reversal",
            "segment_id": "family:momentum_exhaustion_reversal",
            "trade_side": "buy",
            "source_type": "shadow_trade_observation",
            "decision": "relaxed_paper_discovery",
            "reference_price": 0.43,
            "expected_value_input_diagnostics": {"price_available": True, "probability_available": True},
            "expected_value_diagnostics": {
                "price": 0.43,
                "spread_cost_probability_bps": 12.0,
                "economics_evidence_complete": True,
                "positive_after_cost": True,
                "status": "shadow_observation_distribution",
            },
            "monetization_granularity": "shadow_observation_distribution_only",
            "advisory_only": advisory_only,
            "not_for_runtime_policy": advisory_only,
        }

    def artifact(cycle_id: int, rows: list[dict[str, object]]) -> dict[str, object]:
        payload = _artifact(
            cycle_id,
            [
                _segment(
                    "family:momentum_exhaustion_reversal",
                    "noisy_monitor",
                    sample_count=220,
                    evidence_count=107,
                    markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                    markout_count_by_horizon={"30m": 107, "2h": 107},
                )
            ],
        )
        payload["monetization_candidate_distribution_version"] = 1
        payload["monetization_candidate_distribution_advisory_only"] = True
        payload["monetization_candidate_distribution_not_for_runtime_policy"] = True
        payload["monetization_candidate_distribution_granularity"] = "shadow_observation_distribution_only"
        payload["monetization_candidate_distribution_rows"] = rows
        return payload

    payload = build_monetization_operator_report(
        [
            artifact(44, [distribution_row(44, "mom-repeat")]),
            artifact(
                45,
                [
                    distribution_row(44, "mom-repeat"),
                    distribution_row(45, "mom-repeat"),
                    distribution_row(46, "mom-untrusted", advisory_only=False),
                ],
            ),
        ]
    ).to_dict()

    focused = payload["focused_subsegment_rankings"][0]
    assert focused["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:shadow_trade_observation|"
        "price:mid_30_70|spread:0_25bps"
    )
    assert focused["candidate_count"] == 2
    assert focused["probability_available_count"] == 2
    assert focused["positive_ev_count"] == 2
    assert focused["decision_counts"] == {"relaxed_paper_discovery": 2}
    assert payload["focused_subsegment_gaps"] == []



def test_monetization_report_focused_subsegment_ranking_uses_focus_segments_before_global_top_limit() -> None:
    crowded_spread_rows = [
        {
            "family": "spread_dislocation_mean_reversion",
            "trade_side": "buy",
            "source_type": f"source_{index}",
            "decision": "reject",
            "expected_value_input_diagnostics": {"probability_available": False},
            "expected_value_diagnostics": {
                "price": 0.24,
                "spread_cost_probability_bps": 12.0,
                "positive_after_cost": False,
            },
        }
        for index in range(25)
        for _ in range(2)
    ]
    report = build_monetization_operator_report(
        [
            _artifact(
                42,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    ),
                    _segment(
                        "family:spread_dislocation_mean_reversion",
                        "noisy_monitor",
                        sample_count=3000,
                        evidence_count=86,
                        markout_mean_by_horizon={"30m": 75.0, "2h": -737.0},
                        markout_count_by_horizon={"30m": 86, "2h": 86},
                    ),
                ],
                candidate_evidence=[
                    *crowded_spread_rows,
                    {
                        "family": "momentum_exhaustion_reversal",
                        "trade_side": "buy",
                        "source_type": "official",
                        "decision": "monitor",
                        "expected_value_input_diagnostics": {"probability_available": True},
                        "expected_value_diagnostics": {
                            "price": 0.43,
                            "spread_cost_probability_bps": 12.0,
                            "economics_evidence_complete": True,
                            "positive_after_cost": True,
                        },
                    },
                ],
            )
        ]
    )

    payload = report.to_dict()

    assert all(
        not row["subsegment_id"].startswith("family:momentum_exhaustion_reversal")
        for row in payload["subsegment_drilldowns"]
    )
    assert payload["focused_subsegment_rankings"][0]["subsegment_id"] == (
        "family:momentum_exhaustion_reversal|side:buy|source:official|price:mid_30_70|spread:0_25bps"
    )
    assert payload["focused_subsegment_rankings"][0]["parent_priority_tier"] == "P1"


def test_monetization_report_development_status_points_to_focused_paper_canary_slice() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                31,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    ),
                    _segment(
                        "family:orderbook_imbalance_reversion",
                        "noisy_monitor",
                        sample_count=260,
                        evidence_count=130,
                        markout_mean_by_horizon={"30m": -40.0, "2h": -80.0},
                        markout_count_by_horizon={"30m": 130, "2h": 130},
                    ),
                ],
                candidate_evidence=[
                    {
                        "family": "momentum_exhaustion_reversal",
                        "trade_side": "buy",
                        "source_type": "shadow_trade_observation",
                        "reference_price": 0.22,
                        "decision": "monitor",
                        "expected_value_input_diagnostics": {"probability_available": False},
                        "expected_value_diagnostics": {"positive_after_cost": False},
                    }
                ],
            )
        ]
    )

    payload = report.to_dict()

    assert payload["development_status"]["stage"] == "focused_paper_canary_design"
    assert payload["development_status"]["primary_focus_segments"] == [
        "family:momentum_exhaustion_reversal"
    ]
    assert payload["development_status"]["deprioritize_or_kill_segments"] == [
        "family:orderbook_imbalance_reversion"
    ]
    assert payload["development_status"]["low_priority_sink_segments"] == [
        "family:orderbook_imbalance_reversion"
    ]
    assert "deprioritized_segments_suppressed_from_focus_collection" in payload["development_status"]["operator_todos"]
    assert payload["development_status"]["next_engineering_slice"] == (
        "collect_markout_and_probability_evidence_for_top_focused_subsegments"
    )
    assert "focused_subsegments_missing_probability_ev" in payload["development_status"]["primary_bottlenecks"]
    assert "focused_subsegments_no_positive_ev" in payload["development_status"]["primary_bottlenecks"]
    assert payload["development_status_advisory_only"] is True
    assert payload["development_status_not_for_runtime_policy"] is True



def test_monetization_report_markdown_includes_drilldowns() -> None:
    report = build_monetization_operator_report(
        [
            _artifact(
                32,
                [
                    _segment(
                        "family:momentum_exhaustion_reversal",
                        "noisy_monitor",
                        sample_count=220,
                        evidence_count=107,
                        markout_mean_by_horizon={"30m": 73.0, "2h": 44.0},
                        markout_count_by_horizon={"30m": 107, "2h": 107},
                    )
                ],
                candidate_evidence=[
                    {
                        "family": "momentum_exhaustion_reversal",
                        "trade_side": "buy",
                        "source_type": "official",
                        "reference_price": 0.42,
                        "decision": "monitor",
                        "expected_value_input_diagnostics": {"probability_available": True},
                        "expected_value_diagnostics": {"spread_cost_probability_bps": 12.0},
                    }
                ],
            )
        ]
    )

    markdown = render_monetization_operator_report_markdown(report)

    assert "Horizon drilldown:" in markdown
    assert "best=30m" in markdown
    assert "net=68.00bps" in markdown
    assert "Monetization priority matrix:" in markdown
    assert "P1 family:momentum_exhaustion_reversal" in markdown
    assert "Development status:" in markdown
    assert "stage: focused_paper_canary_design" in markdown
    assert "next_engineering_slice: collect_markout_and_probability_evidence_for_top_focused_subsegments" in markdown
    assert "Focused subsegment ranking:" in markdown
    assert "investigate_first_not_runtime_policy" in markdown
    assert "Subsegment drilldown:" in markdown
    assert "price:mid_30_70" in markdown
    assert "candidate_distribution_only" in markdown


def test_phase5_blocks_no_coverage_before_no_edge_claim() -> None:
    cycle = _artifact(90, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_trusted_ev_row_count": 0,
            "phase4_ev_untrusted_or_missing_row_count": 3,
            "phase4_ev_positive_candidates": 0,
            "phase4_ev_blocker_counts": {"fee_missing_or_fallback": 2, "stale_quote_freshness": 1},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )

    payload = build_monetization_operator_report([cycle]).to_dict()
    phase5 = payload["phase5_paper_monetization_summary"]

    assert phase5["phase5_status"] == "blocked_no_coverage"
    assert "fee_provenance_ready_count" in phase5["phase5_zero_coverage_gates"]
    assert "fresh_quote_count" in phase5["phase5_zero_coverage_gates"]
    assert phase5["phase5_live_canary_allowed"] is False
    assert phase5["phase5_paper_only"] is True
    assert phase5["phase5_not_for_runtime_policy"] is True
    assert any(row["status"] == "blocked_no_coverage" for row in phase5["phase5_blocker_ladder"])


def test_phase5_requires_observe_window_then_closeout_or_resolution_pnl() -> None:
    cycle = _artifact(91, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_trusted_ev_row_count": 4,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_positive_candidates": 2,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            "phase5_exact_equivalence_count": 4,
            "phase5_probability_provenance_ready_count": 4,
            "phase5_fee_provenance_ready_count": 4,
            "phase5_fresh_quote_count": 4,
            "phase5_capacity_ready_count": 4,
            "phase5_fill_qualified_replay_count": 2,
            "phase5_after_cost_ev_ready_count": 2,
            "phase5_distinct_market_session_or_event_cycle_count": 2,
            "phase5_market_regime_segments": [_phase5_complete_regime_row()],
            "phase5_alpha_leaderboard_controls": _phase5_complete_leaderboard_controls(),
        }
    )
    replay_summary = {
        "execution_replay_oos_cycle_count": 2,
        "execution_replay_oos_survival_funnel_counts": {
            "book_walk_fill_qualified": 2,
            "positive_closeout_after_markout": 0,
        },
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 0,
        "execution_replay_oos_artifact_skipped_row_count": 0,
        "execution_replay_oos_artifact_row_counter_mismatch": False,
    }

    insufficient = build_monetization_operator_report([cycle], execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]
    assert insufficient["phase5_status"] == "insufficient_observe_window"
    assert "min_observe_cycle_count" in insufficient["phase5_observe_window_blockers"]

    replay_summary["execution_replay_oos_cycle_count"] = 7
    cycle["phase5_distinct_market_session_or_event_cycle_count"] = 3
    ready_cycles = [cycle]
    for cycle_id in range(92, 98):
        extra_cycle = _artifact(cycle_id, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
        extra_cycle.update(
            {
                "phase4_ev_trusted_ev_row_count": 0,
                "phase4_ev_untrusted_or_missing_row_count": 0,
                "phase4_ev_positive_candidates": 0,
                "phase4_ev_blocker_counts": {},
                "phase4_ev_compare_only_advisory_only": True,
                "phase4_ev_not_for_runtime_policy": True,
                "phase4_ev_promotion_policy_changed": False,
                "phase4_ev_live_execution_authorized": False,
                "phase4_ev_clob_submission_authorized": False,
                "phase4_ev_clob_cancellation_authorized": False,
            }
        )
        ready_cycles.append(extra_cycle)

    blocked = build_monetization_operator_report(
        ready_cycles,
        execution_replay_oos_summary=replay_summary,
    ).to_dict()["phase5_paper_monetization_summary"]

    assert blocked["phase5_status"] == "blocked_no_positive_closeout_or_resolution_pnl"
    assert blocked["phase5_live_execution_authorized"] is False

    replay_summary["execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count"] = 1
    ready = build_monetization_operator_report(
        ready_cycles,
        execution_replay_oos_summary=replay_summary,
    ).to_dict()["phase5_paper_monetization_summary"]

    assert ready["phase5_status"] == "focused_paper_monetization_review_only"
    assert ready["phase5_max_focused_segments"] == 2
    assert ready["phase5_promotion_authorized"] is False


def test_phase5_fails_closed_when_explicit_evidence_counts_absent() -> None:
    cycle = _artifact(120, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_trusted_ev_row_count": 3,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_positive_candidates": 2,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
        }
    )
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_distinct_market_session_or_event_cycle_count": 3,
        "execution_replay_oos_survival_funnel_counts": {
            "book_walk_fill_qualified": 2,
            "positive_closeout_after_markout": 1,
        },
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 1,
    }

    phase5 = build_monetization_operator_report([cycle], execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "blocked_no_coverage"
    assert "exact_equivalence_count" in phase5["phase5_zero_coverage_gates"]
    assert "probability_provenance_ready_count" in phase5["phase5_zero_coverage_gates"]
    assert "fee_provenance_ready_count" in phase5["phase5_zero_coverage_gates"]
    assert "fresh_quote_count" in phase5["phase5_zero_coverage_gates"]
    assert "capacity_ready_count" in phase5["phase5_zero_coverage_gates"]


def test_phase5_distinct_session_requirement_does_not_alias_cycle_count() -> None:
    cycles = []
    for cycle_id in range(130, 137):
        cycle = _artifact(cycle_id, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
        cycle.update(
            {
                "phase4_ev_trusted_ev_row_count": 1 if cycle_id == 130 else 0,
                "phase4_ev_untrusted_or_missing_row_count": 0,
                "phase4_ev_positive_candidates": 1 if cycle_id == 130 else 0,
                "phase4_ev_blocker_counts": {},
                "phase4_ev_compare_only_advisory_only": True,
                "phase4_ev_not_for_runtime_policy": True,
                "phase4_ev_promotion_policy_changed": False,
                "phase4_ev_live_execution_authorized": False,
                "phase4_ev_clob_submission_authorized": False,
                "phase4_ev_clob_cancellation_authorized": False,
                "phase5_exact_equivalence_count": 1 if cycle_id == 130 else 0,
                "phase5_probability_provenance_ready_count": 1 if cycle_id == 130 else 0,
                "phase5_fee_provenance_ready_count": 1 if cycle_id == 130 else 0,
                "phase5_fresh_quote_count": 1 if cycle_id == 130 else 0,
                "phase5_capacity_ready_count": 1 if cycle_id == 130 else 0,
                "phase5_fill_qualified_replay_count": 1 if cycle_id == 130 else 0,
                "phase5_after_cost_ev_ready_count": 1 if cycle_id == 130 else 0,
            }
        )
        cycles.append(cycle)
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_survival_funnel_counts": {
            "book_walk_fill_qualified": 1,
            "positive_closeout_after_markout": 1,
        },
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 1,
    }

    phase5 = build_monetization_operator_report(cycles, execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "insufficient_observe_window"
    assert "min_distinct_market_session_or_event_cycle_count" in phase5["phase5_observe_window_blockers"]


def test_phase5_requires_explicit_fill_and_after_cost_coverage_counts() -> None:
    cycles = []
    for cycle_id in range(140, 147):
        cycle = _artifact(cycle_id, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
        cycle.update(
            {
                "phase4_ev_trusted_ev_row_count": 1 if cycle_id == 140 else 0,
                "phase4_ev_untrusted_or_missing_row_count": 0,
                "phase4_ev_positive_candidates": 1 if cycle_id == 140 else 0,
                "phase4_ev_blocker_counts": {},
                "phase4_ev_compare_only_advisory_only": True,
                "phase4_ev_not_for_runtime_policy": True,
                "phase4_ev_promotion_policy_changed": False,
                "phase4_ev_live_execution_authorized": False,
                "phase4_ev_clob_submission_authorized": False,
                "phase4_ev_clob_cancellation_authorized": False,
                "phase5_exact_equivalence_count": 1 if cycle_id == 140 else 0,
                "phase5_probability_provenance_ready_count": 1 if cycle_id == 140 else 0,
                "phase5_fee_provenance_ready_count": 1 if cycle_id == 140 else 0,
                "phase5_fresh_quote_count": 1 if cycle_id == 140 else 0,
                "phase5_capacity_ready_count": 1 if cycle_id == 140 else 0,
                "phase5_distinct_market_session_or_event_cycle_count": 3 if cycle_id == 140 else 0,
            }
        )
        cycles.append(cycle)
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_distinct_market_session_or_event_cycle_count": 3,
        "execution_replay_oos_survival_funnel_counts": {
            "book_walk_fill_qualified": 3,
            "positive_closeout_after_markout": 1,
        },
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 1,
    }

    phase5 = build_monetization_operator_report(cycles, execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "blocked_no_coverage"
    assert "fill_qualified_replay_count" in phase5["phase5_zero_coverage_gates"]
    assert "after_cost_ev_ready_count" in phase5["phase5_zero_coverage_gates"]


def test_phase5_ignores_legacy_positive_closeout_without_lifecycle_monetizable_evidence() -> None:
    cycles = []
    for cycle_id in range(150, 157):
        cycle = _artifact(cycle_id, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
        cycle.update(
            {
                "phase4_ev_trusted_ev_row_count": 1 if cycle_id == 150 else 0,
                "phase4_ev_untrusted_or_missing_row_count": 0,
                "phase4_ev_positive_candidates": 1 if cycle_id == 150 else 0,
                "phase4_ev_blocker_counts": {},
                "phase4_ev_compare_only_advisory_only": True,
                "phase4_ev_not_for_runtime_policy": True,
                "phase4_ev_promotion_policy_changed": False,
                "phase4_ev_live_execution_authorized": False,
                "phase4_ev_clob_submission_authorized": False,
                "phase4_ev_clob_cancellation_authorized": False,
                "phase5_exact_equivalence_count": 1 if cycle_id == 150 else 0,
                "phase5_probability_provenance_ready_count": 1 if cycle_id == 150 else 0,
                "phase5_fee_provenance_ready_count": 1 if cycle_id == 150 else 0,
                "phase5_fresh_quote_count": 1 if cycle_id == 150 else 0,
                "phase5_capacity_ready_count": 1 if cycle_id == 150 else 0,
                "phase5_fill_qualified_replay_count": 1 if cycle_id == 150 else 0,
                "phase5_after_cost_ev_ready_count": 1 if cycle_id == 150 else 0,
                "phase5_distinct_market_session_or_event_cycle_count": 3 if cycle_id == 150 else 0,
            }
        )
        cycles.append(cycle)
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_distinct_market_session_or_event_cycle_count": 3,
        "execution_replay_oos_survival_funnel_counts": {
            "book_walk_fill_qualified": 1,
            "positive_closeout_after_markout": 1,
        },
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 0,
    }

    phase5 = build_monetization_operator_report(cycles, execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "blocked_no_positive_closeout_or_resolution_pnl"
    assert phase5["phase5_positive_closeout_after_markout_count"] == 1
    assert phase5["phase5_monetizable_after_closeout_or_resolution_count"] == 0


def test_phase5_blocks_ready_status_without_market_regime_and_leaderboard_governance() -> None:
    cycles = []
    for cycle_id in range(170, 177):
        cycle = _artifact(cycle_id, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
        cycle.update(
            {
                "phase4_ev_trusted_ev_row_count": 1 if cycle_id == 170 else 0,
                "phase4_ev_untrusted_or_missing_row_count": 0,
                "phase4_ev_positive_candidates": 1 if cycle_id == 170 else 0,
                "phase4_ev_blocker_counts": {},
                "phase4_ev_compare_only_advisory_only": True,
                "phase4_ev_not_for_runtime_policy": True,
                "phase4_ev_promotion_policy_changed": False,
                "phase4_ev_live_execution_authorized": False,
                "phase4_ev_clob_submission_authorized": False,
                "phase4_ev_clob_cancellation_authorized": False,
                "phase5_exact_equivalence_count": 1 if cycle_id == 170 else 0,
                "phase5_probability_provenance_ready_count": 1 if cycle_id == 170 else 0,
                "phase5_fee_provenance_ready_count": 1 if cycle_id == 170 else 0,
                "phase5_fresh_quote_count": 1 if cycle_id == 170 else 0,
                "phase5_capacity_ready_count": 1 if cycle_id == 170 else 0,
                "phase5_fill_qualified_replay_count": 1 if cycle_id == 170 else 0,
                "phase5_after_cost_ev_ready_count": 1 if cycle_id == 170 else 0,
                "phase5_distinct_market_session_or_event_cycle_count": 3 if cycle_id == 170 else 0,
            }
        )
        cycles.append(cycle)
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_distinct_market_session_or_event_cycle_count": 3,
        "execution_replay_oos_survival_funnel_counts": {
            "book_walk_fill_qualified": 3,
            "positive_closeout_after_markout": 1,
        },
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 1,
    }

    phase5 = build_monetization_operator_report(cycles, execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "blocked_phase5_segment_governance"
    assert "phase5_market_regime_segments_missing" in phase5["phase5_market_regime_blockers"]
    assert "phase5_alpha_leaderboard_controls_missing" in phase5["phase5_alpha_leaderboard_control_blockers"]
    assert phase5["phase5_promotion_authorized"] is False
    assert phase5["phase5_live_execution_authorized"] is False


def test_phase5_blocks_positive_regime_when_fees_or_freshness_are_incomplete() -> None:
    cycle = _artifact(180, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            "phase5_exact_equivalence_count": 1,
            "phase5_probability_provenance_ready_count": 1,
            "phase5_fee_provenance_ready_count": 1,
            "phase5_fresh_quote_count": 1,
            "phase5_capacity_ready_count": 1,
            "phase5_fill_qualified_replay_count": 1,
            "phase5_after_cost_ev_ready_count": 1,
            "phase5_distinct_market_session_or_event_cycle_count": 3,
            "phase5_market_regime_segments": [
                _phase5_complete_regime_row(fee_provenance_ready=False, quote_freshness_ready=False)
            ],
            "phase5_alpha_leaderboard_controls": _phase5_complete_leaderboard_controls(),
        }
    )
    cycles = [cycle] + [_artifact(cycle_id, []) for cycle_id in range(181, 187)]
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_distinct_market_session_or_event_cycle_count": 3,
        "execution_replay_oos_survival_funnel_counts": {"book_walk_fill_qualified": 3},
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 1,
    }

    phase5 = build_monetization_operator_report(cycles, execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "blocked_phase5_segment_governance"
    assert "positive_regime_fee_provenance_incomplete" in phase5["phase5_market_regime_blockers"]
    assert "positive_regime_quote_freshness_incomplete" in phase5["phase5_market_regime_blockers"]


def test_phase5_requires_holdout_leaderboard_controls_before_review_ready() -> None:
    cycle = _artifact(190, [_segment("family:momentum_exhaustion_reversal", "positive_watch")])
    cycle.update(
        {
            "phase4_ev_trusted_ev_row_count": 1,
            "phase4_ev_untrusted_or_missing_row_count": 0,
            "phase4_ev_positive_candidates": 1,
            "phase4_ev_blocker_counts": {},
            "phase4_ev_compare_only_advisory_only": True,
            "phase4_ev_not_for_runtime_policy": True,
            "phase4_ev_promotion_policy_changed": False,
            "phase4_ev_live_execution_authorized": False,
            "phase4_ev_clob_submission_authorized": False,
            "phase4_ev_clob_cancellation_authorized": False,
            "phase5_exact_equivalence_count": 1,
            "phase5_probability_provenance_ready_count": 1,
            "phase5_fee_provenance_ready_count": 1,
            "phase5_fresh_quote_count": 1,
            "phase5_capacity_ready_count": 1,
            "phase5_fill_qualified_replay_count": 1,
            "phase5_after_cost_ev_ready_count": 1,
            "phase5_distinct_market_session_or_event_cycle_count": 3,
            "phase5_market_regime_segments": [_phase5_complete_regime_row()],
            "phase5_alpha_leaderboard_controls": _phase5_complete_leaderboard_controls(
                holdout_positive_after_cost_complete_evidence=False,
                all_tested_segments_reported=False,
            ),
        }
    )
    cycles = [cycle] + [_artifact(cycle_id, []) for cycle_id in range(191, 197)]
    replay_summary = {
        "execution_replay_oos_cycle_count": 7,
        "execution_replay_oos_distinct_market_session_or_event_cycle_count": 3,
        "execution_replay_oos_survival_funnel_counts": {"book_walk_fill_qualified": 3},
        "execution_replay_oos_opportunity_lifecycle_monetizable_after_closeout_or_resolution_count": 1,
    }

    phase5 = build_monetization_operator_report(cycles, execution_replay_oos_summary=replay_summary).to_dict()[
        "phase5_paper_monetization_summary"
    ]

    assert phase5["phase5_status"] == "blocked_phase5_segment_governance"
    assert "holdout_positive_after_cost_complete_evidence" in phase5["phase5_alpha_leaderboard_control_summary"][
        "missing_or_failed_gates"
    ]
    assert "all_tested_segments_reported" in phase5["phase5_alpha_leaderboard_control_summary"][
        "missing_or_failed_gates"
    ]
