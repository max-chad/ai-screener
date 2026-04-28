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
    gate_failures: list[str] | None = None,
) -> dict[str, object]:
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
        "markout_observed_count_by_horizon": {"30m": evidence_count, "2h": evidence_count},
        "markout_mean_bps_by_horizon": {"30m": markout_30m, "2h": markout_2h},
    }


def _artifact(cycle_id: int, segments: list[dict[str, object]]) -> dict[str, object]:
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
