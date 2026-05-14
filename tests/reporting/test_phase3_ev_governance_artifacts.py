from __future__ import annotations

import pytest

from src.reporting.phase3_ev_governance_artifacts import build_phase3_ev_governance_artifacts


def _expected_value_diagnostic(
    value: object | None,
    *,
    advisory_only: bool = True,
    compare_only: bool = True,
    not_for_runtime_policy: bool = True,
    probability_ev_available: bool = True,
    economics_evidence_complete: object | None = True,
    quote_freshness_ready: object | None = True,
    forecast_quality_label: object | None = None,
    forecast_brier_score: object | None = 0.35,
    forecast_baseline_brier_score: object | None = 0.45,
    forecast_log_loss: object | None = 0.75,
    forecast_baseline_log_loss: object | None = 0.9,
    calibration_error: object | None = 0.05,
    forecast_metric_sample_count: object | None = 10,
    calibration_bucket_count: object | None = 2,
    forecast_metrics_advisory_only: bool | None = True,
    forecast_metrics_not_for_runtime_policy: bool | None = True,
    forecast_evaluation_mode: object | None = "out_of_sample",
    forecast_split_mode: object | None = None,
    time_split_mode: object | None = None,
    train_window_end_cycle_id: object | None = None,
    evaluation_cycle_id: object | None = None,
    leakage_check_passed: object | None = True,
    leak_check_passed: object | None = True,
    semantic_ambiguity_blocked: object = False,
    semantic_ambiguity_score: object | None = 0.1,
    semantic_risk_score: object | None = 0.1,
    semantic_ambiguity_level: object = "low",
    semantic_risk_level: object = "low",
    resolution_risk_score: object | None = 0.1,
    resolution_ambiguity_level: object = "low",
    resolution_risk_label: object = "low",
) -> dict[str, object]:
    diagnostic = {
        "advisory_only": advisory_only,
        "compare_only": compare_only,
        "not_for_runtime_policy": not_for_runtime_policy,
        "probability_ev_available": probability_ev_available,
        "economics_evidence_complete": economics_evidence_complete,
        "quote_freshness_ready": quote_freshness_ready,
        "net_ev_bps": value,
        "positive_after_cost": isinstance(value, (int, float)) and value > 0,
        "forecast_brier_score": forecast_brier_score,
        "forecast_baseline_brier_score": forecast_baseline_brier_score,
        "forecast_log_loss": forecast_log_loss,
        "forecast_baseline_log_loss": forecast_baseline_log_loss,
        "calibration_error": calibration_error,
        "forecast_metric_sample_count": forecast_metric_sample_count,
        "calibration_bucket_count": calibration_bucket_count,
        "forecast_metrics_advisory_only": forecast_metrics_advisory_only,
        "forecast_metrics_not_for_runtime_policy": forecast_metrics_not_for_runtime_policy,
        "forecast_evaluation_mode": forecast_evaluation_mode,
        "forecast_split_mode": forecast_split_mode,
        "time_split_mode": time_split_mode,
        "train_window_end_cycle_id": train_window_end_cycle_id,
        "evaluation_cycle_id": evaluation_cycle_id,
        "leakage_check_passed": leakage_check_passed,
        "leak_check_passed": leak_check_passed,
        "semantic_ambiguity_blocked": semantic_ambiguity_blocked,
        "semantic_ambiguity_score": semantic_ambiguity_score,
        "semantic_risk_score": semantic_risk_score,
        "semantic_ambiguity_level": semantic_ambiguity_level,
        "semantic_risk_level": semantic_risk_level,
        "resolution_risk_score": resolution_risk_score,
        "resolution_ambiguity_level": resolution_ambiguity_level,
        "resolution_risk_label": resolution_risk_label,
    }
    if forecast_quality_label is not None:
        diagnostic["forecast_quality_label"] = forecast_quality_label
    return diagnostic


def _candidate_row(
    family: str,
    net_ev_bps: object,
    *,
    advisory_only: bool = True,
    compare_only: bool = True,
    not_for_runtime_policy: bool = True,
    probability_ev_available: bool = True,
    economics_evidence_complete: object | None = True,
    quote_freshness_ready: object | None = True,
    forecast_quality_label: object | None = None,
    forecast_brier_score: object | None = 0.35,
    forecast_baseline_brier_score: object | None = 0.45,
    forecast_log_loss: object | None = 0.75,
    forecast_baseline_log_loss: object | None = 0.9,
    calibration_error: object | None = 0.05,
    forecast_metric_sample_count: object | None = 10,
    calibration_bucket_count: object | None = 2,
    forecast_metrics_advisory_only: bool | None = True,
    forecast_metrics_not_for_runtime_policy: bool | None = True,
    forecast_evaluation_mode: object | None = "out_of_sample",
    forecast_split_mode: object | None = None,
    time_split_mode: object | None = None,
    train_window_end_cycle_id: object | None = None,
    evaluation_cycle_id: object | None = None,
    leakage_check_passed: object | None = True,
    leak_check_passed: object | None = True,
    semantic_ambiguity_blocked: object = False,
    semantic_ambiguity_score: object | None = 0.1,
    semantic_risk_score: object | None = 0.1,
    semantic_ambiguity_level: object = "low",
    semantic_risk_level: object = "low",
    resolution_risk_score: object | None = 0.1,
    resolution_ambiguity_level: object = "low",
    resolution_risk_label: object = "low",
) -> dict[str, object]:
    return {
        "family": family,
        "expected_value_diagnostics": _expected_value_diagnostic(
            net_ev_bps,
            advisory_only=advisory_only,
            compare_only=compare_only,
            not_for_runtime_policy=not_for_runtime_policy,
            probability_ev_available=probability_ev_available,
            economics_evidence_complete=economics_evidence_complete,
            quote_freshness_ready=quote_freshness_ready,
            forecast_quality_label=forecast_quality_label,
            forecast_brier_score=forecast_brier_score,
            forecast_baseline_brier_score=forecast_baseline_brier_score,
            forecast_log_loss=forecast_log_loss,
            forecast_baseline_log_loss=forecast_baseline_log_loss,
            calibration_error=calibration_error,
            forecast_metric_sample_count=forecast_metric_sample_count,
            calibration_bucket_count=calibration_bucket_count,
            forecast_metrics_advisory_only=forecast_metrics_advisory_only,
            forecast_metrics_not_for_runtime_policy=forecast_metrics_not_for_runtime_policy,
            forecast_evaluation_mode=forecast_evaluation_mode,
            forecast_split_mode=forecast_split_mode,
            time_split_mode=time_split_mode,
            train_window_end_cycle_id=train_window_end_cycle_id,
            evaluation_cycle_id=evaluation_cycle_id,
            leakage_check_passed=leakage_check_passed,
            leak_check_passed=leak_check_passed,
            semantic_ambiguity_blocked=semantic_ambiguity_blocked,
            semantic_ambiguity_score=semantic_ambiguity_score,
            semantic_risk_score=semantic_risk_score,
            semantic_ambiguity_level=semantic_ambiguity_level,
            semantic_risk_level=semantic_risk_level,
            resolution_risk_score=resolution_risk_score,
            resolution_ambiguity_level=resolution_ambiguity_level,
            resolution_risk_label=resolution_risk_label,
        ),
    }


def _cycle(cycle_id: int, rows: list[dict[str, object]]) -> dict[str, object]:
    return {"cycle_id": cycle_id, "candidate_evidence": rows}


def _strategy_family_contract(family: str, **overrides: object) -> dict[str, object]:
    contract: dict[str, object] = {
        "family": family,
        "family_id": f"family:{family}",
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
    contract.update(overrides)
    return contract


def _phase3_allowlist_summary(*families: str) -> dict[str, object]:
    return {
        "phase3_family_governance_rows": [
            {"family": family, "governance_label": "advisory_allowlist_review"}
            for family in families
        ],
        "phase3_strategy_family_contract_rows": [
            _strategy_family_contract(family) for family in families
        ],
    }


def _phase3_watch_summary(*families: str) -> dict[str, object]:
    return {
        "phase3_family_governance_rows": [
            {"family": family, "governance_label": "advisory_positive_watch"}
            for family in families
        ]
    }


def test_phase3_ev_governance_builds_candidate_label_with_allowlist_and_positive_thresholds() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 24.0),
                    _candidate_row("alpha", 18.0),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 12.0), _candidate_row("alpha", 8.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_family_governance_rows"][0]["ev_governance_label"] == "candidate_ev_governance"
    assert payload["phase3_ev_family_governance_rows"][0]["ev_sample_count"] == 5
    assert payload["phase3_ev_family_governance_rows"][0]["train_sample_count"] == 3
    assert payload["phase3_ev_family_governance_rows"][0]["holdout_sample_count"] == 2
    assert payload["phase3_ev_family_governance_rows"][0]["positive_after_cost_count"] == 5
    assert payload["phase3_ev_family_governance_rows"][0]["negative_after_cost_count"] == 0
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_brier_improvement_mean"] > 0.0
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_log_loss_improvement_mean"] > 0.0
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_calibration_error"] == 0.05
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_calibration_bucket_count"] == 2
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_metric_sample_count"] == 10
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_time_split_ok"] is True
    assert payload["phase3_ev_family_governance_rows"][0]["forecast_leakage_passed"] is True
    assert payload["phase3_ev_family_governance_rows"][0]["semantic_risk_score"] == 0.1
    assert payload["phase3_ev_candidate_ev_governance_families"] == ("alpha",)
    assert payload["phase3_ev_positive_ev_watch_families"] == ()
    assert payload["phase3_ev_governance_label_counts"]["candidate_ev_governance"] == 1
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["family"] == "alpha"
    assert review_row["reviewer_status"] == "ready_for_phase3_ev_review"
    assert review_row["strategy_family_contract_complete"] is True
    assert review_row["evidence_checklist"]["strategy_family_contract_complete"] is True
    assert review_row["strategy_family_contract"]["family_id"] == "family:alpha"
    assert review_row["reviewer_next_action"] == "review_candidate_ev_evidence_before_any_policy_change"
    assert review_row["evidence_checklist"] == {
        "net_ev_after_costs_positive": True,
        "economic_inputs_complete": True,
        "aggregate_lcb_positive": True,
        "holdout_ev_positive": True,
        "holdout_lcb_positive": True,
        "forecast_metrics_complete": True,
        "forecast_oos_time_split": True,
        "forecast_leakage_clear": True,
        "semantic_resolution_risk_clear": True,
        "phase3_allowlist_ready": True,
        "strategy_family_contract_complete": True,
        "advisory_only_not_runtime_policy": True,
    }
    assert review_row["blocker_groups"] == {
        "ev": [],
        "forecast_quality": [],
        "oos_leakage": [],
        "semantic_resolution": [],
        "phase3_readiness": [],
        "strategy_contract": [],
        "safety_flags": [],
        "other": [],
    }


def test_phase3_ev_governance_blocks_candidate_without_strategy_family_contract() -> None:
    summary_without_contracts = {
        "phase3_family_governance_rows": [
            {"family": "alpha", "governance_label": "advisory_allowlist_review"}
        ]
    }
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(10, [_candidate_row("alpha", 15.0), _candidate_row("alpha", 24.0), _candidate_row("alpha", 18.0)]),
            _cycle(11, [_candidate_row("alpha", 12.0), _candidate_row("alpha", 8.0)]),
        ],
        summary_without_contracts,
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["strategy_family_contract_complete"] is False
    assert "missing_strategy_family_contract" in row["ev_governance_blockers"]
    assert payload["phase3_ev_candidate_ev_governance_families"] == ()
    assert payload["phase3_ev_strategy_contract_gap_counts"]["missing_strategy_family_contract"] == 1
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_before_review"
    assert "missing_strategy_family_contract" in review_row["blocker_groups"]["strategy_contract"]
    assert review_row["evidence_checklist"]["strategy_family_contract_complete"] is False
    assert payload["phase3_ev_reviewer_evidence_gap_counts"]["strategy_family_contract_complete"] == 1


def test_phase3_ev_governance_blocks_candidate_with_incomplete_strategy_family_contract() -> None:
    incomplete_summary = _phase3_allowlist_summary("alpha")
    incomplete_summary["phase3_strategy_family_contract_rows"] = [
        _strategy_family_contract("alpha", entry_rule="", advisory_only=False)
    ]

    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(10, [_candidate_row("alpha", 15.0), _candidate_row("alpha", 24.0), _candidate_row("alpha", 18.0)]),
            _cycle(11, [_candidate_row("alpha", 12.0), _candidate_row("alpha", 8.0)]),
        ],
        incomplete_summary,
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["strategy_family_contract_complete"] is False
    assert "incomplete_strategy_family_contract" in row["ev_governance_blockers"]
    assert "strategy_family_contract_not_advisory_only" in row["ev_governance_blockers"]
    assert payload["phase3_ev_strategy_contract_gap_counts"] == {
        "incomplete_strategy_family_contract": 1,
        "strategy_family_contract_not_advisory_only": 1,
    }


def test_phase3_ev_governance_fails_closed_when_ev_diagnostics_are_invalid_or_incomplete() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", "not-a-number", advisory_only=True),
                    _candidate_row("alpha", 10.0, advisory_only=False),
                ],
            )
        ],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_rows_examined"] == 2
    assert payload["phase3_ev_rows_valid"] == 0
    assert payload["phase3_ev_rows_skipped"] == 2
    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["family"] == "alpha"
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "missing_valid_ev_evidence" in row["ev_governance_blockers"]
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)
    assert payload["phase3_ev_rows_skipped_by_reason"].get("missing_or_invalid_net_ev_bps") == 1
    assert payload["phase3_ev_rows_skipped_by_reason"].get("ev_diagnostics_not_advisory_only") == 1


def test_phase3_ev_governance_requires_explicit_true_economics_completeness() -> None:
    candidate = _candidate_row("alpha", 25.0)
    candidate["expected_value_diagnostics"].pop("economics_evidence_complete")  # type: ignore[index,union-attr]

    payload = build_phase3_ev_governance_artifacts(
        [_cycle(10, [candidate])],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_sample_count"] == 0
    assert "missing_economic_input_evidence" in row["ev_governance_blockers"]
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert "missing_economic_input_evidence" in review_row["blocker_groups"]["ev"]
    assert review_row["evidence_checklist"]["economic_inputs_complete"] is False


def test_phase3_ev_governance_blocks_rows_with_missing_economic_inputs() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 15.0, economics_evidence_complete=False)],
            )
        ],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_rows_examined"] == 1
    assert payload["phase3_ev_rows_valid"] == 0
    assert payload["phase3_ev_rows_skipped_by_reason"]["missing_economic_input_evidence"] == 1
    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "missing_economic_input_evidence" in row["ev_governance_blockers"]
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert "missing_economic_input_evidence" in review_row["blocker_groups"]["ev"]
    assert review_row["evidence_checklist"]["economic_inputs_complete"] is False
    assert payload["phase3_ev_reviewer_evidence_gap_counts"]["economic_inputs_complete"] == 1


def test_phase3_ev_governance_blocks_stale_or_missing_quote_freshness() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [_cycle(10, [_candidate_row("alpha", 15.0, quote_freshness_ready=False)])],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_rows_examined"] == 1
    assert payload["phase3_ev_rows_valid"] == 0
    assert payload["phase3_ev_rows_skipped_by_reason"]["missing_quote_freshness"] == 1
    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "missing_quote_freshness" in row["ev_governance_blockers"]


def test_phase3_ev_governance_marks_harmful_forecast_or_negative_holdout_as_negative_or_decaying() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 11.0), _candidate_row("alpha", 13.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 9.0), _candidate_row("alpha", 14.0, forecast_quality_label="forecast_harmful")]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "ev_negative_or_decaying"
    assert row["forecast_quality_label"] == "forecast_harmful"
    assert "forecast_quality_harmful" in row["ev_governance_blockers"]
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "negative_or_decaying_do_not_promote"
    assert review_row["reviewer_next_action"] == "keep_family_deprioritized_until_new_evidence"
    assert payload["phase3_ev_reviewer_blocked_family_count"] == 0
    assert payload["phase3_ev_reviewer_ready_family_count"] == 0
    assert payload["phase3_ev_reviewer_human_review_required_family_count"] == 0


def test_phase3_ev_reviewer_evidence_gap_matrix_surfaces_lcb_failures() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(10, [_candidate_row("alpha", 100.0), _candidate_row("alpha", 1.0), _candidate_row("alpha", 1.0)]),
            _cycle(11, [_candidate_row("alpha", 1.0), _candidate_row("alpha", 1.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "negative_or_decaying_do_not_promote"
    assert review_row["evidence_checklist"]["aggregate_lcb_positive"] is False
    assert payload["phase3_ev_reviewer_evidence_gap_counts"]["aggregate_lcb_positive"] == 1
    assert payload["phase3_ev_reviewer_evidence_gap_matrix"] == (
        {
            "family": "alpha",
            "reviewer_status": "negative_or_decaying_do_not_promote",
            "missing_evidence": ("aggregate_lcb_positive",),
        },
    )


def test_phase3_ev_governance_candidate_requires_forecast_metrics_time_split_and_leakage() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 18.0),
                    _candidate_row("alpha", 13.0),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 17.0), _candidate_row("alpha", 16.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "candidate_ev_governance"
    assert row["forecast_brier_improvement_mean"] > 0.0
    assert row["forecast_log_loss_improvement_mean"] > 0.0
    assert row["forecast_time_split_ok"] is True
    assert row["forecast_leakage_passed"] is True
    assert row["semantic_risk_score"] == 0.1


def test_phase3_ev_governance_missing_forecast_metrics_blocks_candidate_even_when_allowlist_and_positive_ev() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        11.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        14.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        12.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        13.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "missing_forecast_metric_evidence" in row["ev_governance_blockers"]
    assert payload["phase3_ev_candidate_ev_governance_families"] == ()
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)


def test_phase3_ev_governance_harmful_forecast_metrics_block_candidate_with_explicit_blocker() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        14.0,
                        forecast_brier_score=0.52,
                        forecast_baseline_brier_score=0.40,
                        forecast_log_loss=0.61,
                        forecast_baseline_log_loss=0.55,
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        forecast_brier_score=0.50,
                        forecast_baseline_brier_score=0.42,
                        forecast_log_loss=0.63,
                        forecast_baseline_log_loss=0.56,
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        13.0,
                        forecast_brier_score=0.49,
                        forecast_baseline_brier_score=0.45,
                        forecast_log_loss=0.64,
                        forecast_baseline_log_loss=0.60,
                    ),
                    _candidate_row(
                        "alpha",
                        12.0,
                        forecast_brier_score=0.47,
                        forecast_baseline_brier_score=0.44,
                        forecast_log_loss=0.62,
                        forecast_baseline_log_loss=0.59,
                    ),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["forecast_brier_improvement_mean"] < 0.0
    assert "forecast_metric_improvement_not_positive" in row["ev_governance_blockers"]


def test_phase3_ev_governance_requires_brier_and_log_loss_evidence() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        17.0,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        12.0,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        18.0,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["forecast_log_loss_improvement_mean"] is None
    assert "missing_forecast_metric_evidence" in row["ev_governance_blockers"]
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_before_review"
    assert review_row["reviewer_next_action"] == "repair_forecast_quality_evidence_before_ev_review"
    assert review_row["blocker_groups"]["forecast_quality"] == ["missing_forecast_metric_evidence"]
    assert review_row["evidence_checklist"]["forecast_metrics_complete"] is False


def test_phase3_ev_reviewer_queue_classifies_calibration_bucket_gap_as_forecast_quality() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, calibration_bucket_count=1),
                    _candidate_row("alpha", 16.0, calibration_bucket_count=1),
                    _candidate_row("alpha", 17.0, calibration_bucket_count=1),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 12.0, calibration_bucket_count=1),
                    _candidate_row("alpha", 18.0, calibration_bucket_count=1),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_before_review"
    assert review_row["blocker_groups"]["forecast_quality"] == ["insufficient_calibration_bucket_count"]
    assert review_row["blocker_groups"]["other"] == []
    assert review_row["evidence_checklist"]["forecast_metrics_complete"] is False


def test_phase3_ev_reviewer_queue_marks_missing_phase3_status_as_readiness_blocker() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 45.0), _candidate_row("alpha", 47.0), _candidate_row("alpha", 49.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 41.0), _candidate_row("alpha", 43.0)]),
        ],
        {},
    )

    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_phase3_readiness"
    assert review_row["reviewer_next_action"] == "repair_phase3_governance_readiness_before_ev_review"
    assert review_row["blocker_groups"]["phase3_readiness"] == ["missing_phase3_governance_status"]
    assert review_row["evidence_checklist"]["forecast_metrics_complete"] is True


@pytest.mark.parametrize(
    ("leakage_check_passed", "leak_check_passed", "expected_blocker"),
    (
        (None, None, "forecast_leakage_check_missing"),
        (False, True, "forecast_leakage_check_failed"),
    ),
)
def test_phase3_ev_governance_leakage_must_pass_to_allow_candidate(
    leakage_check_passed: bool | None,
    leak_check_passed: bool | None,
    expected_blocker: str,
) -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        leakage_check_passed=leakage_check_passed,
                        leak_check_passed=leak_check_passed,
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        leakage_check_passed=leakage_check_passed,
                        leak_check_passed=leak_check_passed,
                    ),
                    _candidate_row(
                        "alpha",
                        17.0,
                        leakage_check_passed=leakage_check_passed,
                        leak_check_passed=leak_check_passed,
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        12.0,
                        leakage_check_passed=leakage_check_passed,
                        leak_check_passed=leak_check_passed,
                    ),
                    _candidate_row(
                        "alpha",
                        18.0,
                        leakage_check_passed=leakage_check_passed,
                        leak_check_passed=leak_check_passed,
                    ),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert expected_blocker in row["ev_governance_blockers"]


def test_phase3_ev_governance_accepts_single_leakage_alias_when_true() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, leakage_check_passed=True, leak_check_passed=None),
                    _candidate_row("alpha", 16.0, leakage_check_passed=True, leak_check_passed=None),
                    _candidate_row("alpha", 17.0, leakage_check_passed=True, leak_check_passed=None),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 12.0, leakage_check_passed=True, leak_check_passed=None),
                    _candidate_row("alpha", 18.0, leakage_check_passed=True, leak_check_passed=None),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "candidate_ev_governance"
    assert row["forecast_leakage_passed"] is True


def test_phase3_ev_governance_does_not_sum_repeated_segment_sample_counts() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, forecast_metric_sample_count=2),
                    _candidate_row("alpha", 16.0, forecast_metric_sample_count=2),
                    _candidate_row("alpha", 17.0, forecast_metric_sample_count=2),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 12.0, forecast_metric_sample_count=2),
                    _candidate_row("alpha", 18.0, forecast_metric_sample_count=2),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
        min_forecast_metric_samples=5,
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["forecast_metric_sample_count"] == 2
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "insufficient_forecast_metric_samples" in row["ev_governance_blockers"]


def test_phase3_ev_governance_gates_on_weakest_forecast_metric_sample_count() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, forecast_metric_sample_count=12),
                    _candidate_row("alpha", 16.0, forecast_metric_sample_count=12),
                    _candidate_row("alpha", 17.0, forecast_metric_sample_count=4),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 12.0, forecast_metric_sample_count=12),
                    _candidate_row("alpha", 18.0, forecast_metric_sample_count=12),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
        min_forecast_metric_samples=5,
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["forecast_metric_sample_count"] == 4
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "insufficient_forecast_metric_samples" in row["ev_governance_blockers"]


def test_phase3_ev_governance_rejects_blocked_resolution_label_from_any_row() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, resolution_risk_label="low"),
                    _candidate_row("alpha", 16.0, resolution_risk_label="low"),
                    _candidate_row("alpha", 17.0, resolution_risk_label="low"),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 12.0, resolution_risk_label="blocked"),
                    _candidate_row("alpha", 18.0, resolution_risk_label="low"),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["resolution_risk_label"] == "blocked"
    assert "resolution_risk_label_blocked" in row["ev_governance_blockers"]


def test_phase3_ev_governance_missing_time_split_mode_blocks_candidate() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, forecast_evaluation_mode=None),
                    _candidate_row("alpha", 16.0, forecast_evaluation_mode=None),
                    _candidate_row("alpha", 13.0, forecast_evaluation_mode=None),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 17.0, forecast_evaluation_mode=None),
                    _candidate_row("alpha", 18.0, forecast_evaluation_mode=None),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["forecast_time_split_ok"] is False
    assert "forecast_time_split_mode_missing_or_invalid" in row["ev_governance_blockers"]


@pytest.mark.parametrize(
    ("forecast_evaluation_mode", "train_window_end_cycle_id", "evaluation_cycle_id"),
    (
        ("not_oos", None, None),
        (None, 12, 12),
    ),
)
def test_phase3_ev_governance_rejects_negated_or_non_ordered_time_split_evidence(
    forecast_evaluation_mode: object | None,
    train_window_end_cycle_id: object | None,
    evaluation_cycle_id: object | None,
) -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_evaluation_mode=forecast_evaluation_mode,
                        train_window_end_cycle_id=train_window_end_cycle_id,
                        evaluation_cycle_id=evaluation_cycle_id,
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        forecast_evaluation_mode=forecast_evaluation_mode,
                        train_window_end_cycle_id=train_window_end_cycle_id,
                        evaluation_cycle_id=evaluation_cycle_id,
                    ),
                    _candidate_row(
                        "alpha",
                        13.0,
                        forecast_evaluation_mode=forecast_evaluation_mode,
                        train_window_end_cycle_id=train_window_end_cycle_id,
                        evaluation_cycle_id=evaluation_cycle_id,
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        17.0,
                        forecast_evaluation_mode=forecast_evaluation_mode,
                        train_window_end_cycle_id=train_window_end_cycle_id,
                        evaluation_cycle_id=evaluation_cycle_id,
                    ),
                    _candidate_row(
                        "alpha",
                        18.0,
                        forecast_evaluation_mode=forecast_evaluation_mode,
                        train_window_end_cycle_id=train_window_end_cycle_id,
                        evaluation_cycle_id=evaluation_cycle_id,
                    ),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["forecast_time_split_ok"] is False
    assert "forecast_time_split_mode_missing_or_invalid" in row["ev_governance_blockers"]


def test_phase3_ev_governance_semantic_and_resolution_risk_can_veto_candidate() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, semantic_risk_score=0.8),
                    _candidate_row("alpha", 16.0, semantic_risk_score=0.8),
                    _candidate_row("alpha", 13.0, semantic_risk_score=0.8),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 14.0, semantic_risk_score=0.8),
                    _candidate_row("alpha", 17.0, semantic_risk_score=0.8),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "semantic_risk_score_exceeds_threshold" in row["ev_governance_blockers"]


def test_phase3_ev_governance_semantic_risk_level_can_veto_candidate() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, semantic_risk_level="low"),
                    _candidate_row("alpha", 16.0, semantic_risk_level="low"),
                    _candidate_row("alpha", 13.0, semantic_risk_level="low"),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 14.0, semantic_risk_level="blocked"),
                    _candidate_row("alpha", 17.0, semantic_risk_level="low"),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["semantic_risk_level"] == "blocked"
    assert "semantic_risk_level_blocked" in row["ev_governance_blockers"]


def test_phase3_ev_governance_string_boolean_semantic_block_vetoes_candidate() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, semantic_ambiguity_blocked="true"),
                    _candidate_row("alpha", 16.0, semantic_ambiguity_blocked="false"),
                    _candidate_row("alpha", 13.0, semantic_ambiguity_blocked="false"),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 14.0, semantic_ambiguity_blocked="false"),
                    _candidate_row("alpha", 17.0, semantic_ambiguity_blocked="false"),
                ],
            ),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert row["semantic_ambiguity_blocked"] is True
    assert "semantic_ambiguity_blocked" in row["ev_governance_blockers"]


def test_phase3_ev_governance_allows_positive_ev_watch_without_allowlist_even_with_missing_metrics() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                    _candidate_row(
                        "alpha",
                        13.0,
                        forecast_brier_score=None,
                        forecast_baseline_brier_score=None,
                        forecast_log_loss=None,
                        forecast_baseline_log_loss=None,
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 17.0, forecast_brier_score=None, forecast_baseline_brier_score=None),
                    _candidate_row("alpha", 18.0, forecast_brier_score=None, forecast_baseline_brier_score=None),
                ],
            ),
        ],
        _phase3_watch_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "positive_ev_watch"
    assert row["ev_governance_blockers"] == ()
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "watch_collect_more_evidence"
    assert review_row["evidence_checklist"]["forecast_metrics_complete"] is False
    assert payload["phase3_ev_reviewer_blocked_family_count"] == 0
    assert payload["phase3_ev_reviewer_ready_family_count"] == 0
    assert payload["phase3_ev_reviewer_human_review_required_family_count"] == 0


def test_phase3_ev_reviewer_queue_surfaces_semantic_risk_for_positive_watch() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0, semantic_ambiguity_blocked=True),
                    _candidate_row("alpha", 16.0, semantic_ambiguity_blocked=True),
                    _candidate_row("alpha", 13.0, semantic_ambiguity_blocked=True),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row("alpha", 17.0, semantic_ambiguity_blocked=True),
                    _candidate_row("alpha", 18.0, semantic_ambiguity_blocked=True),
                ],
            ),
        ],
        _phase3_watch_summary("alpha"),
    )

    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_semantic_resolution_risk"
    assert review_row["blocker_groups"]["semantic_resolution"] == ["semantic_resolution_risk_not_clear"]
    assert review_row["evidence_checklist"]["semantic_resolution_risk_clear"] is False


def test_phase3_ev_reviewer_queue_surfaces_safety_and_oos_risk_for_positive_watch() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row(
                        "alpha",
                        13.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        17.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row(
                        "alpha",
                        18.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                ],
            ),
        ],
        _phase3_watch_summary("alpha"),
    )

    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_safety_flags"
    assert review_row["blocker_groups"]["safety_flags"] == ["forecast_metrics_not_advisory_only"]
    assert review_row["blocker_groups"]["oos_leakage"] == ["forecast_time_split_mode_missing_or_invalid"]
    assert review_row["evidence_checklist"]["advisory_only_not_runtime_policy"] is False
    assert review_row["evidence_checklist"]["forecast_oos_time_split"] is False


def test_phase3_ev_governance_watch_or_insufficient_when_not_allowlist() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 14.0), _candidate_row("alpha", 18.0), _candidate_row("alpha", 10.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 13.0), _candidate_row("alpha", 16.0)]),
        ],
        _phase3_watch_summary("alpha"),
        min_total_samples=4,
    )
    watch_row = payload["phase3_ev_family_governance_rows"][0]
    assert watch_row["ev_governance_label"] == "positive_ev_watch"
    assert payload["phase3_ev_positive_ev_watch_families"] == ("alpha",)

    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 14.0), _candidate_row("alpha", 18.0), _candidate_row("alpha", 10.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 13.0), _candidate_row("alpha", 16.0)]),
        ],
        None,
        min_total_samples=4,
    )
    insufficient_row = payload["phase3_ev_family_governance_rows"][0]
    assert insufficient_row["ev_governance_label"] == "insufficient_ev_evidence"
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)


def test_phase3_ev_governance_old_one_cycle_evidence_is_insufficient() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 12.0),
                    _candidate_row("alpha", 13.0),
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 17.0),
                    _candidate_row("alpha", 18.0),
                ],
            )
        ],
        _phase3_allowlist_summary("alpha"),
        min_total_samples=5,
    )

    row = payload["phase3_ev_family_governance_rows"][0]
    assert row["train_sample_count"] == 0
    assert row["holdout_sample_count"] == 0
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)


def test_phase3_ev_reviewer_queue_builds_blocker_and_action_rollups() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row(
                        "alpha",
                        16.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row(
                        "alpha",
                        13.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row("beta", 18.0, semantic_ambiguity_blocked=True),
                    _candidate_row("beta", 19.0, semantic_ambiguity_blocked=True),
                    _candidate_row("beta", 17.0, semantic_ambiguity_blocked=True),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        17.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row(
                        "alpha",
                        18.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="not_oos",
                    ),
                    _candidate_row("beta", 18.0, semantic_ambiguity_blocked=True),
                    _candidate_row("beta", 19.0, semantic_ambiguity_blocked=True),
                ],
            ),
        ],
        _phase3_watch_summary("alpha", "beta"),
    )

    assert payload["phase3_ev_reviewer_blocker_group_counts"] == {
        "ev": 0,
        "forecast_quality": 0,
        "oos_leakage": 1,
        "semantic_resolution": 1,
        "phase3_readiness": 0,
        "strategy_contract": 0,
        "safety_flags": 1,
        "other": 0,
    }
    assert payload["phase3_ev_reviewer_next_action_counts"] == {
        "resolve_semantic_resolution_risk_before_ev_review": 1,
        "restore_advisory_not_runtime_policy_flags_before_review": 1,
    }
    assert payload["phase3_ev_reviewer_top_blockers"][:3] == (
        {"blocker": "forecast_metrics_not_advisory_only", "group": "safety_flags", "family_count": 1},
        {"blocker": "semantic_resolution_risk_not_clear", "group": "semantic_resolution", "family_count": 1},
        {
            "blocker": "forecast_time_split_mode_missing_or_invalid",
            "group": "oos_leakage",
            "family_count": 1,
        },
    )


def test_phase3_ev_reviewer_queue_emits_fail_closed_evidence_gap_matrix() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row(
                        "alpha",
                        15.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="no_holdout",
                    ),
                    _candidate_row("beta", 16.0, semantic_ambiguity_blocked=True),
                ],
            ),
            _cycle(
                11,
                [
                    _candidate_row(
                        "alpha",
                        17.0,
                        forecast_metrics_advisory_only=False,
                        forecast_evaluation_mode=None,
                        forecast_split_mode="no_holdout",
                    ),
                    _candidate_row("beta", 18.0, semantic_ambiguity_blocked=True),
                ],
            ),
        ],
        _phase3_watch_summary("alpha", "beta"),
        min_total_samples=2,
        min_holdout_samples=1,
    )

    assert payload["phase3_ev_review_scope"] == {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "human_review_required_before_policy_change": True,
        "promotion_authorized": False,
        "live_execution_authorized": False,
        "clob_submission_authorized": False,
        "clob_cancellation_authorized": False,
    }
    assert payload["phase3_ev_reviewer_evidence_gap_counts"] == {
        "net_ev_after_costs_positive": 0,
        "economic_inputs_complete": 0,
        "aggregate_lcb_positive": 0,
        "holdout_ev_positive": 0,
        "holdout_lcb_positive": 2,
        "forecast_metrics_complete": 1,
        "forecast_oos_time_split": 1,
        "forecast_leakage_clear": 0,
        "semantic_resolution_risk_clear": 1,
        "phase3_allowlist_ready": 2,
        "strategy_family_contract_complete": 0,
        "advisory_only_not_runtime_policy": 1,
    }
    assert payload["phase3_ev_reviewer_ready_family_count"] == 0
    assert payload["phase3_ev_reviewer_blocked_family_count"] == 2
    assert payload["phase3_ev_reviewer_human_review_required_family_count"] == 0
    assert payload["phase3_ev_reviewer_evidence_gap_matrix"] == (
        {
            "family": "alpha",
            "reviewer_status": "blocked_safety_flags",
            "missing_evidence": (
                "holdout_lcb_positive",
                "forecast_metrics_complete",
                "forecast_oos_time_split",
                "phase3_allowlist_ready",
                "advisory_only_not_runtime_policy",
            ),
        },
        {
            "family": "beta",
            "reviewer_status": "blocked_semantic_resolution_risk",
            "missing_evidence": (
                "holdout_lcb_positive",
                "semantic_resolution_risk_clear",
                "phase3_allowlist_ready",
            ),
        },
    )


def test_phase3_ev_reviewer_evidence_gap_matrix_fails_closed_for_skipped_only_family() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            {
                "cycle_id": 10,
                "candidate_evidence": [
                    {
                        "family": "alpha",
                        "expected_value_diagnostics": {
                            "advisory_only": False,
                            "compare_only": True,
                            "not_for_runtime_policy": True,
                            "probability_ev_available": True,
                            "net_ev_bps": 15.0,
                            "positive_after_cost": True,
                        },
                    }
                ],
            }
        ],
        _phase3_allowlist_summary("alpha"),
        min_total_samples=1,
        min_holdout_samples=0,
    )

    assert payload["phase3_ev_rows_skipped_by_reason"] == {"ev_diagnostics_not_advisory_only": 1}
    assert payload["phase3_ev_reviewer_evidence_gap_counts"] == {
        "net_ev_after_costs_positive": 1,
        "economic_inputs_complete": 1,
        "aggregate_lcb_positive": 1,
        "holdout_ev_positive": 1,
        "holdout_lcb_positive": 1,
        "forecast_metrics_complete": 1,
        "forecast_oos_time_split": 1,
        "forecast_leakage_clear": 1,
        "semantic_resolution_risk_clear": 1,
        "phase3_allowlist_ready": 1,
        "strategy_family_contract_complete": 1,
        "advisory_only_not_runtime_policy": 1,
    }
    assert payload["phase3_ev_reviewer_evidence_gap_matrix"] == (
        {
            "family": "alpha",
            "reviewer_status": "blocked_safety_flags",
            "missing_evidence": (
                "net_ev_after_costs_positive",
                "economic_inputs_complete",
                "aggregate_lcb_positive",
                "holdout_ev_positive",
                "holdout_lcb_positive",
                "forecast_metrics_complete",
                "forecast_oos_time_split",
                "forecast_leakage_clear",
                "semantic_resolution_risk_clear",
                "phase3_allowlist_ready",
                "strategy_family_contract_complete",
                "advisory_only_not_runtime_policy",
            ),
        },
    )


def test_phase3_ev_reviewer_queue_blocks_mixed_valid_and_skipped_safety_flags() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 10.0),
                    _candidate_row("alpha", 11.0),
                    _candidate_row("alpha", 12.0, advisory_only=False),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 12.0), _candidate_row("alpha", 13.0), _candidate_row("alpha", 14.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_rows_skipped_by_reason"] == {"ev_diagnostics_not_advisory_only": 1}
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_safety_flags"
    assert review_row["blocker_groups"]["safety_flags"] == ["ev_diagnostics_not_advisory_only"]
    assert payload["phase3_ev_candidate_ev_governance_families"] == ()
    assert payload["phase3_ev_governance_label_counts"]["candidate_ev_governance"] == 0
    assert payload["phase3_ev_reviewer_ready_family_count"] == 0
    assert payload["phase3_ev_reviewer_blocked_family_count"] == 1
    assert payload["phase3_ev_reviewer_evidence_gap_counts"]["advisory_only_not_runtime_policy"] == 1
    assert payload["phase3_ev_reviewer_evidence_gap_matrix"] == (
        {
            "family": "alpha",
            "reviewer_status": "blocked_safety_flags",
            "missing_evidence": ("advisory_only_not_runtime_policy",),
        },
    )


def test_phase3_ev_reviewer_queue_prioritizes_safety_flags_over_negative_status() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 100.0),
                    _candidate_row("alpha", 1.0),
                    _candidate_row("alpha", 1.0, advisory_only=False),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 1.0), _candidate_row("alpha", 1.0), _candidate_row("alpha", 1.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [family_row] = payload["phase3_ev_family_governance_rows"]
    assert family_row["ev_governance_label"] == "ev_negative_or_decaying"
    [review_row] = payload["phase3_ev_reviewer_decision_rows"]
    assert review_row["reviewer_status"] == "blocked_safety_flags"
    assert review_row["reviewer_next_action"] == "restore_advisory_not_runtime_policy_flags_before_review"
    assert payload["phase3_ev_reviewer_blocked_family_count"] == 1
    assert payload["phase3_ev_reviewer_ready_family_count"] == 0


def test_phase3_ev_governance_payload_keys_are_ev_phase3_prefixed() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 24.0),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 15.0), _candidate_row("alpha", 17.0), _candidate_row("alpha", 14.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
        min_total_samples=3,
        min_holdout_samples=2,
    )

    assert all(
        key.startswith("phase3_ev_") or key.startswith("phase3_ev_governance_")
        for key in payload
    )
    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_governance_not_for_runtime_policy"] is True
