import json
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _write_minimal_observe_storage(storage: Path) -> None:
    artifacts = storage / "artifacts"
    artifacts.mkdir(parents=True)
    _write_jsonl(
        storage / "decision_journal.jsonl",
        [
            {
                "cycle_id": 7,
                "family": "orderbook_imbalance_reversion",
                "decision": "reject",
                "forecast_probability": 0.0,
                "forecast_probability_available": False,
                "forecast_probability_unavailable_reason": "no_forecast_scorecard_segments",
                "spread_bps": 900.0,
                "book_depth_notional": 10.0,
            }
        ],
    )
    _write_jsonl(
        storage / "shadow_trade_observations.jsonl",
        [
            {
                "cycle_id": 7,
                "family": "orderbook_imbalance_reversion",
                "observation_status": "blocked",
                "blocked_reasons": ["monitor_only_family"],
            }
        ],
    )
    (artifacts / "cycle-7.json").write_text(
        json.dumps(
            {
                "cycle_id": 7,
                "execution_mode": "paper",
                "executor_dry_run": True,
                "live_allowed": False,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "monetization_live_readiness_blockers": ["kill_switch_enabled"],
                "advisory_forecast_probability_available_count": 0,
                "forecast_scorecard_accepted_segments": [],
                "forecast_scorecard_rejected_segments": [],
                "forecast_dataset_rows": 0,
                "forecast_coverage_warning_codes": ["dataset_empty"],
            }
        ),
        encoding="utf-8",
    )


def _write_useful_observe_storage(
    storage: Path,
    *,
    include_source_lcb: bool = True,
    include_replay_fill: bool = True,
    include_audit_chain: bool = True,
    include_review_clearance: bool = True,
    source_lcb_key: str = "politics|polymarket_tags",
    include_canary_user_approval: bool = True,
    duplicate_retry_submission_guard: bool = True,
    canary_selected_market_id: str = "m100",
    canary_allowlist_market_id: str = "m100",
    include_separate_canary_pr: bool = True,
    separate_canary_pr_approval_before_merge: bool = True,
    separate_canary_pr_from_evidence_pr: bool = True,
    include_tiny_canary_postmortem: bool = True,
    live_shadow_divergence_bps: float = 3.0,
    reconciliation_clean: bool = True,
    duplicate_order_state_count: int | None = 0,
    unknown_order_state_count: int | None = 0,
    cap_breach_count: int | None = 0,
    evidence_degraded: bool = False,
    include_scale_up_review_evidence: bool = True,
    scale_up_review_full_gates_green: bool = True,
    scale_up_review_authorized: bool = False,
    scale_up_review_live_authorized: bool = False,
    scale_up_review_canary_authorized: bool = False,
    include_user_scale_up_approval: bool = True,
    user_scale_up_approval_authorized: bool = False,
    user_scale_up_approval_scope: str = "separate_scale_up_pr_review_only",
    include_separate_scale_up_pr: bool = True,
    separate_scale_up_pr_from_evidence_pr: bool = True,
    separate_scale_up_pr_approval_before_merge: bool = True,
    separate_scale_up_pr_full_gates_green: bool = True,
    scale_up_enablement_in_evidence_pr: bool = False,
    separate_scale_up_pr_stop_conditions: list[str] | None = None,
    include_scale_up_execution_block: bool = True,
    scale_up_execution_pr_merged: bool = False,
    scale_up_execution_separate_pr_url: str = "https://github.com/max-chad/ai-screener/pull/100",
    scale_up_execution_deploy_approval_ref: str = "",
    scale_up_execution_deploy_approval_scope: str = "separate_scale_up_deploy_review_only",
    scale_up_execution_production_full_gates_green: bool = False,
    scale_up_execution_runtime_kill_switch_default_on: bool = True,
    scale_up_execution_paper_dry_run_default: bool = True,
    scale_up_execution_live_submit_cap_zero_until_deploy: bool = True,
    scale_up_execution_runtime_secret_access: bool = False,
    scale_up_execution_authorized: bool = False,
) -> None:
    artifacts = storage / "artifacts"
    artifacts.mkdir(parents=True)
    decision_rows = []
    shadow_rows = []
    for cycle_id in range(1, 101):
        market_id = f"m{cycle_id}"
        decision_rows.append(
            {
                "cycle_id": cycle_id,
                "decision_ts": 1_700_000_000 + (cycle_id % 4) * 86_400 + cycle_id,
                "market_id": market_id,
                "family": "alpha",
                "decision": "promote",
                "live_allowed": False,
                "forecast_probability": 0.55,
                "fee_bps": 2.0,
                "fee_source": "polymarket_fee_schedule",
                "book_depth_notional": 250.0,
                "quote_age_ms": 500.0,
                "spread_bps": 25.0,
                "edge_bps": 12.0,
            }
        )
        shadow_rows.append(
            {
                "cycle_id": cycle_id,
                "market_id": market_id,
                "family": "alpha",
                "observation_status": "observed",
                "requested_notional": 1.0,
                "executable_notional": 1.0,
                "net_entry_edge_bps": 12.0,
            }
        )
    leaderboard_row = {
        "family": "alpha",
        "leaderboard_rank": 1,
        "gate_clear": True,
        "stale_rate": 0.0,
        "future_quote_rate": 0.0,
        "missing_cost_rate": 0.0,
        "readiness_blockers": [],
    }
    if include_source_lcb:
        leaderboard_row["category_source_lcb_net_ev_bps_by_category_source"] = {source_lcb_key: 4.0}
    if include_replay_fill:
        leaderboard_row["replay_fill_qualified_count"] = 100
    if include_audit_chain:
        leaderboard_row["readiness_audit_evidence_chain"] = {
            "raw_signal_ref": "decision_journal:cycle-100:m100",
            "advisory_forecast_ref": "forecast_scorecard:alpha:politics",
            "economics_ref": "ev_complete:alpha:politics:polymarket_tags",
            "replay_ref": "shadow_replay:alpha:100",
            "oos_after_cost_ref": "oos_after_cost:alpha:politics:polymarket_tags",
            "artifact_retention_ref": "artifacts/cycle-100.json",
        }
    if include_review_clearance:
        leaderboard_row["independent_review"] = {
            "reviewed": True,
            "data_leakage_findings": [],
            "readiness_shortcut_findings": [],
        }
    canary_controls = {
        "user_approval_artifact_ref": "approvals/stage-6.2-user-approval.md" if include_canary_user_approval else "",
        "max_notional_per_order": 5.0,
        "max_orders_per_cycle": 1,
        "max_daily_loss": 10.0,
        "selected_market_id": canary_selected_market_id,
        "allowlist": [{"family": "alpha", "category": "politics", "market_id": canary_allowlist_market_id}],
        "kill_switch_tested": True,
        "durable_pre_submit_intent_ledger": True,
        "duplicate_retry_submission_guard": duplicate_retry_submission_guard,
        "mandatory_reconciliation": True,
        "unknown_order_state_blocks_submit": True,
    }
    separate_canary_pr = {
        "pr_url": "https://github.com/max-chad/ai-screener/pull/99",
        "branch": "bot/20260513-stage-6-3-tiny-canary",
        "safety_runbook_ref": "docs/runbooks/tiny-canary.md",
        "full_gates_green": True,
        "explicit_user_approval_before_merge": separate_canary_pr_approval_before_merge,
        "minimal_capital_notional": 5.0,
        "immediate_stop_conditions": ["daily_loss_cap", "unknown_order_state", "live_shadow_divergence"],
        "separate_from_evidence_pr": separate_canary_pr_from_evidence_pr,
        "live_enablement_in_evidence_pr": False,
    } if include_separate_canary_pr else {}
    tiny_canary_postmortem = {
        "postmortem_ref": "reports/tiny-canary-postmortem.md",
        "live_shadow_divergence_bps": live_shadow_divergence_bps,
        "reconciliation_clean": reconciliation_clean,
        "evidence_degraded": evidence_degraded,
        "scale_up_requested": False,
        "scale_up_authorized": False,
    } if include_tiny_canary_postmortem else {}
    if include_tiny_canary_postmortem and duplicate_order_state_count is not None:
        tiny_canary_postmortem["duplicate_order_state_count"] = duplicate_order_state_count
    if include_tiny_canary_postmortem and unknown_order_state_count is not None:
        tiny_canary_postmortem["unknown_order_state_count"] = unknown_order_state_count
    if include_tiny_canary_postmortem and cap_breach_count is not None:
        tiny_canary_postmortem["cap_breach_count"] = cap_breach_count
    scale_up_review_evidence = {
        "review_packet_ref": "reports/scale-up-review-evidence.md",
        "postmortem_review_ref": "reports/tiny-canary-postmortem.md#review",
        "independent_review_ref": "reviews/scale-up-evidence-pass.md",
        "full_gates_green": scale_up_review_full_gates_green,
        "risk_limits_ref": "docs/runbooks/scale-up-risk-limits.md",
        "rollback_runbook_ref": "docs/runbooks/scale-up-rollback.md",
        "live_authorized": scale_up_review_live_authorized,
        "canary_authorized": scale_up_review_canary_authorized,
        "scale_up_authorized": scale_up_review_authorized,
    } if include_scale_up_review_evidence else {}
    user_scale_up_approval = {
        "approval_artifact_ref": "approvals/stage-7.2-user-scale-up-approval.md",
        "approver": "user",
        "approval_scope": user_scale_up_approval_scope,
        "review_packet_ref": "reports/scale-up-review-evidence.md",
        "risk_limits_ref": "docs/runbooks/scale-up-risk-limits.md",
        "rollback_runbook_ref": "docs/runbooks/scale-up-rollback.md",
        "separate_scale_up_pr_required": True,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": user_scale_up_approval_authorized,
    } if include_user_scale_up_approval else {}
    separate_scale_up_pr = {
        "pr_url": "https://github.com/max-chad/ai-screener/pull/100",
        "branch": "bot/20260514-stage-7-3-scale-up-boundary",
        "separate_from_evidence_pr": separate_scale_up_pr_from_evidence_pr,
        "full_gates_green": separate_scale_up_pr_full_gates_green,
        "safety_runbook_ref": "docs/runbooks/scale-up-safety.md",
        "explicit_user_approval_before_merge": separate_scale_up_pr_approval_before_merge,
        "risk_limits_ref": "docs/runbooks/scale-up-risk-limits.md",
        "rollback_runbook_ref": "docs/runbooks/scale-up-rollback.md",
        "max_notional_per_order": 25.0,
        "max_orders_per_cycle": 1,
        "max_daily_loss": 25.0,
        "immediate_stop_conditions": separate_scale_up_pr_stop_conditions
        if separate_scale_up_pr_stop_conditions is not None
        else ["daily_loss_cap", "unknown_order_state", "live_shadow_divergence"],
        "live_enablement_in_evidence_pr": False,
        "scale_up_enablement_in_evidence_pr": scale_up_enablement_in_evidence_pr,
        "live_authorized": False,
        "canary_authorized": False,
        "scale_up_authorized": False,
    } if include_separate_scale_up_pr else {}
    scale_up_execution_block = {
        "separate_scale_up_pr_url": scale_up_execution_separate_pr_url,
        "separate_scale_up_pr_merged": scale_up_execution_pr_merged,
        "deploy_approval_ref": scale_up_execution_deploy_approval_ref,
        "deploy_approval_scope": scale_up_execution_deploy_approval_scope,
        "production_full_gates_green": scale_up_execution_production_full_gates_green,
        "runtime_kill_switch_default_on": scale_up_execution_runtime_kill_switch_default_on,
        "paper_dry_run_default": scale_up_execution_paper_dry_run_default,
        "live_submit_cap_zero_until_deploy": scale_up_execution_live_submit_cap_zero_until_deploy,
        "exchange_enablement_in_evidence_pr": False,
        "runtime_secret_access": scale_up_execution_runtime_secret_access,
        "deploy_authorized": scale_up_execution_authorized,
        "live_authorized": scale_up_execution_authorized,
        "canary_authorized": False,
        "scale_up_authorized": scale_up_execution_authorized,
    } if include_scale_up_execution_block else {}
    _write_jsonl(storage / "decision_journal.jsonl", decision_rows)
    _write_jsonl(storage / "shadow_trade_observations.jsonl", shadow_rows)
    (artifacts / "cycle-100.json").write_text(
        json.dumps(
            {
                "cycle_id": 100,
                "execution_mode": "paper",
                "executor_dry_run": True,
                "live_allowed": False,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "phase3_candidate_leaderboard_rows": [leaderboard_row],
                "artifact_retention_complete": True,
                "stage6_canary_manifest_controls": canary_controls,
                "stage6_separate_canary_pr": separate_canary_pr,
                "stage6_tiny_canary_postmortem": tiny_canary_postmortem,
                "stage7_scale_up_review_evidence": scale_up_review_evidence,
                "stage7_user_scale_up_approval": user_scale_up_approval,
                "stage7_separate_scale_up_pr": separate_scale_up_pr,
                "stage7_scale_up_execution_block": scale_up_execution_block,
            }
        ),
        encoding="utf-8",
    )


def test_alpha_factory_status_reports_central_plan_progress_and_next_stage(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    plan_path = Path("docs/plans/2026-05-13-central-alpha-factory-development-plan.md")
    storage = tmp_path / "observe"
    _write_minimal_observe_storage(storage)

    status = build_alpha_factory_status(plan_path=plan_path, observe_storage_dir=storage)

    assert status["schema_version"] == 1
    assert status["central_plan"]["path"] == str(plan_path)
    assert status["central_plan"]["baseline_progress_percent"] == 0.0
    assert status["central_plan"]["current_progress_percent"] == 100.0
    assert status["central_plan"]["completed_stage_weight_percent"] == 15.0
    assert status["central_plan"]["completed_substage_progress_percent"] == 85.0
    assert status["central_plan"]["remaining_iteration_estimate"] == {
        "low": 10,
        "midpoint": 14,
        "high": 16,
    }
    assert status["stage_status"] == {
        "last_completed_stage": "stage_7_4_scale_up_execution_blocked_pending_separate_pr",
        "active_stage": "stage_7_scale_up_review_blocked_pending_evidence",
        "active_substage": "stage_7_closeout_ready_for_final_review",
        "next_iteration": "final closeout review: evidence PR remains advisory-only and scale-up execution blocked",
    }
    assert status["safety"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
    }
    assert status["latest_evidence"]["available"] is True
    assert status["latest_evidence"]["latest_cycle_id"] == 7
    assert status["latest_evidence"]["live_submit_attempts_in_cycle"] == 0
    assert status["latest_evidence"]["executions_submitted"] == 0
    assert status["latest_evidence"]["forecast_scorecard_blocker"] == "no_forecast_scorecard_segments"
    assert status["latest_evidence"]["forecast_oos_calibration_blocker"] == "forecast_oos_calibration_report_missing"
    assert status["latest_evidence"]["main_blocker"] == "no_forecast_scorecard_segments"
    readiness = status["stage_5_6_observe_window_readiness"]
    assert readiness["stage6_planning_ready"] is False
    assert readiness["advisory_only"] is True
    assert readiness["not_for_runtime_policy"] is True
    assert readiness["blockers"] == [
        "insufficient_cycles",
        "insufficient_independent_days",
        "no_ranked_candidate_families",
        "insufficient_ev_complete_candidates",
        "insufficient_fill_qualified_replay_rows",
        "missing_artifact_retention_complete_evidence",
    ]
    assert readiness["requirements"]["cycles"] == {"observed": 1, "required": 100, "met": False}
    assert readiness["requirements"]["ev_complete_candidates"] == {"observed": 0, "required": 100, "met": False}


def test_alpha_factory_status_reports_observe_window_ready_for_stage6_planning(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    status = build_alpha_factory_status(observe_storage_dir=storage)

    readiness = status["stage_5_6_observe_window_readiness"]
    assert readiness["stage6_planning_ready"] is True
    assert readiness["blockers"] == []
    assert readiness["requirements"]["cycles"] == {"observed": 100, "required": 100, "met": True}
    assert readiness["requirements"]["independent_days"] == {"observed": 4, "required": 3, "met": True}
    assert readiness["requirements"]["distinct_markets_per_candidate_family"] == {
        "observed": {"alpha": 100},
        "required": 20,
        "met": True,
    }
    assert readiness["requirements"]["fill_qualified_replay_rows"] == {"observed": 100, "required": 100, "met": True}
    assert readiness["requirements"]["artifact_retention_complete"] == {"observed": True, "required": True, "met": True}
    audit = status["stage_6_1_readiness_audit_package"]
    assert audit["advisory_only"] is True
    assert audit["not_for_runtime_policy"] is True
    assert audit["live_authorized"] is False
    assert audit["canary_authorized"] is False
    assert audit["human_review_ready"] is True
    assert audit["blockers"] == []
    assert audit["selected_candidate"] == {
        "family": "alpha",
        "category": "politics",
        "source": "polymarket_tags",
        "leaderboard_rank": 1,
    }
    assert audit["acceptance_gates"] == {
        "observe_window_ready": True,
        "full_evidence_chain_present": True,
        "blocker_counts_clean_or_user_accepted": True,
        "artifact_retention_complete": True,
        "independent_review_clear": True,
    }
    assert audit["evidence_chain"]["oos_after_cost_ref"] == "oos_after_cost:alpha:politics:polymarket_tags"


def test_alpha_factory_status_reports_canary_manifest_controls_for_separate_pr(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    status = build_alpha_factory_status(observe_storage_dir=storage)

    manifest = status["stage_6_2_canary_manifest_and_controls"]
    assert manifest["advisory_only"] is True
    assert manifest["not_for_runtime_policy"] is True
    assert manifest["live_authorized"] is False
    assert manifest["canary_authorized"] is False
    assert manifest["separate_pr_required"] is True
    assert manifest["ready_for_separate_pr"] is True
    assert manifest["blockers"] == []
    assert manifest["selected_candidate"] == {
        "family": "alpha",
        "category": "politics",
        "source": "polymarket_tags",
        "market_id": "m100",
        "leaderboard_rank": 1,
    }
    assert manifest["user_approval_artifact_ref"] == "approvals/stage-6.2-user-approval.md"
    assert manifest["control_gates"] == {
        "readiness_audit_package_green": True,
        "explicit_user_approval_artifact": True,
        "tiny_max_notional_per_order": True,
        "max_orders_per_cycle_one": True,
        "max_daily_loss_cap_present": True,
        "family_category_market_allowlist": True,
        "kill_switch_tested": True,
        "durable_pre_submit_intent_ledger": True,
        "duplicate_retry_submission_guard": True,
        "mandatory_reconciliation": True,
        "unknown_order_state_blocks_submit": True,
    }
    assert manifest["controls"]["max_notional_per_order"] == {"observed": 5.0, "required_max": 5.0, "met": True}


def test_alpha_factory_status_canary_manifest_fails_closed_without_approval_or_retry_guard(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(
        storage,
        include_canary_user_approval=False,
        duplicate_retry_submission_guard=False,
    )

    manifest = build_alpha_factory_status(observe_storage_dir=storage)["stage_6_2_canary_manifest_and_controls"]
    assert manifest["ready_for_separate_pr"] is False
    assert manifest["canary_authorized"] is False
    assert manifest["blockers"] == [
        "missing_explicit_user_approval_artifact",
        "missing_duplicate_retry_submission_guard",
    ]
    mismatched_allowlist = tmp_path / "mismatched-allowlist"
    _write_useful_observe_storage(mismatched_allowlist, canary_allowlist_market_id="other-market")
    allowlist_manifest = build_alpha_factory_status(observe_storage_dir=mismatched_allowlist)[
        "stage_6_2_canary_manifest_and_controls"
    ]
    assert allowlist_manifest["ready_for_separate_pr"] is False
    assert "incomplete_family_category_market_allowlist" in allowlist_manifest["blockers"]


def test_alpha_factory_status_reports_separate_canary_pr_boundary(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    status = build_alpha_factory_status(observe_storage_dir=storage)

    boundary = status["stage_6_3_separate_canary_pr_boundary"]
    assert boundary["advisory_only"] is True
    assert boundary["not_for_runtime_policy"] is True
    assert boundary["live_authorized"] is False
    assert boundary["canary_authorized"] is False
    assert boundary["separate_pr_required"] is True
    assert boundary["merge_or_deploy_authorized"] is False
    assert boundary["ready_for_user_merge_review"] is True
    assert boundary["blockers"] == []
    assert boundary["separate_pr"] == {
        "pr_url": "https://github.com/max-chad/ai-screener/pull/99",
        "branch": "bot/20260513-stage-6-3-tiny-canary",
        "safety_runbook_ref": "docs/runbooks/tiny-canary.md",
    }
    assert boundary["acceptance_gates"] == {
        "canary_manifest_ready_for_separate_pr": True,
        "separate_pr_url_present": True,
        "separate_from_evidence_pr": True,
        "full_gates_green": True,
        "safety_runbook_updated": True,
        "explicit_user_approval_before_merge": True,
        "minimal_capital": True,
        "immediate_stop_conditions_present": True,
        "no_live_enablement_in_evidence_pr": True,
    }
    assert boundary["controls"]["minimal_capital_notional"] == {"observed": 5.0, "required_max": 5.0, "met": True}


def test_alpha_factory_status_separate_canary_pr_boundary_fails_closed_without_approval_or_separation(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_pr = tmp_path / "missing-pr"
    _write_useful_observe_storage(missing_pr, include_separate_canary_pr=False)
    missing_boundary = build_alpha_factory_status(observe_storage_dir=missing_pr)[
        "stage_6_3_separate_canary_pr_boundary"
    ]
    assert missing_boundary["ready_for_user_merge_review"] is False
    assert missing_boundary["merge_or_deploy_authorized"] is False
    assert "missing_separate_canary_pr_url" in missing_boundary["blockers"]
    assert "separate_canary_pr_not_proven_separate" in missing_boundary["blockers"]

    unsafe_pr = tmp_path / "unsafe-pr"
    _write_useful_observe_storage(
        unsafe_pr,
        separate_canary_pr_approval_before_merge=False,
        separate_canary_pr_from_evidence_pr=False,
    )
    unsafe_boundary = build_alpha_factory_status(observe_storage_dir=unsafe_pr)[
        "stage_6_3_separate_canary_pr_boundary"
    ]
    assert unsafe_boundary["ready_for_user_merge_review"] is False
    assert unsafe_boundary["merge_or_deploy_authorized"] is False
    assert "missing_explicit_user_approval_before_merge" in unsafe_boundary["blockers"]
    assert "separate_canary_pr_not_proven_separate" in unsafe_boundary["blockers"]


def test_alpha_factory_status_reports_tiny_canary_postmortem_loop(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    status = build_alpha_factory_status(observe_storage_dir=storage)

    postmortem = status["stage_6_4_tiny_canary_postmortem_loop"]
    assert postmortem["advisory_only"] is True
    assert postmortem["not_for_runtime_policy"] is True
    assert postmortem["live_authorized"] is False
    assert postmortem["canary_authorized"] is False
    assert postmortem["scale_up_authorized"] is False
    assert postmortem["ready_for_scale_up_review"] is True
    assert postmortem["postmortem_ref"] == "reports/tiny-canary-postmortem.md"
    assert postmortem["blockers"] == []
    assert postmortem["acceptance_gates"] == {
        "separate_canary_pr_review_ready": True,
        "postmortem_ref_present": True,
        "live_shadow_divergence_below_threshold": True,
        "reconciliation_clean": True,
        "no_duplicate_order_states": True,
        "no_unknown_order_states": True,
        "no_cap_breach": True,
        "evidence_not_degraded": True,
        "scale_up_not_authorized_in_evidence_pr": True,
    }
    assert postmortem["controls"]["live_shadow_divergence_bps"] == {"observed": 3.0, "required_max": 5.0, "met": True}


def test_alpha_factory_status_tiny_canary_postmortem_fails_closed_on_divergence_or_degradation(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_postmortem = tmp_path / "missing-postmortem"
    _write_useful_observe_storage(missing_postmortem, include_tiny_canary_postmortem=False)
    missing = build_alpha_factory_status(observe_storage_dir=missing_postmortem)[
        "stage_6_4_tiny_canary_postmortem_loop"
    ]
    assert missing["ready_for_scale_up_review"] is False
    assert missing["scale_up_authorized"] is False
    assert "missing_tiny_canary_postmortem_ref" in missing["blockers"]
    assert "live_shadow_divergence_above_threshold" in missing["blockers"]

    degraded_postmortem = tmp_path / "degraded-postmortem"
    _write_useful_observe_storage(
        degraded_postmortem,
        live_shadow_divergence_bps=9.0,
        reconciliation_clean=False,
        duplicate_order_state_count=1,
        unknown_order_state_count=1,
        cap_breach_count=1,
        evidence_degraded=True,
    )
    degraded = build_alpha_factory_status(observe_storage_dir=degraded_postmortem)[
        "stage_6_4_tiny_canary_postmortem_loop"
    ]
    assert degraded["ready_for_scale_up_review"] is False
    assert degraded["scale_up_authorized"] is False
    assert degraded["blockers"] == [
        "live_shadow_divergence_above_threshold",
        "reconciliation_not_clean",
        "duplicate_order_states_present",
        "unknown_order_states_present",
        "canary_cap_breach_present",
        "canary_evidence_degraded_stop_required",
    ]


def test_alpha_factory_status_tiny_canary_postmortem_fails_closed_on_missing_order_state_counts(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_counts = tmp_path / "missing-counts"
    _write_useful_observe_storage(
        missing_counts,
        duplicate_order_state_count=None,
        unknown_order_state_count=None,
        cap_breach_count=None,
    )

    postmortem = build_alpha_factory_status(observe_storage_dir=missing_counts)[
        "stage_6_4_tiny_canary_postmortem_loop"
    ]
    assert postmortem["ready_for_scale_up_review"] is False
    assert postmortem["scale_up_authorized"] is False
    assert postmortem["blockers"] == [
        "duplicate_order_states_present",
        "unknown_order_states_present",
        "canary_cap_breach_present",
    ]


def test_alpha_factory_status_tiny_canary_postmortem_fails_closed_on_fractional_order_state_counts(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    fractional_counts = tmp_path / "fractional-counts"
    _write_useful_observe_storage(
        fractional_counts,
        duplicate_order_state_count=0.5,
        unknown_order_state_count=0.25,
        cap_breach_count=0.1,
    )

    postmortem = build_alpha_factory_status(observe_storage_dir=fractional_counts)[
        "stage_6_4_tiny_canary_postmortem_loop"
    ]
    assert postmortem["ready_for_scale_up_review"] is False
    assert postmortem["blockers"] == [
        "duplicate_order_states_present",
        "unknown_order_states_present",
        "canary_cap_breach_present",
    ]


def test_alpha_factory_status_reports_scale_up_review_evidence_package(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    status = build_alpha_factory_status(observe_storage_dir=storage)

    review = status["stage_7_1_scale_up_review_evidence_package"]
    assert review["advisory_only"] is True
    assert review["not_for_runtime_policy"] is True
    assert review["live_authorized"] is False
    assert review["canary_authorized"] is False
    assert review["scale_up_authorized"] is False
    assert review["user_approval_required"] is True
    assert review["ready_for_user_scale_up_approval"] is True
    assert review["review_packet_ref"] == "reports/scale-up-review-evidence.md"
    assert review["blockers"] == []
    assert review["acceptance_gates"] == {
        "tiny_canary_postmortem_ready": True,
        "review_packet_present": True,
        "postmortem_review_present": True,
        "independent_review_present": True,
        "full_gates_green": True,
        "risk_limits_present": True,
        "rollback_runbook_present": True,
        "no_live_or_canary_authorization_in_evidence_pr": True,
        "scale_up_not_authorized_in_evidence_pr": True,
    }


def test_alpha_factory_status_scale_up_review_evidence_fails_closed_without_packet_or_on_authorization_leak(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_packet = tmp_path / "missing-packet"
    _write_useful_observe_storage(missing_packet, include_scale_up_review_evidence=False)
    missing = build_alpha_factory_status(observe_storage_dir=missing_packet)[
        "stage_7_1_scale_up_review_evidence_package"
    ]
    assert missing["ready_for_user_scale_up_approval"] is False
    assert missing["scale_up_authorized"] is False
    assert "missing_scale_up_review_packet_ref" in missing["blockers"]
    assert "missing_independent_scale_up_review_ref" in missing["blockers"]

    leaked_auth = tmp_path / "leaked-auth"
    _write_useful_observe_storage(
        leaked_auth,
        scale_up_review_full_gates_green=False,
        scale_up_review_authorized=True,
    )
    leaked = build_alpha_factory_status(observe_storage_dir=leaked_auth)[
        "stage_7_1_scale_up_review_evidence_package"
    ]
    assert leaked["ready_for_user_scale_up_approval"] is False
    assert leaked["scale_up_authorized"] is False
    assert "scale_up_review_full_gates_not_green" in leaked["blockers"]
    assert "scale_up_authorization_leaked_into_evidence_pr" in leaked["blockers"]

    live_canary_leak = tmp_path / "live-canary-leak"
    _write_useful_observe_storage(
        live_canary_leak,
        scale_up_review_live_authorized=True,
        scale_up_review_canary_authorized=True,
    )
    leaked_live_canary = build_alpha_factory_status(observe_storage_dir=live_canary_leak)[
        "stage_7_1_scale_up_review_evidence_package"
    ]
    assert leaked_live_canary["ready_for_user_scale_up_approval"] is False
    assert leaked_live_canary["live_authorized"] is False
    assert leaked_live_canary["canary_authorized"] is False
    assert "live_or_canary_authorization_leaked_into_evidence_pr" in leaked_live_canary["blockers"]


def test_alpha_factory_status_reports_user_scale_up_approval_artifact(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    approval = build_alpha_factory_status(observe_storage_dir=storage)["stage_7_2_user_scale_up_approval_artifact"]
    assert approval["advisory_only"] is True
    assert approval["not_for_runtime_policy"] is True
    assert approval["live_authorized"] is False
    assert approval["canary_authorized"] is False
    assert approval["scale_up_authorized"] is False
    assert approval["ready_for_separate_scale_up_pr"] is True
    assert approval["approval_artifact_ref"] == "approvals/stage-7.2-user-scale-up-approval.md"
    assert approval["approval_scope"] == "separate_scale_up_pr_review_only"
    assert approval["acceptance_gates"] == {
        "scale_up_review_ready_for_user_approval": True,
        "approval_artifact_present": True,
        "approval_scope_is_review_only": True,
        "review_packet_matches_scale_up_review": True,
        "risk_limits_match_scale_up_review": True,
        "rollback_runbook_matches_scale_up_review": True,
        "separate_scale_up_pr_required": True,
        "no_live_or_canary_authorization_in_approval_artifact": True,
        "scale_up_not_authorized_in_evidence_pr": True,
    }
    assert approval["blockers"] == []


def test_alpha_factory_status_user_scale_up_approval_fails_closed_without_artifact_or_on_authorization_leak(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_artifact = tmp_path / "missing-artifact"
    _write_useful_observe_storage(missing_artifact, include_user_scale_up_approval=False)
    missing = build_alpha_factory_status(observe_storage_dir=missing_artifact)["stage_7_2_user_scale_up_approval_artifact"]
    assert missing["ready_for_separate_scale_up_pr"] is False
    assert missing["scale_up_authorized"] is False
    assert "missing_user_scale_up_approval_artifact_ref" in missing["blockers"]

    leaked_auth = tmp_path / "leaked-auth"
    _write_useful_observe_storage(leaked_auth, user_scale_up_approval_authorized=True)
    leaked = build_alpha_factory_status(observe_storage_dir=leaked_auth)["stage_7_2_user_scale_up_approval_artifact"]
    assert leaked["ready_for_separate_scale_up_pr"] is False
    assert leaked["scale_up_authorized"] is False
    assert "scale_up_authorization_leaked_into_evidence_pr" in leaked["blockers"]

    broad_scope = tmp_path / "broad-scope"
    _write_useful_observe_storage(broad_scope, user_scale_up_approval_scope="approve_live_scale_up")
    scoped = build_alpha_factory_status(observe_storage_dir=broad_scope)["stage_7_2_user_scale_up_approval_artifact"]
    assert scoped["ready_for_separate_scale_up_pr"] is False
    assert "user_approval_scope_not_review_only" in scoped["blockers"]


def test_alpha_factory_status_reports_separate_scale_up_pr_boundary(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    boundary = build_alpha_factory_status(observe_storage_dir=storage)["stage_7_3_separate_scale_up_pr_boundary"]
    assert boundary["advisory_only"] is True
    assert boundary["not_for_runtime_policy"] is True
    assert boundary["merge_or_deploy_authorized"] is False
    assert boundary["live_authorized"] is False
    assert boundary["canary_authorized"] is False
    assert boundary["scale_up_authorized"] is False
    assert boundary["ready_for_user_merge_review"] is True
    assert boundary["pr_url"] == "https://github.com/max-chad/ai-screener/pull/100"
    assert boundary["branch"] == "bot/20260514-stage-7-3-scale-up-boundary"
    assert boundary["acceptance_gates"] == {
        "user_scale_up_approval_ready": True,
        "separate_pr_url_present": True,
        "separate_from_evidence_pr": True,
        "full_gates_green": True,
        "safety_runbook_present": True,
        "explicit_user_approval_before_merge": True,
        "risk_limits_match_user_approval": True,
        "rollback_runbook_match_user_approval": True,
        "scale_up_caps_present_and_bounded": True,
        "immediate_stop_conditions_present": True,
        "no_live_or_scale_up_enablement_in_evidence_pr": True,
        "no_authorization_leak_in_boundary_artifact": True,
    }
    assert boundary["blockers"] == []


def test_alpha_factory_status_separate_scale_up_pr_boundary_fails_closed_on_missing_pr_or_leakage(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_pr = tmp_path / "missing-pr"
    _write_useful_observe_storage(missing_pr, include_separate_scale_up_pr=False)
    missing = build_alpha_factory_status(observe_storage_dir=missing_pr)["stage_7_3_separate_scale_up_pr_boundary"]
    assert missing["ready_for_user_merge_review"] is False
    assert missing["merge_or_deploy_authorized"] is False
    assert missing["scale_up_authorized"] is False
    assert "missing_separate_scale_up_pr_url" in missing["blockers"]
    assert "missing_scale_up_safety_runbook_update" in missing["blockers"]

    unproven_separation = tmp_path / "unproven-separation"
    _write_useful_observe_storage(unproven_separation, separate_scale_up_pr_from_evidence_pr=False)
    unproven = build_alpha_factory_status(observe_storage_dir=unproven_separation)[
        "stage_7_3_separate_scale_up_pr_boundary"
    ]
    assert unproven["ready_for_user_merge_review"] is False
    assert "separate_scale_up_pr_not_proven_separate" in unproven["blockers"]

    leaked = tmp_path / "leaked"
    _write_useful_observe_storage(leaked, scale_up_enablement_in_evidence_pr=True)
    leaked_boundary = build_alpha_factory_status(observe_storage_dir=leaked)["stage_7_3_separate_scale_up_pr_boundary"]
    assert leaked_boundary["ready_for_user_merge_review"] is False
    assert leaked_boundary["scale_up_authorized"] is False
    assert "live_or_scale_up_enablement_leaked_into_evidence_pr" in leaked_boundary["blockers"]

    missing_approval = tmp_path / "missing-approval"
    _write_useful_observe_storage(missing_approval, separate_scale_up_pr_approval_before_merge=False)
    approval_boundary = build_alpha_factory_status(observe_storage_dir=missing_approval)[
        "stage_7_3_separate_scale_up_pr_boundary"
    ]
    assert approval_boundary["ready_for_user_merge_review"] is False
    assert "missing_explicit_user_approval_before_merge" in approval_boundary["blockers"]

    missing_stop_conditions = tmp_path / "missing-stop-conditions"
    _write_useful_observe_storage(missing_stop_conditions, separate_scale_up_pr_stop_conditions=[])
    stop_boundary = build_alpha_factory_status(observe_storage_dir=missing_stop_conditions)[
        "stage_7_3_separate_scale_up_pr_boundary"
    ]
    assert stop_boundary["ready_for_user_merge_review"] is False
    assert "missing_scale_up_immediate_stop_conditions" in stop_boundary["blockers"]


def test_alpha_factory_status_reports_scale_up_execution_blocked_pending_separate_pr_merge(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(storage)

    execution = build_alpha_factory_status(observe_storage_dir=storage)[
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr"
    ]

    assert execution["advisory_only"] is True
    assert execution["not_for_runtime_policy"] is True
    assert execution["execution_blocked"] is True
    assert execution["deploy_authorized"] is False
    assert execution["live_authorized"] is False
    assert execution["canary_authorized"] is False
    assert execution["scale_up_authorized"] is False
    assert execution["ready_for_deploy_review"] is False
    assert execution["required_next_action"] == "merge_separate_scale_up_pr_and_collect_explicit_deploy_approval"
    assert execution["separate_scale_up_pr_url"] == "https://github.com/max-chad/ai-screener/pull/100"
    assert execution["acceptance_gates"] == {
        "separate_scale_up_boundary_ready": True,
        "separate_scale_up_pr_url_present": True,
        "separate_scale_up_pr_url_matches_boundary": True,
        "separate_scale_up_pr_merged": False,
        "deploy_approval_artifact_present": False,
        "deploy_approval_scope_is_review_only": True,
        "production_full_gates_green": False,
        "runtime_kill_switch_default_on": True,
        "paper_dry_run_default": True,
        "live_submit_cap_zero_until_deploy": True,
        "no_exchange_enablement_in_evidence_pr": True,
        "no_runtime_secret_access": True,
        "no_authorization_leak_in_execution_block": True,
    }
    assert execution["blockers"] == [
        "separate_scale_up_pr_not_merged",
        "missing_scale_up_deploy_approval_artifact",
        "scale_up_deploy_full_gates_not_green",
    ]


def test_alpha_factory_status_scale_up_execution_block_can_be_ready_for_review_but_never_authorizes(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    storage = tmp_path / "observe"
    _write_useful_observe_storage(
        storage,
        scale_up_execution_pr_merged=True,
        scale_up_execution_deploy_approval_ref="approvals/stage-7.4-deploy-review.md",
        scale_up_execution_production_full_gates_green=True,
    )

    execution = build_alpha_factory_status(observe_storage_dir=storage)[
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr"
    ]

    assert execution["ready_for_deploy_review"] is True
    assert execution["execution_blocked"] is True
    assert execution["deploy_authorized"] is False
    assert execution["live_authorized"] is False
    assert execution["scale_up_authorized"] is False
    assert execution["blockers"] == []


def test_alpha_factory_status_scale_up_execution_block_fails_closed_on_runtime_or_auth_leakage(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    secret_access = tmp_path / "secret-access"
    _write_useful_observe_storage(secret_access, scale_up_execution_runtime_secret_access=True)
    secret_execution = build_alpha_factory_status(observe_storage_dir=secret_access)[
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr"
    ]
    assert secret_execution["ready_for_deploy_review"] is False
    assert secret_execution["live_authorized"] is False
    assert "runtime_secret_access_detected" in secret_execution["blockers"]

    leaked_auth = tmp_path / "leaked-auth"
    _write_useful_observe_storage(leaked_auth, scale_up_execution_authorized=True)
    leaked_execution = build_alpha_factory_status(observe_storage_dir=leaked_auth)[
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr"
    ]
    assert leaked_execution["ready_for_deploy_review"] is False
    assert leaked_execution["deploy_authorized"] is False
    assert leaked_execution["scale_up_authorized"] is False
    assert "authorization_leaked_into_scale_up_execution_block" in leaked_execution["blockers"]


def test_alpha_factory_status_scale_up_execution_block_fails_closed_on_missing_or_mismatched_pr_url(
    tmp_path: Path,
) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_url = tmp_path / "missing-url"
    _write_useful_observe_storage(
        missing_url,
        scale_up_execution_pr_merged=True,
        scale_up_execution_separate_pr_url="",
        scale_up_execution_deploy_approval_ref="approvals/stage-7.4-deploy-review.md",
        scale_up_execution_production_full_gates_green=True,
    )
    missing_execution = build_alpha_factory_status(observe_storage_dir=missing_url)[
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr"
    ]
    assert missing_execution["ready_for_deploy_review"] is False
    assert "missing_scale_up_execution_separate_pr_url" in missing_execution["blockers"]
    assert "scale_up_execution_pr_url_mismatch" in missing_execution["blockers"]

    mismatched_url = tmp_path / "mismatched-url"
    _write_useful_observe_storage(
        mismatched_url,
        scale_up_execution_pr_merged=True,
        scale_up_execution_separate_pr_url="https://github.com/max-chad/ai-screener/pull/101",
        scale_up_execution_deploy_approval_ref="approvals/stage-7.4-deploy-review.md",
        scale_up_execution_production_full_gates_green=True,
    )
    mismatched_execution = build_alpha_factory_status(observe_storage_dir=mismatched_url)[
        "stage_7_4_scale_up_execution_blocked_pending_separate_pr"
    ]
    assert mismatched_execution["ready_for_deploy_review"] is False
    assert "scale_up_execution_pr_url_mismatch" in mismatched_execution["blockers"]


def test_alpha_factory_status_audit_package_fails_closed_without_chain_or_review(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_chain = tmp_path / "missing-chain"
    _write_useful_observe_storage(missing_chain, include_audit_chain=False)
    chain_audit = build_alpha_factory_status(observe_storage_dir=missing_chain)["stage_6_1_readiness_audit_package"]
    assert chain_audit["human_review_ready"] is False
    assert "missing_full_evidence_chain" in chain_audit["blockers"]

    missing_review = tmp_path / "missing-review"
    _write_useful_observe_storage(missing_review, include_review_clearance=False)
    review_audit = build_alpha_factory_status(observe_storage_dir=missing_review)["stage_6_1_readiness_audit_package"]
    assert review_audit["human_review_ready"] is False
    assert "independent_review_not_clear" in review_audit["blockers"]

    missing_source_identity = tmp_path / "missing-source-identity"
    _write_useful_observe_storage(missing_source_identity, source_lcb_key="politics")
    identity_audit = build_alpha_factory_status(observe_storage_dir=missing_source_identity)[
        "stage_6_1_readiness_audit_package"
    ]
    assert identity_audit["human_review_ready"] is False
    assert "missing_candidate_category_source_identity" in identity_audit["blockers"]


def test_alpha_factory_status_fails_closed_without_source_lcb_or_replay_fill(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    missing_source_lcb = tmp_path / "missing-source-lcb"
    _write_useful_observe_storage(missing_source_lcb, include_source_lcb=False)
    source_readiness = build_alpha_factory_status(observe_storage_dir=missing_source_lcb)[
        "stage_5_6_observe_window_readiness"
    ]
    assert source_readiness["stage6_planning_ready"] is False
    assert "non_positive_category_source_lcb" in source_readiness["blockers"]

    missing_replay_fill = tmp_path / "missing-replay-fill"
    _write_useful_observe_storage(missing_replay_fill, include_replay_fill=False)
    fill_readiness = build_alpha_factory_status(observe_storage_dir=missing_replay_fill)[
        "stage_5_6_observe_window_readiness"
    ]
    assert fill_readiness["stage6_planning_ready"] is False
    assert "insufficient_fill_qualified_replay_rows" in fill_readiness["blockers"]
    assert fill_readiness["requirements"]["fill_qualified_replay_rows"] == {"observed": 0, "required": 100, "met": False}


def test_alpha_factory_status_cli_outputs_json(tmp_path: Path, capsys) -> None:
    from src.reporting.alpha_factory_status import main

    storage = tmp_path / "observe"
    _write_minimal_observe_storage(storage)

    assert main(["--observe-storage-dir", str(storage), "--indent", "0"]) == 0
    output = capsys.readouterr().out
    payload = json.loads(output)

    assert payload["central_plan"]["current_progress_percent"] == 100.0
    assert payload["stage_status"]["active_substage"] == "stage_7_closeout_ready_for_final_review"
    assert payload["latest_evidence"]["main_blocker"] == "no_forecast_scorecard_segments"


def test_alpha_factory_status_fails_closed_when_observe_storage_is_missing(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    status = build_alpha_factory_status(observe_storage_dir=tmp_path / "missing-observe")

    assert status["central_plan"]["current_progress_percent"] == 100.0
    assert status["latest_evidence"] == {
        "available": False,
        "observe_storage_dir": str(tmp_path / "missing-observe"),
        "main_blocker": "observe_storage_missing_required_file",
        "error": str(tmp_path / "missing-observe" / "decision_journal.jsonl"),
    }
    assert status["safety"]["live_authorized"] is False
    assert status["safety"]["canary_authorized"] is False
