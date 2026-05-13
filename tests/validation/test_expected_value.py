from __future__ import annotations


def test_buy_side_probability_ev_subtracts_fee_and_half_spread() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "model_probability": "0.55",
            "taker_base_fee": "20",
            "spread_bps": "10",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
        },
        fallback_fee_bps=4.0,
    )

    assert diagnostic["version"] == 1
    assert diagnostic["advisory_only"] is True
    assert diagnostic["probability_ev_available"] is True
    assert diagnostic["status"] == "available"
    assert diagnostic["side"] == "buy"
    assert diagnostic["price"] == 0.4
    assert diagnostic["price_source"] == "reference_price"
    assert diagnostic["probability"] == 0.55
    assert diagnostic["probability_source"] == "model_probability"
    assert diagnostic["fee_bps"] == 12.0
    assert diagnostic["fee_cost_bps"] == 4.8
    assert diagnostic["spread_cost_bps"] == 5.0
    assert diagnostic["spread_cost_probability_bps"] == 2.0
    assert diagnostic["execution_cost_bps"] == 6.8
    assert diagnostic["adverse_selection_bps"] == 0.0
    assert diagnostic["adverse_selection_cost_bps"] == 0.0
    assert diagnostic["total_probability_cost_bps"] == 6.8
    assert diagnostic["break_even_probability"] == 0.40068
    assert diagnostic["probability_margin_bps"] == 1493.2
    assert diagnostic["gross_edge_bps"] == 1500.0
    assert diagnostic["net_ev_bps"] == 1493.2
    assert diagnostic["net_ev_per_share"] == 0.14932
    assert diagnostic["positive_after_cost"] is True


def test_sell_side_probability_ev_uses_price_minus_probability() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "sell",
            "reference_price": "0.70",
            "predicted_probability": "0.55",
            "taker_base_fee": "10",
            "spread_bps": "20",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
        },
        fallback_fee_bps=0.0,
    )

    assert diagnostic["probability_ev_available"] is True
    assert diagnostic["side"] == "sell"
    assert diagnostic["probability_source"] == "predicted_probability"
    assert diagnostic["gross_edge_bps"] == 1500.0
    assert diagnostic["fee_bps"] == 3.0
    assert diagnostic["fee_cost_bps"] == 2.1
    assert diagnostic["spread_cost_bps"] == 10.0
    assert diagnostic["spread_cost_probability_bps"] == 7.0
    assert diagnostic["execution_cost_bps"] == 9.1
    assert diagnostic["total_probability_cost_bps"] == 9.1
    assert diagnostic["break_even_probability"] == 0.69909
    assert diagnostic["probability_margin_bps"] == 1490.9
    assert diagnostic["net_ev_bps"] == 1490.9
    assert diagnostic["positive_after_cost"] is True


def test_adverse_selection_allowance_raises_break_even_and_reduces_net_ev() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.50",
            "model_probability": "0.505",
            "taker_base_fee": "0",
            "spread_bps": "10",
            "adverse_selection_bps": "20",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
        },
        fallback_fee_bps=0.0,
    )

    assert diagnostic["probability_ev_available"] is True
    assert diagnostic["spread_cost_probability_bps"] == 2.5
    assert diagnostic["adverse_selection_bps"] == 20.0
    assert diagnostic["adverse_selection_cost_bps"] == 10.0
    assert diagnostic["adverse_selection_source"] == "adverse_selection_bps"
    assert diagnostic["total_probability_cost_bps"] == 12.5
    assert diagnostic["break_even_probability"] == 0.50125
    assert diagnostic["gross_edge_bps"] == 50.0
    assert diagnostic["probability_margin_bps"] == 37.5
    assert diagnostic["net_ev_bps"] == 37.5
    assert diagnostic["positive_after_cost"] is True
    assert diagnostic["not_for_runtime_policy"] is True


def test_missing_economic_inputs_block_probability_ev_instead_of_becoming_zero_cost() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "model_probability": "0.55",
        },
        fallback_fee_bps=4.0,
    )

    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["status"] == "unavailable"
    assert diagnostic["economics_evidence_complete"] is False
    assert diagnostic["economic_input_blockers"] == (
        "missing_fee_model",
        "missing_spread_cost",
        "missing_adverse_selection_cost",
        "missing_capacity",
        "missing_quote_freshness",
    )
    assert diagnostic["unavailable_reasons"] == [
        "missing_fee_model",
        "missing_spread_cost",
        "missing_adverse_selection_cost",
        "missing_capacity",
        "missing_quote_freshness",
    ]
    assert diagnostic["net_ev_bps"] is None
    assert diagnostic["positive_after_cost"] is None


def test_missing_quote_freshness_blocks_positive_after_cost_ev() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "model_probability": "0.55",
            "taker_base_fee": "0",
            "spread_bps": "2",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
        },
        fallback_fee_bps=0.0,
    )

    assert diagnostic["economics_evidence_complete"] is False
    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["economic_input_blockers"] == ("missing_quote_freshness",)
    assert diagnostic["quote_freshness_ready"] is False
    assert diagnostic["quote_freshness_source"] == "missing"
    assert diagnostic["net_ev_bps"] is None
    assert diagnostic["positive_after_cost"] is None


def test_invalid_quote_age_blocks_even_when_freshness_flag_is_true() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "model_probability": "0.55",
            "taker_base_fee": "0",
            "spread_bps": "2",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
            "quote_age_seconds": "-1",
        },
        fallback_fee_bps=0.0,
    )

    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["economic_input_blockers"] == ("invalid_quote_freshness",)
    assert diagnostic["quote_freshness_ready"] is False
    assert diagnostic["quote_freshness_source"] == "quote_age_seconds"
    assert diagnostic["net_ev_bps"] is None


def test_missing_probability_is_unavailable_without_using_confidence_or_signal_strength() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "confidence": "0.99",
            "signal_strength": "0.99",
            "probability": "0.99",
            "taker_base_fee": "0",
        },
        fallback_fee_bps=4.0,
    )

    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["status"] == "unavailable"
    assert "missing_probability" in diagnostic["unavailable_reasons"]
    assert diagnostic["probability"] is None
    assert diagnostic["probability_source"] == "missing"
    assert diagnostic["net_ev_bps"] is None
    assert diagnostic["positive_after_cost"] is None


def test_degenerate_probability_placeholders_do_not_beat_trusted_advisory_probability() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic, build_expected_value_input_diagnostic

    candidate = {
        "trade_side": "buy",
        "reference_price": "0.40",
        "model_probability": "1.0",
        "predicted_probability": "0.0",
        "forecast_probability": "0.62",
        "advisory_forecast_probability": "0.57",
        "taker_base_fee": "0",
        "spread_bps": "2",
        "adverse_selection_bps": "0",
        "capacity_notional": "100",
        "quote_freshness_ready": True,
    }

    diagnostic = build_expected_value_diagnostic(candidate, fallback_fee_bps=0.0)
    input_diagnostic = build_expected_value_input_diagnostic(candidate)

    assert diagnostic["probability_ev_available"] is True
    assert diagnostic["probability"] == 0.57
    assert diagnostic["probability_source"] == "advisory_forecast_probability"
    assert diagnostic["probability_source_precedence"] == [
        "advisory_forecast_probability",
        "hybrid_probability",
        "forecast_probability",
        "model_probability",
        "predicted_probability",
    ]
    assert diagnostic["ignored_probability_placeholder_fields"] == ["model_probability", "predicted_probability"]
    assert input_diagnostic["probability_available"] is True
    assert input_diagnostic["probability_source"] == "advisory_forecast_probability"
    assert input_diagnostic["ignored_probability_placeholder_fields"] == ["model_probability", "predicted_probability"]


def test_all_degenerate_probability_placeholders_are_missing_probability_not_ev() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic, build_expected_value_input_diagnostic

    candidate = {
        "trade_side": "buy",
        "reference_price": "0.40",
        "model_probability": "1.0",
        "forecast_probability": "0.0",
        "taker_base_fee": "0",
        "spread_bps": "2",
        "adverse_selection_bps": "0",
        "capacity_notional": "100",
        "quote_freshness_ready": True,
    }

    diagnostic = build_expected_value_diagnostic(candidate, fallback_fee_bps=0.0)
    input_diagnostic = build_expected_value_input_diagnostic(candidate)

    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["status"] == "unavailable"
    assert diagnostic["probability"] is None
    assert diagnostic["probability_source"] == "missing"
    assert diagnostic["unavailable_reasons"] == ["missing_probability"]
    assert diagnostic["ignored_probability_placeholder_fields"] == ["forecast_probability", "model_probability"]
    assert input_diagnostic["probability_available"] is False
    assert input_diagnostic["probability_source"] == "missing"


def test_boolean_probability_is_invalid_not_numeric_certainty() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "model_probability": True,
            "taker_base_fee": "0",
        },
        fallback_fee_bps=4.0,
    )

    assert diagnostic["probability_ev_available"] is False
    assert diagnostic["status"] == "unavailable"
    assert "invalid_probability" in diagnostic["unavailable_reasons"]
    assert diagnostic["probability"] is None
    assert diagnostic["net_ev_bps"] is None


def test_structural_edge_is_labeled_separately_from_probability_ev() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.44",
            "structural_pair_executable_edge_bps": "23.5",
            "structural_pair_viability_status": "viable",
        },
        fallback_fee_bps=4.0,
    )

    assert diagnostic["probability_ev_available"] is False
    assert "missing_probability" in diagnostic["unavailable_reasons"]
    assert diagnostic["structural_edge_available"] is True
    assert diagnostic["structural_executable_edge_bps"] == 23.5
    assert diagnostic["structural_edge_source"] == "structural_pair_executable_edge_bps"
    assert diagnostic["structural_edge_label"] == "structural_executable_edge_not_probability_ev"


def test_expected_value_diagnostic_preserves_advisory_phase3_ev_governance_evidence() -> None:
    from src.validation.expected_value import build_expected_value_diagnostic

    diagnostic = build_expected_value_diagnostic(
        {
            "trade_side": "buy",
            "reference_price": "0.40",
            "model_probability": "0.55",
            "forecast_brier_score": 0.32,
            "taker_base_fee": "10",
            "spread_bps": "10",
            "adverse_selection_bps": "0",
            "capacity_notional": "100",
            "quote_freshness_ready": True,
            "forecast_baseline_brier_score": 0.41,
            "forecast_log_loss": 0.62,
            "forecast_baseline_log_loss": 0.75,
            "calibration_error": 0.04,
            "forecast_metric_sample_count": 17,
            "calibration_bucket_count": 3,
            "forecast_metrics_advisory_only": True,
            "forecast_metrics_not_for_runtime_policy": True,
            "forecast_evaluation_mode": "out_of_sample",
            "leakage_check_passed": True,
            "semantic_ambiguity_level": "low",
            "semantic_risk_level": "low",
            "resolution_risk_label": "low",
        },
        fallback_fee_bps=4.0,
    )

    assert diagnostic["forecast_brier_score"] == 0.32
    assert diagnostic["forecast_baseline_brier_score"] == 0.41
    assert diagnostic["forecast_log_loss"] == 0.62
    assert diagnostic["forecast_baseline_log_loss"] == 0.75
    assert diagnostic["forecast_metric_sample_count"] == 17
    assert diagnostic["calibration_bucket_count"] == 3
    assert diagnostic["forecast_metrics_advisory_only"] is True
    assert diagnostic["forecast_metrics_not_for_runtime_policy"] is True
    assert diagnostic["forecast_evaluation_mode"] == "out_of_sample"
    assert diagnostic["leakage_check_passed"] is True
    assert diagnostic["semantic_ambiguity_level"] == "low"
    assert diagnostic["semantic_risk_level"] == "low"
    assert diagnostic["resolution_risk_label"] == "low"


def test_candidate_summary_counts_available_unavailable_and_structural_rows() -> None:
    from src.validation.expected_value import summarize_expected_value_diagnostics

    rows = [
        {
            "candidate_key": "a",
            "hypothesis_id": "h-a",
            "family": "spread",
            "market_category": "politics",
            "source_type": "official",
            "market_id": "m-a",
            "expected_value_diagnostics": {
                "status": "available",
                "advisory_only": True,
                "compare_only": True,
                "not_for_runtime_policy": True,
                "probability_ev_available": True,
                "probability_source": "model_probability",
                "economics_evidence_complete": True,
                "economic_input_blockers": [],
                "quote_freshness_ready": True,
                "net_ev_bps": 12.5,
                "positive_after_cost": True,
                "structural_edge_available": False,
            },
        },
        {
            "candidate_key": "b",
            "hypothesis_id": "h-b",
            "family": "structural",
            "market_category": "sports",
            "source_type": "community",
            "market_id": "m-b",
            "expected_value_diagnostics": {
                "status": "unavailable",
                "probability_ev_available": False,
                "unavailable_reasons": ["missing_probability"],
                "probability_source": "missing",
                "net_ev_bps": None,
                "positive_after_cost": None,
                "structural_edge_available": True,
                "structural_executable_edge_bps": 42.0,
            },
        },
    ]

    summary = summarize_expected_value_diagnostics(rows)

    assert summary["expected_value_diagnostics_version"] == 1
    assert summary["expected_value_diagnostics_advisory_only"] is True
    assert summary["expected_value_candidates_total"] == 2
    assert summary["expected_value_probability_ev_available"] == 1
    assert summary["expected_value_probability_ev_unavailable"] == 1
    assert summary["expected_value_unavailable_reason_counts"] == {"missing_probability": 1}
    assert summary["expected_value_economic_blocker_counts_by_family"] == {"structural": {"missing_probability": 1}}
    assert summary["expected_value_economic_blocker_counts_by_category"] == {"sports": {"missing_probability": 1}}
    assert summary["expected_value_economic_blocker_counts_by_source_type"] == {"community": {"missing_probability": 1}}
    assert summary["expected_value_probability_source_counts"] == {"model_probability": 1}
    assert summary["expected_value_positive_after_cost_candidates"] == 1
    assert summary["expected_value_negative_after_cost_candidates"] == 0
    assert summary["expected_value_zero_after_cost_candidates"] == 0
    assert summary["expected_value_structural_edge_candidates"] == 1
    assert summary["expected_value_top_positive_candidates"] == [
        {
            "candidate_key": "a",
            "hypothesis_id": "h-a",
            "family": "spread",
            "market_id": "m-a",
            "net_ev_bps": 12.5,
        }
    ]


def test_candidate_summary_does_not_trust_stale_available_ev_or_arbitrary_source_fallback() -> None:
    from src.validation.expected_value import summarize_expected_value_diagnostics

    summary = summarize_expected_value_diagnostics(
        [
            {
                "candidate_key": "stale",
                "family": "spread",
                "source": "runtime/private/path",
                "expected_value_diagnostics": {
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "status": "available",
                    "probability_ev_available": True,
                    "economics_evidence_complete": True,
                    "economic_input_blockers": [],
                    "quote_freshness_ready": False,
                    "net_ev_bps": 50.0,
                    "positive_after_cost": True,
                },
            }
        ]
    )

    assert summary["expected_value_probability_ev_available"] == 0
    assert summary["expected_value_probability_ev_unavailable"] == 1
    assert summary["expected_value_positive_after_cost_candidates"] == 0
    assert summary["expected_value_unavailable_reason_counts"] == {"missing_quote_freshness": 1}
    assert summary["expected_value_economic_blocker_counts_by_source_type"] == {
        "missing": {"missing_quote_freshness": 1}
    }


def test_ev_counterfactual_and_phase4_do_not_trust_incomplete_positive_ev() -> None:
    from src.validation.expected_value import build_ev_counterfactual_summary, build_phase4_ev_promotion_diagnostics

    rows = [
        {
            "family": "spread",
            "decision": "monitor",
            "expected_value_diagnostics": {
                "advisory_only": True,
                "compare_only": True,
                "not_for_runtime_policy": True,
                "probability_ev_available": True,
                "economics_evidence_complete": True,
                "economic_input_blockers": [],
                "quote_freshness_ready": False,
                "net_ev_bps": 50.0,
                "positive_after_cost": True,
            },
        }
    ]

    counterfactual = build_ev_counterfactual_summary(rows)
    phase4 = build_phase4_ev_promotion_diagnostics(rows)

    assert counterfactual["ev_counterfactual_ev_positive_candidates"] == 0
    assert counterfactual["ev_counterfactual_ev_positive_not_promoted_count"] == 0
    assert phase4["phase4_ev_trusted_ev_row_count"] == 0
    assert phase4["phase4_ev_untrusted_or_missing_row_count"] == 1
    assert phase4["phase4_ev_blocker_counts"] == {"missing_quote_freshness": 1}


def test_summary_and_counterfactual_do_not_trust_unsafe_ev_scope_flags() -> None:
    from src.validation.expected_value import build_ev_counterfactual_summary, summarize_expected_value_diagnostics

    rows = [
        {
            "family": "spread",
            "decision": "monitor",
            "expected_value_diagnostics": {
                "advisory_only": True,
                "compare_only": False,
                "not_for_runtime_policy": True,
                "probability_ev_available": True,
                "economics_evidence_complete": True,
                "economic_input_blockers": [],
                "quote_freshness_ready": True,
                "net_ev_bps": 50.0,
                "positive_after_cost": True,
            },
        }
    ]

    summary = summarize_expected_value_diagnostics(rows)
    counterfactual = build_ev_counterfactual_summary(rows)

    assert summary["expected_value_probability_ev_available"] == 0
    assert summary["expected_value_positive_after_cost_candidates"] == 0
    assert summary["expected_value_unavailable_reason_counts"] == {"unsafe_expected_value_scope_flags": 1}
    assert counterfactual["ev_counterfactual_ev_positive_candidates"] == 0


def test_ev_counterfactual_does_not_count_zero_ev_as_negative_promote() -> None:
    from src.validation.expected_value import build_ev_counterfactual_summary

    summary = build_ev_counterfactual_summary(
        [
            {
                "decision": "promote",
                "family": "spread",
                "expected_value_diagnostics": {
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "probability_ev_available": True,
                    "economics_evidence_complete": True,
                    "economic_input_blockers": [],
                    "quote_freshness_ready": True,
                    "net_ev_bps": 0.0,
                },
            }
        ]
    )

    assert summary["ev_counterfactual_current_promotes"] == 1
    assert summary["ev_counterfactual_ev_positive_candidates"] == 0
    assert summary["ev_counterfactual_overlap_count"] == 0
    assert summary["ev_counterfactual_current_promoted_ev_negative_count"] == 0
    assert summary["ev_counterfactual_ev_positive_not_promoted_count"] == 0


def test_phase4_ev_promotion_diagnostics_compare_only_blocks_unsafe_or_missing_ev() -> None:
    from src.validation.expected_value import build_phase4_ev_promotion_diagnostics

    summary = build_phase4_ev_promotion_diagnostics(
        [
            {
                "family": "alpha",
                "decision": "promote",
                "expected_value_diagnostics": {
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "probability_ev_available": True,
                    "economics_evidence_complete": True,
                    "economic_input_blockers": [],
                    "quote_freshness_ready": True,
                    "net_ev_bps": -12.5,
                },
            },
            {
                "family": "beta",
                "decision": "monitor",
                "expected_value_diagnostics": {
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "probability_ev_available": True,
                    "economics_evidence_complete": True,
                    "economic_input_blockers": [],
                    "quote_freshness_ready": True,
                    "net_ev_bps": 20.0,
                },
            },
            {
                "family": "unsafe",
                "decision": "promote",
                "expected_value_diagnostics": {
                    "advisory_only": False,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "probability_ev_available": True,
                    "net_ev_bps": 999.0,
                },
            },
            {"family": "missing", "decision": "monitor"},
        ]
    )

    assert summary["phase4_ev_compare_only_advisory_only"] is True
    assert summary["phase4_ev_not_for_runtime_policy"] is True
    assert summary["phase4_ev_status"] == "phase4_compare_only_evidence_blocked"
    assert summary["phase4_ev_current_promotes"] == 2
    assert summary["phase4_ev_trusted_ev_row_count"] == 2
    assert summary["phase4_ev_untrusted_or_missing_row_count"] == 2
    assert summary["phase4_ev_current_promoted_ev_negative_count"] == 1
    assert summary["phase4_ev_positive_not_promoted_count"] == 1
    assert summary["phase4_ev_mismatch_count"] == 2
    assert summary["phase4_ev_positive_family_counts"] == {"beta": 1}
    assert summary["phase4_ev_blocker_counts"] == {
        "missing_expected_value_diagnostics": 1,
        "unsafe_expected_value_scope_flags": 1,
    }
    assert summary["phase4_ev_promotion_policy_changed"] is False
    assert summary["phase4_ev_live_execution_authorized"] is False
    assert summary["phase4_ev_clob_submission_authorized"] is False
    assert summary["phase4_ev_clob_cancellation_authorized"] is False


def test_phase4_ev_promotion_diagnostics_blocks_alignment_when_any_ev_evidence_is_untrusted() -> None:
    from src.validation.expected_value import build_phase4_ev_promotion_diagnostics

    summary = build_phase4_ev_promotion_diagnostics(
        [
            {
                "family": "trusted_positive",
                "decision": "promote",
                "expected_value_diagnostics": {
                    "advisory_only": True,
                    "compare_only": True,
                    "not_for_runtime_policy": True,
                    "probability_ev_available": True,
                    "economics_evidence_complete": True,
                    "economic_input_blockers": [],
                    "quote_freshness_ready": True,
                    "net_ev_bps": 10.0,
                },
            },
            {"family": "promoted_missing_ev", "decision": "promote"},
        ]
    )

    assert summary["phase4_ev_mismatch_count"] == 0
    assert summary["phase4_ev_untrusted_or_missing_row_count"] == 1
    assert summary["phase4_ev_blocker_counts"] == {"missing_expected_value_diagnostics": 1}
    assert summary["phase4_ev_status"] == "phase4_compare_only_evidence_blocked"
    assert summary["phase4_ev_next_action"] == "repair_expected_value_evidence_before_alignment_review"
    assert summary["phase4_ev_promotion_policy_changed"] is False


def test_phase4_ev_promotion_diagnostics_requires_literal_ev_safety_booleans() -> None:
    from src.validation.expected_value import build_phase4_ev_promotion_diagnostics

    summary = build_phase4_ev_promotion_diagnostics(
        [
            {
                "family": "serialized_true",
                "decision": "promote",
                "expected_value_diagnostics": {
                    "advisory_only": "true",
                    "compare_only": "true",
                    "not_for_runtime_policy": "true",
                    "probability_ev_available": "true",
                    "net_ev_bps": 10.0,
                },
            }
        ]
    )

    assert summary["phase4_ev_trusted_ev_row_count"] == 0
    assert summary["phase4_ev_untrusted_or_missing_row_count"] == 1
    assert summary["phase4_ev_blocker_counts"] == {"unsafe_expected_value_scope_flags": 1}
    assert summary["phase4_ev_status"] == "phase4_compare_only_no_trusted_ev_evidence"
    assert summary["phase4_ev_promotion_policy_changed"] is False
