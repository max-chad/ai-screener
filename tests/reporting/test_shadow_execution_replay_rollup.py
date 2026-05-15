from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from src.reporting.shadow_execution_replay_rollup import (
    build_shadow_execution_replay_rollup,
    rollup_shadow_execution_replay_artifacts,
)
from src.validation.shadow_execution_replay import (
    ShadowExecutionReplayArtifact,
    ShadowExecutionReplayRow,
    build_shadow_execution_replay_artifact,
    load_shadow_execution_replay_artifacts,
)


def _replay_row(
    *,
    cycle_id: int,
    family: str,
    fill_ratio: float,
    requested_notional: float = 12.0,
    executable_notional: float | None = None,
    markout_eligible: bool = True,
    fee_bps: float = 5.0,
    spread_slippage_bps: float = 1.0,
    capacity_notional: float = 100.0,
) -> ShadowExecutionReplayRow:
    executable = requested_notional * fill_ratio if executable_notional is None else executable_notional
    return ShadowExecutionReplayRow(
        execution_replay_version=1,
        advisory_only=True,
        not_for_runtime_policy=True,
        legacy_advisory=False,
        cycle_id=cycle_id,
        candidate_key=f"cand-{cycle_id}",
        case_id="case",
        market_id="mkt",
        token_id="tok",
        family=family,
        trade_side="buy",
        source_event_type="observation",
        source_observation_status="observed",
        order_identity=f"shadow-replay:case-{cycle_id}",
        run_id="test-run",
        quote_timestamp=100.0,
        receive_timestamp=101.0,
        bid_levels_used=(),
        ask_levels_used=((0.5, executable / 0.5),) if executable > 0.0 else (),
        intended_notional=requested_notional,
        fee_source="explicit_fee_bps",
        capacity_source="ask_book_levels",
        adverse_selection_source="quote_timestamp_vs_receive_timestamp",
        requested_notional=requested_notional,
        executable_notional=executable,
        unfilled_notional=requested_notional - executable,
        fill_ratio=fill_ratio,
        average_fill_price=0.5,
        levels_consumed=1,
        capacity_notional=capacity_notional,
        fee_bps=fee_bps,
        fee_notional=requested_notional * fee_bps / 10000,
        spread_slippage_bps=spread_slippage_bps,
        quote_age_seconds=1.0,
        status="full",
        reasons=(),
        fill_qualified=True,
        markout_eligible=markout_eligible,
    )


def _artifact(cycle_id: int, rows: list[ShadowExecutionReplayRow]) -> dict[str, object]:
    return build_shadow_execution_replay_artifact(cycle_id, rows)


def _write(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _load_replay_artifacts(path: Path) -> tuple[ShadowExecutionReplayArtifact, ...]:
    return load_shadow_execution_replay_artifacts(path)


def _resolved_payload(
    cycle_id: int,
    *,
    family: str,
    net_pnl: float,
    fill_ratio: float = 1.0,
    markout_bps: float = 12.0,
    capacity_notional: float = 100.0,
) -> dict[str, object]:
    payload = _artifact(
        cycle_id,
        [
            _replay_row(
                cycle_id=cycle_id,
                family=family,
                fill_ratio=fill_ratio,
                capacity_notional=capacity_notional,
            )
        ],
    )
    row = payload["rows"][0]
    row["net_markout_after_entry_cost_bps_by_horizon"] = {"5m": markout_bps}
    row["observed_markout_bps_by_horizon"] = {"5m": markout_bps + 6.0}
    row["markout_status_by_horizon"] = {"5m": "observed"}
    row["observed_markout_horizon_count"] = 1
    row["resolution_status"] = "resolved"
    row["resolution_price"] = 1.0 if net_pnl > 0 else 0.0
    row["resolved_win_loss"] = "win" if net_pnl > 0 else "loss"
    row["net_resolution_pnl"] = net_pnl
    row["gross_resolution_pnl"] = net_pnl + 0.05
    row["outcome_source"] = "fixture-outcome-feed"
    row["outcome_checked_ts"] = 1000.0 + cycle_id
    return payload


def _run_cli(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[2]
    return subprocess.run(
        [
            sys.executable,
            str(repo_root / "src/reporting/shadow_execution_replay_rollup.py"),
            str(tmp_path),
            *args,
        ],
        cwd=repo_root,
        check=True,
        text=True,
        capture_output=True,
    )


def test_rollup_emits_survival_labels_by_family_category_and_source(tmp_path: Path) -> None:
    positive_payload = _resolved_payload(20, family="forecast", net_pnl=1.5, markout_bps=8.0)
    positive_payload["rows"][0]["market_category"] = "politics"
    positive_payload["rows"][0]["source"] = "polymarket_shadow"
    negative_payload = _resolved_payload(21, family="forecast", net_pnl=-0.25, markout_bps=-3.0)
    negative_payload["rows"][0]["market_category"] = "politics"
    negative_payload["rows"][0]["source"] = "polymarket_shadow"
    fill_payload = _artifact(
        22,
        [_replay_row(cycle_id=22, family="cross_venue", fill_ratio=1.0, requested_notional=10.0)],
    )
    fill_payload["rows"][0]["market_category"] = "crypto"
    fill_payload["rows"][0]["source"] = "hyperliquid_parity"
    missing_payload = _artifact(
        23,
        [
            _replay_row(
                cycle_id=23,
                family="cross_venue",
                fill_ratio=0.0,
                requested_notional=10.0,
                markout_eligible=False,
            )
        ],
    )
    missing_payload["rows"][0]["source_observation_status"] = "pending"
    missing_payload["rows"][0]["market_category"] = "crypto"
    missing_payload["rows"][0]["source"] = "hyperliquid_parity"

    for cycle_id, payload in {
        20: positive_payload,
        21: negative_payload,
        22: fill_payload,
        23: missing_payload,
    }.items():
        _write(tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json", payload)

    payload = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()

    assert payload["survival_label_counts"] == {
        "blocked_missing_evidence": 1,
        "blocked_negative_after_cost": 1,
        "book_walk_fill_qualified": 1,
        "closeout_positive": 1,
    }
    assert payload["survival_label_advisory_only"] is True
    assert payload["survival_label_not_for_runtime_policy"] is True
    assert payload["survival_blocker_counts"] == {
        "missing_observed_quote_or_replay_evidence": 1,
        "negative_after_cost_evidence": 1,
    }
    assert payload["survival_blocker_advisory_only"] is True
    assert payload["survival_blocker_not_for_runtime_policy"] is True
    assert payload["survival_funnel_counts"] == {
        "raw_candidate_rows": 4,
        "observed_quote_or_replay_evidence": 3,
        "quote_checked": 3,
        "book_walk_fill_qualified": 3,
        "markout_observed": 2,
        "positive_markout_after_cost": 1,
        "closeout_resolved_after_markout": 2,
        "positive_closeout_after_markout": 1,
    }
    assert payload["survival_funnel_rates"] == {
        "observed_quote_or_replay_evidence_rate": 0.75,
        "quote_checked_rate": 1.0,
        "book_walk_fill_qualified_rate": 1.0,
        "markout_observed_rate": 0.666667,
        "positive_markout_after_cost_rate": 0.5,
        "closeout_resolved_after_markout_rate": 1.0,
        "positive_closeout_after_markout_rate": 0.5,
    }
    assert payload["survival_stage_skip_blocker_counts"] == {}
    assert payload["survival_funnel_advisory_only"] is True
    assert payload["survival_funnel_not_for_runtime_policy"] is True
    assert payload["survival_label_rollups"] == [
        {
            "family": "cross_venue",
            "category": "crypto",
            "source": "hyperliquid_parity",
            "row_count": 2,
            "label_counts": {
                "blocked_missing_evidence": 1,
                "book_walk_fill_qualified": 1,
            },
            "blocker_counts": {"missing_observed_quote_or_replay_evidence": 1},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
        {
            "family": "forecast",
            "category": "politics",
            "source": "polymarket_shadow",
            "row_count": 2,
            "label_counts": {
                "blocked_negative_after_cost": 1,
                "closeout_positive": 1,
            },
            "blocker_counts": {"negative_after_cost_evidence": 1},
            "advisory_only": True,
            "not_for_runtime_policy": True,
        },
    ]


def test_rollup_survival_funnel_blocks_closeout_stage_skips(tmp_path: Path) -> None:
    raw_positive_payload = _artifact(
        24,
        [_replay_row(cycle_id=24, family="forecast", fill_ratio=1.0, requested_notional=10.0)],
    )
    raw_positive_payload["rows"][0]["resolution_status"] = "resolved"
    raw_positive_payload["rows"][0]["resolution_price"] = 1.0
    raw_positive_payload["rows"][0]["resolved_win_loss"] = "win"
    raw_positive_payload["rows"][0]["net_resolution_pnl"] = 1.5
    raw_positive_payload["rows"][0]["gross_resolution_pnl"] = 1.55
    raw_positive_payload["rows"][0]["outcome_source"] = "fixture-outcome-feed"
    raw_positive_payload["rows"][0]["outcome_checked_ts"] = 1024.0
    _write(tmp_path / "shadow-execution-replay-cycle-24.json", raw_positive_payload)

    payload = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()

    assert payload["survival_label_counts"] == {"closeout_positive": 1}
    assert payload["survival_funnel_counts"] == {
        "raw_candidate_rows": 1,
        "observed_quote_or_replay_evidence": 1,
        "quote_checked": 1,
        "book_walk_fill_qualified": 1,
        "markout_observed": 0,
        "positive_markout_after_cost": 0,
        "closeout_resolved_after_markout": 0,
        "positive_closeout_after_markout": 0,
    }
    assert payload["survival_stage_skip_blocker_counts"] == {
        "closeout_without_markout_evidence": 1,
        "positive_closeout_without_markout_evidence": 1,
    }


def test_rollup_survival_funnel_blocks_stale_markout_closeout_stage_skips(tmp_path: Path) -> None:
    stale_markout_payload = _artifact(
        25,
        [_replay_row(cycle_id=25, family="forecast", fill_ratio=1.0, requested_notional=10.0)],
    )
    row = stale_markout_payload["rows"][0]
    row["markout_status_by_horizon"] = {"5m": "stale"}
    row["observed_markout_bps_by_horizon"] = {}
    row["net_markout_after_entry_cost_bps_by_horizon"] = {}
    row["observed_markout_horizon_count"] = 0
    row["resolution_status"] = "resolved"
    row["resolution_price"] = 1.0
    row["resolved_win_loss"] = "win"
    row["net_resolution_pnl"] = 1.5
    row["gross_resolution_pnl"] = 1.55
    row["outcome_source"] = "fixture-outcome-feed"
    row["outcome_checked_ts"] = 1025.0
    _write(tmp_path / "shadow-execution-replay-cycle-25.json", stale_markout_payload)

    payload = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()

    assert payload["survival_funnel_counts"]["markout_observed"] == 0
    assert payload["survival_funnel_counts"]["positive_closeout_after_markout"] == 0
    assert payload["survival_stage_skip_blocker_counts"] == {
        "closeout_without_markout_evidence": 1,
        "positive_closeout_without_markout_evidence": 1,
    }


def test_shadow_execution_replay_rollup_markdown_renders_survival_labels(tmp_path: Path) -> None:
    payload = _resolved_payload(24, family="forecast", net_pnl=1.0, markout_bps=5.0)
    payload["rows"][0]["market_category"] = "politics"
    payload["rows"][0]["source"] = "polymarket_shadow"
    _write(tmp_path / "shadow-execution-replay-cycle-24.json", payload)

    result = _run_cli(tmp_path, "--format", "markdown")

    assert "## Survival labels" in result.stdout
    assert "- closeout_positive: `1`" in result.stdout
    assert "forecast / politics / polymarket_shadow labels=closeout_positive:1 rows=1" in result.stdout


def test_rollup_classifies_stable_family_quality(tmp_path: Path) -> None:
    _write(
        tmp_path / "shadow-execution-replay-cycle-10.json",
        _artifact(10, [_replay_row(cycle_id=10, family="fam-a", fill_ratio=1.0, requested_notional=10.0)]),
    )
    _write(
        tmp_path / "shadow-execution-replay-cycle-11.json",
        _artifact(11, [_replay_row(cycle_id=11, family="fam-a", fill_ratio=1.0, requested_notional=20.0)]),
    )

    rollup = build_shadow_execution_replay_rollup(_load_replay_artifacts(tmp_path))

    [family] = rollup.to_dict()["family_rollups"]
    assert family["family"] == "fam-a"
    assert family["execution_quality_label"] == "stable_positive"
    assert family["train_cycle_ids"] == [10]
    assert family["holdout_cycle_ids"] == [11]
    assert family["mean_fill_ratio"] == 1.0
    assert family["train_mean_fill_ratio"] == 1.0
    assert family["holdout_mean_fill_ratio"] == 1.0
    assert family["requested_notional"] == 30.0
    assert family["markout_eligible_rate"] == 1.0
    assert rollup.to_dict()["family_label_counts"]["stable_positive"] == 1


def test_rollup_classifies_unstable_positive_family_quality(tmp_path: Path) -> None:
    _write(
        tmp_path / "shadow-execution-replay-cycle-20.json",
        _artifact(20, [_replay_row(cycle_id=20, family="fam-a", fill_ratio=1.0)]),
    )
    _write(
        tmp_path / "shadow-execution-replay-cycle-21.json",
        _artifact(21, [_replay_row(cycle_id=21, family="fam-a", fill_ratio=0.45)]),
    )

    rollup = build_shadow_execution_replay_rollup(_load_replay_artifacts(tmp_path))

    [family] = rollup.to_dict()["family_rollups"]
    assert family["execution_quality_label"] == "unstable_positive"
    assert family["holdout_mean_fill_ratio"] > 0.0


def test_rollup_classifies_insufficient_evidence_family(tmp_path: Path) -> None:
    _write(
        tmp_path / "shadow-execution-replay-cycle-30.json",
        _artifact(30, [_replay_row(cycle_id=30, family="fam-a", fill_ratio=1.0)]),
    )

    rollup = build_shadow_execution_replay_rollup(_load_replay_artifacts(tmp_path))

    [family] = rollup.to_dict()["family_rollups"]
    assert family["execution_quality_label"] == "insufficient_window_evidence"
    assert family["train_row_count"] == 0
    assert family["holdout_row_count"] == 0
    assert rollup.to_dict()["insufficient_family_count"] == 1


def test_rollup_skips_invalid_rows_and_tracks_row_counters(tmp_path: Path) -> None:
    base = _artifact(40, [_replay_row(cycle_id=40, family="fam-a", fill_ratio=0.8)])
    rows = list(base["rows"])
    rows.append("bad-row")
    bad_row = dict(rows[0])
    bad_row["fill_ratio"] = "not-a-number"
    rows.append(bad_row)
    base["rows"] = rows
    base["row_count"] = len(rows)
    _write(tmp_path / "shadow-execution-replay-cycle-40.json", base)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    payload = rollup.to_dict()

    assert payload["shadow_execution_replay_artifact_count"] == 1
    assert payload["shadow_execution_replay_artifact_loaded_row_count"] == 1
    assert payload["shadow_execution_replay_artifact_skipped_row_count"] == 2
    assert payload["family_rollups"][0]["row_count"] == 1
    assert payload["family_rollups"][0]["execution_quality_label"] == "insufficient_window_evidence"


def test_rollup_adds_advisory_paper_evidence_gate_for_stable_families(tmp_path: Path) -> None:
    for cycle_id, fill_ratio in ((60, 0.95), (61, 0.96), (62, 0.97), (63, 0.98)):
        _write(
            tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json",
            _artifact(
                cycle_id,
                [
                    _replay_row(
                        cycle_id=cycle_id,
                        family="fam-ready",
                        fill_ratio=fill_ratio,
                        requested_notional=10.0,
                        fee_bps=4.0,
                        spread_slippage_bps=8.0,
                        capacity_notional=150.0,
                    )
                ],
            ),
        )

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    payload = rollup.to_dict()

    [family] = payload["family_rollups"]
    assert family["execution_quality_label"] == "stable_positive"
    assert family["paper_evidence_label"] == "paper_candidate_watch"
    assert family["paper_evidence_blockers"] == []
    assert family["paper_evidence_advisory_only"] is True
    assert family["paper_evidence_not_for_runtime_policy"] is True
    assert family["paper_evidence_thresholds"]["min_cycle_count"] == 4
    assert payload["paper_evidence_gate_counts"] == {"paper_candidate_watch": 1}
    assert payload["paper_candidate_watch_family_count"] == 1
    assert payload["paper_evidence_gate_advisory_only"] is True
    assert payload["paper_evidence_gate_not_for_runtime_policy"] is True


def test_rollup_paper_evidence_gate_fails_closed_on_sparse_and_degraded_families(tmp_path: Path) -> None:
    _write(
        tmp_path / "shadow-execution-replay-cycle-70.json",
        _artifact(
            70,
            [
                _replay_row(
                    cycle_id=70,
                    family="fam-risky",
                    fill_ratio=1.0,
                    markout_eligible=False,
                    spread_slippage_bps=75.0,
                    capacity_notional=0.0,
                )
            ],
        ),
    )
    _write(
        tmp_path / "shadow-execution-replay-cycle-71.json",
        _artifact(
            71,
            [
                _replay_row(
                    cycle_id=71,
                    family="fam-risky",
                    fill_ratio=0.2,
                    markout_eligible=False,
                    spread_slippage_bps=75.0,
                    capacity_notional=0.0,
                )
            ],
        ),
    )

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    [family] = rollup.to_dict()["family_rollups"]

    assert family["paper_evidence_label"] == "blocked_or_insufficient"
    assert family["paper_evidence_blockers"] == [
        "min_cycle_count",
        "min_holdout_row_count",
        "execution_quality_not_stable_positive",
        "mean_fill_ratio_below_floor",
        "markout_eligible_rate_below_floor",
        "capacity_p10_below_floor",
        "spread_slippage_above_ceiling",
    ]


def test_rollup_paper_evidence_gate_blocks_all_families_when_rows_were_skipped(tmp_path: Path) -> None:
    base = _artifact(80, [_replay_row(cycle_id=80, family="fam-a", fill_ratio=1.0)])
    bad_row = dict(base["rows"][0])
    bad_row["fill_ratio"] = "not-a-number"
    base["rows"] = [*base["rows"], bad_row]
    base["row_count"] = 2
    _write(tmp_path / "shadow-execution-replay-cycle-80.json", base)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    [family] = rollup.to_dict()["family_rollups"]

    assert family["paper_evidence_label"] == "blocked_or_insufficient"
    assert "artifact_skipped_rows_present" in family["paper_evidence_blockers"]
    assert rollup.to_dict()["paper_evidence_gate_counts"] == {"blocked_or_insufficient": 1}


def test_rollup_summarizes_cost_adjusted_markout_proxy_by_family(tmp_path: Path) -> None:
    rows = []
    for cycle_id, net_5m, net_2h in ((90, 7.0, -1.0), (91, 11.0, 3.0)):
        payload = _artifact(
            cycle_id,
            [_replay_row(cycle_id=cycle_id, family="fam-markout", fill_ratio=1.0, fee_bps=2.0)],
        )
        payload["rows"][0]["observed_markout_bps_by_horizon"] = {"5m": net_5m + 2.0, "2h": net_2h + 2.0}
        payload["rows"][0]["net_markout_after_entry_cost_bps_by_horizon"] = {"5m": net_5m, "2h": net_2h}
        payload["rows"][0]["markout_status_by_horizon"] = {"5m": "observed", "2h": "observed"}
        payload["rows"][0]["observed_markout_horizon_count"] = 2
        rows.append(payload)
        _write(tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json", payload)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    [family] = rollup.to_dict()["family_rollups"]

    assert family["observed_markout_count_by_horizon"] == {"2h": 2, "5m": 2}
    assert family["mean_net_markout_after_entry_cost_bps_by_horizon"] == {"2h": 1.0, "5m": 9.0}
    assert family["best_net_markout_after_entry_cost_bps"] == 9.0
    assert family["best_net_markout_horizon"] == "5m"
    assert rollup.to_dict()["cost_adjusted_markout_family_count"] == 1
    assert rollup.to_dict()["cost_adjusted_markout_advisory_only"] is True
    assert rollup.to_dict()["cost_adjusted_markout_not_for_runtime_policy"] is True


def test_rollup_ignores_unobserved_cost_adjusted_markout_proxy(tmp_path: Path) -> None:
    payload = _artifact(
        92,
        [_replay_row(cycle_id=92, family="fam-stale", fill_ratio=1.0, fee_bps=2.0)],
    )
    payload["rows"][0]["observed_markout_bps_by_horizon"] = {"5m": 102.0, "2h": 52.0}
    payload["rows"][0]["net_markout_after_entry_cost_bps_by_horizon"] = {"5m": 100.0, "2h": 50.0}
    payload["rows"][0]["markout_status_by_horizon"] = {"5m": "pending", "2h": "stale"}
    payload["rows"][0]["observed_markout_horizon_count"] = 2
    _write(tmp_path / "shadow-execution-replay-cycle-92.json", payload)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    payload_dict = rollup.to_dict()

    assert payload_dict["family_rollups"] == []
    assert payload_dict["shadow_execution_replay_artifact_skipped_row_count"] == 1
    assert payload_dict["cost_adjusted_markout_family_count"] == 0


def test_rollup_summarizes_resolved_outcome_pnl_by_family(tmp_path: Path) -> None:
    for cycle_id, net_pnl, win_loss in ((93, 1.25, "win"), (94, -0.25, "loss")):
        payload = _artifact(cycle_id, [_replay_row(cycle_id=cycle_id, family="fam-resolution", fill_ratio=1.0)])
        payload["rows"][0]["resolution_status"] = "resolved"
        payload["rows"][0]["resolution_price"] = 1.0 if win_loss == "win" else 0.0
        payload["rows"][0]["resolved_win_loss"] = win_loss
        payload["rows"][0]["gross_resolution_pnl"] = net_pnl + 0.05
        payload["rows"][0]["net_resolution_pnl"] = net_pnl
        payload["rows"][0]["outcome_source"] = "fixture-outcome-feed"
        payload["rows"][0]["outcome_checked_ts"] = 1000.0 + cycle_id
        _write(tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json", payload)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    [family] = rollup.to_dict()["family_rollups"]

    assert family["resolved_outcome_sample_count"] == 2
    assert family["resolved_outcome_win_count"] == 1
    assert family["resolved_outcome_loss_count"] == 1
    assert family["total_net_resolution_pnl"] == 1.0
    assert family["mean_net_resolution_pnl"] == 0.5
    assert family["median_net_resolution_pnl"] == 0.5
    assert family["resolved_outcome_win_rate"] == 0.5
    assert family["resolved_outcome_loss_rate"] == 0.5
    assert family["max_resolution_drawdown_pnl"] == 0.25
    assert family["resolution_profitability_label"] == "positive_resolution_watch"
    assert family["resolution_profitability_advisory_only"] is True
    assert family["resolution_profitability_not_for_runtime_policy"] is True
    assert family["outcome_sources"] == ["fixture-outcome-feed"]
    assert family["resolved_outcome_advisory_only"] is True
    assert family["resolved_outcome_not_for_runtime_policy"] is True
    assert rollup.to_dict()["resolved_outcome_family_count"] == 1
    assert rollup.to_dict()["resolved_outcome_advisory_only"] is True
    assert rollup.to_dict()["resolved_outcome_not_for_runtime_policy"] is True


def test_rollup_ignores_unresolved_outcome_pnl_proxy(tmp_path: Path) -> None:
    payload = _artifact(95, [_replay_row(cycle_id=95, family="fam-unresolved", fill_ratio=1.0)])
    base_row = dict(payload["rows"][0])
    pending_row = dict(base_row)
    pending_row["resolution_status"] = "pending"
    pending_row["resolved_win_loss"] = "win"
    pending_row["gross_resolution_pnl"] = 10.0
    pending_row["net_resolution_pnl"] = 9.0
    pending_row["outcome_source"] = "fixture-outcome-feed"
    numeric_string_row = dict(base_row)
    numeric_string_row["resolution_status"] = "resolved"
    numeric_string_row["net_resolution_pnl"] = "9.0"
    missing_pnl_row = dict(base_row)
    missing_pnl_row["resolution_status"] = "resolved"
    missing_pnl_row["net_resolution_pnl"] = None
    non_observed_row = dict(base_row)
    non_observed_row["source_observation_status"] = "blocked"
    non_observed_row["resolution_status"] = "resolved"
    non_observed_row["net_resolution_pnl"] = 9.0
    payload["rows"] = [pending_row, numeric_string_row, missing_pnl_row, non_observed_row]
    payload["row_count"] = len(payload["rows"])
    _write(tmp_path / "shadow-execution-replay-cycle-95.json", payload)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    payload_dict = rollup.to_dict()

    assert payload_dict["family_rollups"] == []
    assert payload_dict["shadow_execution_replay_artifact_skipped_row_count"] == 4
    assert payload_dict["resolved_outcome_family_count"] == 0



def test_rollup_labels_negative_resolution_profitability(tmp_path: Path) -> None:
    for cycle_id, net_pnl, win_loss in ((96, -0.75, "loss"), (97, 0.25, "win"), (98, -0.50, "loss")):
        payload = _artifact(cycle_id, [_replay_row(cycle_id=cycle_id, family="fam-negative", fill_ratio=1.0)])
        payload["rows"][0]["resolution_status"] = "resolved"
        payload["rows"][0]["resolution_price"] = 1.0 if win_loss == "win" else 0.0
        payload["rows"][0]["resolved_win_loss"] = win_loss
        payload["rows"][0]["gross_resolution_pnl"] = net_pnl + 0.05
        payload["rows"][0]["net_resolution_pnl"] = net_pnl
        payload["rows"][0]["outcome_source"] = "fixture-outcome-feed"
        payload["rows"][0]["outcome_checked_ts"] = 1000.0 + cycle_id
        _write(tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json", payload)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    [family] = rollup.to_dict()["family_rollups"]

    assert family["resolved_outcome_sample_count"] == 3
    assert family["total_net_resolution_pnl"] == -1.0
    assert family["mean_net_resolution_pnl"] == -0.333333
    assert family["median_net_resolution_pnl"] == -0.5
    assert family["resolved_outcome_win_rate"] == 0.333333
    assert family["resolved_outcome_loss_rate"] == 0.666667
    assert family["max_resolution_drawdown_pnl"] == 1.0
    assert family["resolution_profitability_label"] == "negative_resolution_edge"
    assert rollup.to_dict()["resolution_profitability_label_counts"] == {"negative_resolution_edge": 1}



def test_rollup_emits_phase2_candidate_segment_scorecard_and_closeout(tmp_path: Path) -> None:
    for cycle_id in (110, 111, 112, 113):
        _write(
            tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json",
            _resolved_payload(cycle_id, family="fam-candidate", net_pnl=1.0, markout_bps=15.0),
        )

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path)
    payload = rollup.to_dict()
    [family] = payload["family_rollups"]

    assert family["segment_scorecard_label"] == "candidate_phase3_governance"
    assert family["segment_scorecard_blockers"] == []
    assert family["lower_confidence_bound_net_resolution_pnl"] == 1.0
    assert family["family_suppression_label"] == "not_suppressed_candidate_watch"
    assert family["family_suppression_reasons"] == []
    assert family["phase2_closeout_advisory_only"] is True
    assert family["phase2_closeout_not_for_runtime_policy"] is True
    assert payload["segment_scorecard_label_counts"] == {"candidate_phase3_governance": 1}
    assert payload["family_suppression_label_counts"] == {"not_suppressed_candidate_watch": 1}
    assert payload["phase2_closeout_label"] == "phase2_candidate_ready_for_phase3_governance"
    assert payload["phase2_closeout_blockers"] == []
    assert payload["phase2_closeout_advisory_only"] is True
    assert payload["phase2_closeout_not_for_runtime_policy"] is True
def test_rollup_suppresses_harmful_and_negative_families_advisory_only(tmp_path: Path) -> None:
    for cycle_id in (120, 122, 124, 126):
        _write(
            tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json",
            _resolved_payload(
                cycle_id,
                family="orderbook_imbalance_reversion",
                net_pnl=1.0,
                markout_bps=15.0,
            ),
        )
    for cycle_id, net_pnl in ((121, -1.0), (123, -1.0), (125, -1.0), (127, -1.0)):
        _write(
            tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json",
            _resolved_payload(cycle_id, family="fam-negative", net_pnl=net_pnl, markout_bps=-8.0),
        )

    payload = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()
    by_family = {row["family"]: row for row in payload["family_rollups"]}

    harmful = by_family["orderbook_imbalance_reversion"]
    assert harmful["segment_scorecard_label"] == "candidate_phase3_governance"
    assert harmful["family_suppression_label"] == "suppressed_by_default_pending_clean_replay"
    assert harmful["family_suppression_reasons"] == ["known_broad_sink_family_requires_explicit_rehabilitation"]
    assert harmful["family_suppression_advisory_only"] is True
    assert harmful["family_suppression_not_for_runtime_policy"] is True

    negative = by_family["fam-negative"]
    assert negative["segment_scorecard_label"] == "blocked_or_insufficient_segment_evidence"
    assert "lower_confidence_bound_below_zero" in negative["segment_scorecard_blockers"]
    assert negative["family_suppression_label"] == "suppress_negative_edge"
    assert negative["family_suppression_reasons"] == ["negative_resolution_profitability"]

    assert payload["family_suppression_label_counts"] == {
        "suppress_negative_edge": 1,
        "suppressed_by_default_pending_clean_replay": 1,
    }
    assert payload["phase2_closeout_label"] == "phase2_closeout_blocked"
    assert "suppressed_families_present" in payload["phase2_closeout_blockers"]


def test_rollup_phase2_closeout_blocks_malformed_row_counters(tmp_path: Path) -> None:
    for cycle_id in (130, 131, 132, 133):
        payload = _resolved_payload(cycle_id, family="fam-counter", net_pnl=1.0, markout_bps=15.0)
        if cycle_id == 133:
            payload["row_count"] = 99
        _write(tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json", payload)

    payload = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()
    [family] = payload["family_rollups"]

    assert family["segment_scorecard_label"] == "candidate_phase3_governance"
    assert payload["shadow_execution_replay_artifact_declared_row_count"] == 102
    assert payload["shadow_execution_replay_artifact_loaded_row_count"] == 4
    assert payload["shadow_execution_replay_artifact_skipped_row_count"] == 0
    assert payload["shadow_execution_replay_artifact_row_counter_mismatch"] is True
    assert payload["evidence_complete"] is False
    assert payload["phase2_closeout_label"] == "phase2_closeout_blocked"
    assert payload["phase2_closeout_blockers"] == ["artifact_row_counter_mismatch"]


def test_rollup_cli_is_deterministic_and_read_only(tmp_path: Path) -> None:
    _write(
        tmp_path / "shadow-execution-replay-cycle-50.json",
        _artifact(50, [_replay_row(cycle_id=50, family="fam-a", fill_ratio=0.75)]),
    )
    _write(
        tmp_path / "shadow-execution-replay-cycle-51.json",
        _artifact(51, [_replay_row(cycle_id=51, family="fam-a", fill_ratio=0.90)]),
    )
    before_50 = (tmp_path / "shadow-execution-replay-cycle-50.json").read_text(encoding="utf-8")

    first = _run_cli(tmp_path, "--latest-n", "2")
    second = _run_cli(tmp_path, "--latest-n", "2")

    after_50 = (tmp_path / "shadow-execution-replay-cycle-50.json").read_text(encoding="utf-8")
    assert after_50 == before_50
    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout

    payload = json.loads(first.stdout)
    assert payload == rollup_shadow_execution_replay_artifacts(tmp_path, latest_n=2).to_dict()
    assert payload["cycle_ids"] == [50, 51]


def test_rollup_emits_required_opportunity_lifecycle_statuses(tmp_path: Path) -> None:
    payloads: dict[int, dict[str, object]] = {}

    entry_blocked = _artifact(80, [_replay_row(cycle_id=80, family="life", fill_ratio=0.0, requested_notional=10.0)])
    entry_blocked["rows"][0]["fill_qualified"] = False
    payloads[80] = entry_blocked

    evaporated = _artifact(81, [_replay_row(cycle_id=81, family="life", fill_ratio=1.0, requested_notional=10.0)])
    evaporated["rows"][0]["net_markout_after_entry_cost_bps_by_horizon"] = {"5m": -2.0}
    evaporated["rows"][0]["markout_status_by_horizon"] = {"5m": "observed"}
    evaporated["rows"][0]["observed_markout_bps_by_horizon"] = {"5m": -2.0}
    evaporated["rows"][0]["observed_markout_horizon_count"] = 1
    payloads[81] = evaporated

    survived = _artifact(82, [_replay_row(cycle_id=82, family="life", fill_ratio=1.0, requested_notional=10.0)])
    survived["rows"][0]["net_markout_after_entry_cost_bps_by_horizon"] = {"5m": 3.0}
    survived["rows"][0]["markout_status_by_horizon"] = {"5m": "observed"}
    survived["rows"][0]["observed_markout_bps_by_horizon"] = {"5m": 3.0}
    survived["rows"][0]["observed_markout_horizon_count"] = 1
    payloads[82] = survived

    closeout_available = _artifact(83, [_replay_row(cycle_id=83, family="life", fill_ratio=1.0, requested_notional=10.0)])
    closeout_available["rows"][0]["closeout_status"] = "available"
    closeout_available["rows"][0]["estimated_closeout_pnl_after_fees"] = 0.15
    payloads[83] = closeout_available

    closeout_unavailable = _artifact(84, [_replay_row(cycle_id=84, family="life", fill_ratio=1.0, requested_notional=10.0)])
    closeout_unavailable["rows"][0]["net_markout_after_entry_cost_bps_by_horizon"] = {"5m": 4.0}
    closeout_unavailable["rows"][0]["markout_status_by_horizon"] = {"5m": "observed"}
    closeout_unavailable["rows"][0]["observed_markout_bps_by_horizon"] = {"5m": 4.0}
    closeout_unavailable["rows"][0]["observed_markout_horizon_count"] = 1
    closeout_unavailable["rows"][0]["closeout_status"] = "unavailable"
    payloads[84] = closeout_unavailable

    payloads[85] = _resolved_payload(85, family="life", net_pnl=0.2, markout_bps=6.0)
    payloads[86] = _resolved_payload(86, family="life", net_pnl=-0.2, markout_bps=6.0)

    for cycle_id, payload in payloads.items():
        _write(tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json", payload)

    payload = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()

    assert payload["opportunity_lifecycle_status_counts"] == {
        "entry_not_executable": 1,
        "entry_executable_but_ev_evaporated": 1,
        "survived_to_markout": 1,
        "closeout_available": 1,
        "closeout_unavailable": 1,
        "resolved_positive_after_cost": 1,
        "resolved_nonpositive_after_cost": 1,
    }
    assert payload["opportunity_lifecycle_monetizable_after_closeout_or_resolution_count"] == 2
    assert payload["opportunity_lifecycle_monetizable_requires_positive_closeout_or_resolution_pnl"] is True
    assert payload["opportunity_lifecycle_advisory_only"] is True
    assert payload["opportunity_lifecycle_not_for_runtime_policy"] is True
    assert set(payload["opportunity_lifecycle_required_statuses"]) == set(payload["opportunity_lifecycle_status_counts"])
    assert payload["opportunity_lifecycle_blocker_counts"] == {
        "closeout_unavailable": 1,
        "entry_executable_but_ev_evaporated": 1,
        "entry_not_executable": 1,
        "resolved_nonpositive_after_cost": 1,
    }


def test_lifecycle_available_closeout_without_positive_pnl_is_not_monetizable(tmp_path: Path) -> None:
    payload = _artifact(90, [_replay_row(cycle_id=90, family="life", fill_ratio=1.0, requested_notional=10.0)])
    payload["rows"][0]["closeout_status"] = "available"
    _write(tmp_path / "shadow-execution-replay-cycle-90.json", payload)

    rollup = rollup_shadow_execution_replay_artifacts(tmp_path).to_dict()

    assert rollup["opportunity_lifecycle_status_counts"] == {"closeout_unavailable": 1}
    assert rollup["opportunity_lifecycle_monetizable_after_closeout_or_resolution_count"] == 0
    assert rollup["opportunity_lifecycle_blocker_counts"] == {"closeout_unavailable": 1}
