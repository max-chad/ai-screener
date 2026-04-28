from __future__ import annotations

import json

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
) -> dict[str, object]:
    means = markout_mean_by_horizon or {"30m": markout_30m, "2h": markout_2h}
    counts = markout_count_by_horizon or {horizon: evidence_count for horizon in means}
    return {
        "segment_id": segment_id,
        "profitability_label": label,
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
    }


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
    assert "Subsegment drilldown:" in markdown
    assert "price:mid_30_70" in markdown
    assert "candidate_distribution_only" in markdown
