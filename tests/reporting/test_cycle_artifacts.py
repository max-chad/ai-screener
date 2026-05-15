from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.reporting.cycle_artifacts import (
    build_cycle_artifact_rollup,
    load_canary_evidence_manifests,
    load_cycle_artifacts,
    rollup_cycle_artifacts,
)


SLICE_1_TO_3_REQUIRED_FIELDS = [
    "scanned_hypotheses",
    "promoted",
    "monitored",
    "rejected",
    "discovery_markets_primary_count",
    "discovery_markets_event_count",
    "discovery_discovered_total",
    "discovery_usable_bundle_total",
    "discovery_drop_reason_counts",
    "scan_family_counts",
    "scan_source_counts",
    "discovery_usable_bundle_target",
    "discovery_candidate_budget",
    "discovery_candidate_rows_seen",
    "discovery_duplicate_market_count",
    "discovery_book_probe_attempts",
    "discovery_usable_bundle_shortfall",
    "discovery_budget_exhausted",
    "discovery_exhaustion_reason_counts",
    "runtime_shadow_promotion_block_reason_counts",
    "shadow_counterfactual_current_promotes",
    "shadow_counterfactual_no_global_gate_promotes",
    "shadow_counterfactual_recovered_promotions",
    "shadow_counterfactual_recovered_family_counts",
    "shadow_counterfactual_still_blocked_reason_counts",
]


def _write_artifact(path: Path, payload: dict[str, object]) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def _complete_artifact(cycle_id: int, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "cycle_id": cycle_id,
        "scanned_hypotheses": 0,
        "promoted": 0,
        "monitored": 0,
        "rejected": 0,
        "discovery_markets_primary_count": 0,
        "discovery_markets_event_count": 0,
        "discovery_discovered_total": 0,
        "discovery_usable_bundle_total": 0,
        "discovery_drop_reason_counts": {},
        "scan_family_counts": {},
        "scan_source_counts": {},
        "discovery_usable_bundle_target": 0,
        "discovery_candidate_budget": 0,
        "discovery_candidate_rows_seen": 0,
        "discovery_duplicate_market_count": 0,
        "discovery_book_probe_attempts": 0,
        "discovery_usable_bundle_shortfall": 0,
        "discovery_budget_exhausted": False,
        "discovery_exhaustion_reason_counts": {},
        "runtime_shadow_promotion_block_reason_counts": {},
        "shadow_counterfactual_current_promotes": 0,
        "shadow_counterfactual_no_global_gate_promotes": 0,
        "shadow_counterfactual_recovered_promotions": 0,
        "shadow_counterfactual_recovered_family_counts": {},
        "shadow_counterfactual_still_blocked_reason_counts": {},
        "ev_counterfactual_current_promotes": 0,
        "ev_counterfactual_ev_positive_candidates": 0,
        "ev_counterfactual_overlap_count": 0,
        "ev_counterfactual_current_promoted_ev_negative_count": 0,
        "ev_counterfactual_ev_positive_not_promoted_count": 0,
        "ev_counterfactual_family_counts": {},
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
    }
    payload.update(overrides)
    if "candidate_evidence" in payload:
        candidate_evidence = payload.get("candidate_evidence")
        candidate_evidence_count = len(candidate_evidence) if isinstance(candidate_evidence, list) else 0
        payload.setdefault("candidate_evidence_version", 1)
        payload.setdefault("candidate_evidence_available", bool(candidate_evidence))
        payload.setdefault("candidate_evidence_count", candidate_evidence_count)
        payload.setdefault("candidate_evidence_truncated", False)
    return payload


def _stable_candidate_key(
    *,
    family: str,
    market_id: str,
    token_id: str,
    trade_side: str,
    hypothesis_id: str,
) -> str:
    return (
        f"v1|family={family}"
        f"|market_id={market_id}"
        f"|token_id={token_id}"
        f"|trade_side={trade_side}"
        f"|hypothesis_id={hypothesis_id}"
    )


def _candidate_evidence_row(
    *,
    family: str,
    market_id: str,
    hypothesis_id: str,
    token_id: str = "tok",
    trade_side: str = "buy",
    source_type: str = "markets",
    decision: str = "reject",
    validation_decision: str | None = None,
    governance_decision: str | None = None,
    degradation_reasons: list[str] | None = None,
    promotion_block_reasons: list[str] | None = None,
    validation_overlay_reasons: list[str] | None = None,
    shadow_promotion_eligible: bool = True,
    candidate_key_stable: bool = True,
) -> dict[str, object]:
    return {
        "candidate_key": _stable_candidate_key(
            family=family,
            market_id=market_id,
            token_id=token_id,
            trade_side=trade_side,
            hypothesis_id=hypothesis_id,
        ),
        "candidate_key_stable": candidate_key_stable,
        "hypothesis_id": hypothesis_id,
        "market_id": market_id,
        "token_id": token_id,
        "family": family,
        "trade_side": trade_side,
        "source_type": source_type,
        "decision": decision,
        "validation_decision": validation_decision or decision,
        "governance_decision": governance_decision or decision,
        "degradation_reasons": degradation_reasons or [],
        "promotion_block_reasons": promotion_block_reasons or [],
        "validation_overlay_reasons": validation_overlay_reasons or [],
        "shadow_promotion_eligible": shadow_promotion_eligible,
    }


def _candidate_evidence_artifact(
    cycle_id: int,
    rows: list[dict[str, object]],
    **overrides: object,
) -> dict[str, object]:
    promoted = sum(1 for row in rows if row.get("decision") == "promote")
    monitored = sum(1 for row in rows if row.get("decision") == "monitor")
    rejected = sum(1 for row in rows if row.get("decision") == "reject")
    count = len(rows)
    return _complete_artifact(
        cycle_id,
        discovery_candidate_rows_seen=count,
        discovery_usable_bundle_total=count,
        scanned_hypotheses=count,
        proposed=count,
        decisions=count,
        decision_traces=count,
        journal_entries=count,
        promoted=promoted,
        monitored=monitored,
        rejected=rejected,
        candidate_evidence=rows,
        **overrides,
    )


def _run_cycle_artifact_cli(
    repo_root: Path,
    artifacts_dir: Path,
    *args: str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(repo_root / "src/reporting/cycle_artifacts.py"),
            str(artifacts_dir),
            *args,
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=check,
    )


def _write_completion_marker(artifacts_dir: Path, cycle_id: int, *, artifact_name: str | None = None) -> None:
    artifact_name = artifact_name or f"cycle-{cycle_id}.json"
    artifact_bytes = (artifacts_dir / artifact_name).read_bytes()
    _write_artifact(
        artifacts_dir / f"cycle-{cycle_id}.complete.json",
        {
            "schema_version": 1,
            "marker_schema": "cycle_completion_marker_v1",
            "cycle_id": cycle_id,
            "cycle_complete": True,
            "cycle_artifact_path": artifact_name,
            "cycle_artifact_sha256": hashlib.sha256(artifact_bytes).hexdigest(),
            "cycle_artifact_bytes": len(artifact_bytes),
        },
    )


def test_rollup_skips_incomplete_cycle_artifacts_with_completion_markers(tmp_path: Path) -> None:
    complete_payload = _complete_artifact(
        1,
        cycle_complete=True,
        cycle_completion_marker_path="cycle-1.complete.json",
        cycle_completion_marker_schema="cycle_completion_marker_v1",
    )
    _write_artifact(tmp_path / "cycle-1.json", complete_payload)
    _write_completion_marker(tmp_path, 1)
    _write_artifact(tmp_path / "cycle-2.json", _complete_artifact(2, cycle_complete=False))
    _write_artifact(
        tmp_path / "cycle-3.json",
        _complete_artifact(
            3,
            cycle_complete=True,
            cycle_completion_marker_path="cycle-3.complete.json",
            cycle_completion_marker_schema="cycle_completion_marker_v1",
        ),
    )

    artifacts = load_cycle_artifacts(tmp_path)
    rollup = rollup_cycle_artifacts(tmp_path)

    assert [artifact.cycle_id for artifact in artifacts] == [1]
    assert rollup.cycle_ids == (1,)
    assert rollup.incomplete_cycle_artifact_skipped_count == 2
    assert "incomplete_cycle_artifact:cycle-2.json" in rollup.skipped_artifact_files
    assert "incomplete_cycle_artifact:cycle-3.json" in rollup.skipped_artifact_files
    assert "cycle-1.complete.json" not in rollup.skipped_artifact_files


def test_rollup_rejects_completion_marker_with_stale_hash_or_escaped_path(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-10.json",
        _complete_artifact(
            10,
            cycle_complete=True,
            cycle_completion_marker_path="cycle-10.complete.json",
            cycle_completion_marker_schema="cycle_completion_marker_v1",
        ),
    )
    _write_completion_marker(tmp_path, 10)
    # Simulate corruption or an interrupted rewrite after the marker was created.
    _write_artifact(
        tmp_path / "cycle-10.json",
        _complete_artifact(
            10,
            promoted=1,
            cycle_complete=True,
            cycle_completion_marker_path="cycle-10.complete.json",
            cycle_completion_marker_schema="cycle_completion_marker_v1",
        ),
    )
    _write_artifact(
        tmp_path / "cycle-11.json",
        _complete_artifact(
            11,
            cycle_complete=True,
            cycle_completion_marker_path="../cycle-11.complete.json",
            cycle_completion_marker_schema="cycle_completion_marker_v1",
        ),
    )
    _write_artifact(
        tmp_path.parent / "cycle-11.complete.json",
        {
            "schema_version": 1,
            "marker_schema": "cycle_completion_marker_v1",
            "cycle_id": 11,
            "cycle_complete": True,
            "cycle_artifact_path": "cycle-11.json",
            "cycle_artifact_sha256": "not-trusted",
            "cycle_artifact_bytes": 1,
        },
    )

    rollup = rollup_cycle_artifacts(tmp_path)

    assert rollup.cycle_ids == ()
    assert rollup.incomplete_cycle_artifact_skipped_count == 2
    assert "incomplete_cycle_artifact:cycle-10.json" in rollup.skipped_artifact_files
    assert "incomplete_cycle_artifact:cycle-11.json" in rollup.skipped_artifact_files


def test_rollup_reports_corrupt_and_partial_artifact_reasons(tmp_path: Path) -> None:
    (tmp_path / "cycle-1.json").write_text('{"cycle_id": 1, "cycle_complete": true', encoding="utf-8")
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            cycle_complete=True,
            cycle_completion_marker_path="cycle-2.complete.json",
            cycle_completion_marker_schema="cycle_completion_marker_v1",
        ),
    )
    _write_artifact(tmp_path / "cycle-3.json", _complete_artifact(3, discovery_budget_exhausted="false"))
    _write_artifact(tmp_path / "cycle-4.json", _complete_artifact(4, promoted="NaN"))

    rollup = rollup_cycle_artifacts(tmp_path)

    assert rollup.evidence_complete is False
    assert rollup.cycle_ids == (3, 4)
    assert "invalid_cycle_artifact:malformed_json:cycle-1.json" in rollup.skipped_artifact_files
    assert "incomplete_cycle_artifact:cycle-2.json" in rollup.skipped_artifact_files
    assert rollup.incomplete_cycle_artifact_skipped_count == 1
    assert rollup.invalid_fields_by_cycle[3] == ("discovery_budget_exhausted",)
    assert rollup.invalid_fields_by_cycle[4] == ("promoted",)
    assert rollup.to_dict()["profitability_gate_dashboard"]["gate_blockers"][0] == "cycle_rollup_evidence_incomplete"


def test_rollup_reports_duplicate_cycle_ids_as_incomplete_evidence() -> None:
    rollup = build_cycle_artifact_rollup(
        [
            _complete_artifact(8, promoted=1),
            _complete_artifact(8, monitored=1),
        ]
    )

    assert rollup.evidence_complete is False
    assert rollup.duplicate_cycle_ids == (8,)
    assert rollup.to_dict()["profitability_gate_dashboard"]["gate_blockers"][0] == "cycle_rollup_evidence_incomplete"


def test_load_canary_evidence_manifests_returns_validated_latest_manifests(tmp_path: Path) -> None:
    valid_old = {
        "schema_version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "cycle_id": 10,
        "execution_mode": "live_canary",
        "executor_dry_run": True,
        "target_adapter_runtime_enabled": True,
        "preflight_operationally_ready": True,
        "preflight_blockers": [],
        "preflight_artifact_path": str(tmp_path / "preflight-10.json"),
        "cycle_artifact_path": str(tmp_path / "cycle-10.json"),
        "cycle_artifact_validated": True,
        "preflight_artifact_validated": True,
    }
    valid_new = dict(valid_old, cycle_id=11, target_adapter_runtime_enabled=False)
    invalid_policy = dict(valid_old, cycle_id=12, not_for_runtime_policy=False)
    mismatched_filename = dict(valid_old, cycle_id=13)

    _write_artifact(tmp_path / "canary-evidence-10.json", valid_old)
    _write_artifact(tmp_path / "canary-evidence-11.json", valid_new)
    _write_artifact(tmp_path / "canary-evidence-12.json", invalid_policy)
    _write_artifact(tmp_path / "canary-evidence-99.json", mismatched_filename)
    _write_artifact(tmp_path / "canary-evidence-bad.json", {"schema_version": 1})

    manifests = load_canary_evidence_manifests(tmp_path, latest_n=1)

    assert [manifest.cycle_id for manifest in manifests] == [11]
    assert manifests[0].path.name == "canary-evidence-11.json"
    assert manifests[0].target_adapter_runtime_enabled is False
    assert manifests[0].preflight_operationally_ready is True
    assert manifests[0].cycle_artifact_validated is True
    assert manifests[0].preflight_artifact_validated is True
    assert manifests[0].payload == valid_new


def test_load_canary_evidence_manifests_rejects_non_advisory_or_unvalidated_payloads(
    tmp_path: Path,
) -> None:
    base = {
        "schema_version": 1,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "cycle_id": 20,
        "execution_mode": "live_canary",
        "executor_dry_run": True,
        "target_adapter_runtime_enabled": True,
        "preflight_operationally_ready": True,
        "preflight_blockers": [],
        "preflight_artifact_path": str(tmp_path / "preflight-20.json"),
        "cycle_artifact_path": str(tmp_path / "cycle-20.json"),
        "cycle_artifact_validated": True,
        "preflight_artifact_validated": True,
    }
    invalid_rows = {
        "canary-evidence-20.json": dict(base, advisory_only=False),
        "canary-evidence-21.json": dict(base, cycle_id=21, cycle_artifact_validated=False),
        "canary-evidence-22.json": dict(base, cycle_id=22, preflight_artifact_validated=False),
        "canary-evidence-23.json": dict(base, cycle_id=23, preflight_blockers="not-a-list"),
    }
    for name, payload in invalid_rows.items():
        _write_artifact(tmp_path / name, payload)

    assert load_canary_evidence_manifests(tmp_path) == ()


def test_cycle_artifact_cli_emits_deterministic_json_from_script_path(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(tmp_path / "cycle-1.json", _complete_artifact(1, scanned_hypotheses=2))
    _write_artifact(tmp_path / "cycle-2.json", _complete_artifact(2, scanned_hypotheses=3, promoted=1))

    first = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1")
    second = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1")

    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout
    payload = json.loads(first.stdout)
    assert payload == rollup_cycle_artifacts(tmp_path, latest_n=1).to_dict()
    assert payload["cycle_ids"] == [2]
    assert payload["cycle_count"] == 1
    assert payload["evidence_complete"] is True
    assert first.stdout == json.dumps(payload, indent=2, sort_keys=True) + "\n"


def test_cycle_artifact_cli_reads_artifacts_without_modifying_them(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(tmp_path / "cycle-7.json", _complete_artifact(7, scanned_hypotheses=5))
    before = {path.name: path.read_text(encoding="utf-8") for path in sorted(tmp_path.glob("cycle-*.json"))}

    result = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "20")

    after = {path.name: path.read_text(encoding="utf-8") for path in sorted(tmp_path.glob("cycle-*.json"))}
    assert json.loads(result.stdout)["cycle_ids"] == [7]
    assert after == before


def test_cycle_artifact_cli_supports_configurable_indent(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(tmp_path / "cycle-3.json", _complete_artifact(3, scanned_hypotheses=4))

    result = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1", "--indent", "4")

    payload = json.loads(result.stdout)
    assert result.stderr == ""
    assert payload["cycle_ids"] == [3]
    assert result.stdout == json.dumps(payload, indent=4, sort_keys=True) + "\n"


def test_cycle_artifact_cli_strict_evidence_returns_nonzero_for_incomplete_evidence(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(tmp_path / "cycle-4.json", {"cycle_id": 4, "scanned_hypotheses": 1})

    result = _run_cycle_artifact_cli(repo_root, tmp_path, "--strict-evidence", check=False)

    payload = json.loads(result.stdout)
    assert result.returncode == 2
    assert payload["cycle_ids"] == [4]
    assert payload["evidence_complete"] is False
    assert "incomplete cycle artifact evidence" in result.stderr


def test_load_cycle_artifacts_returns_latest_n_sorted_by_filename_cycle_id(tmp_path: Path) -> None:
    _write_artifact(tmp_path / "cycle-8.json", _complete_artifact(8))
    _write_artifact(tmp_path / "cycle-2.json", _complete_artifact(2))
    _write_artifact(tmp_path / "cycle-9.json", _complete_artifact(9))
    _write_artifact(tmp_path / "cycle-11.json", _complete_artifact(11))
    cycle_without_id = _complete_artifact(999)
    cycle_without_id.pop("cycle_id")
    _write_artifact(tmp_path / "cycle-12.json", cycle_without_id)
    _write_artifact(tmp_path / "cycle-13.json", _complete_artifact(13))
    (tmp_path / "cycle-99.json").write_text("{not-json", encoding="utf-8")
    (tmp_path / "cycle-100.json").write_text("[1, 2, 3]", encoding="utf-8")
    _write_artifact(tmp_path / "cycle-draft.json", _complete_artifact(500))
    _write_artifact(tmp_path / "not-a-cycle.json", _complete_artifact(500))

    artifacts = load_cycle_artifacts(tmp_path, latest_n=3)

    assert [artifact.cycle_id for artifact in artifacts] == [11, 12, 13]
    assert [artifact.path.name for artifact in artifacts] == [
        "cycle-11.json",
        "cycle-12.json",
        "cycle-13.json",
    ]


def test_empty_artifact_directory_is_not_complete_evidence(tmp_path: Path) -> None:
    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["cycle_ids"] == []
    assert payload["cycle_count"] == 0
    assert payload["evidence_complete"] is False
    assert payload["missing_fields_by_cycle"] == {}
    assert payload["invalid_fields_by_cycle"] == {}
    assert payload["quiet_cycle_driver_counts"] == {}


def test_rollup_totals_and_count_maps_are_merged_deterministically(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            scanned_hypotheses=4,
            promoted=1,
            monitored=2,
            rejected=1,
            discovery_markets_primary_count=3,
            discovery_markets_event_count=2,
            discovery_discovered_total=5,
            discovery_usable_bundle_target=5,
            discovery_usable_bundle_total=3,
            discovery_candidate_budget=9,
            discovery_candidate_rows_seen=7,
            discovery_duplicate_market_count=1,
            discovery_book_probe_attempts=4,
            discovery_usable_bundle_shortfall=2,
            discovery_budget_exhausted=True,
            shadow_counterfactual_current_promotes=1,
            shadow_counterfactual_no_global_gate_promotes=3,
            shadow_counterfactual_recovered_promotions=2,
            discovery_drop_reason_counts={"no_usable_book": 2, "no_clob_token_ids": 1},
            discovery_exhaustion_reason_counts={"primary_budget_exhausted": 1},
            scan_family_counts={"momentum": 2, "spread": 2},
            scan_source_counts={"events": 1, "markets": 3},
            runtime_shadow_promotion_block_reason_counts={"forecast_global_shadow_not_accepted": 2},
            shadow_counterfactual_recovered_family_counts={"spread": 2},
            shadow_counterfactual_still_blocked_reason_counts={},
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            scanned_hypotheses=3,
            promoted=0,
            monitored=1,
            rejected=2,
            discovery_markets_primary_count=2,
            discovery_markets_event_count=3,
            discovery_discovered_total=5,
            discovery_usable_bundle_target=5,
            discovery_usable_bundle_total=5,
            discovery_candidate_budget=8,
            discovery_candidate_rows_seen=8,
            discovery_duplicate_market_count=2,
            discovery_book_probe_attempts=5,
            discovery_usable_bundle_shortfall=0,
            discovery_budget_exhausted=False,
            shadow_counterfactual_current_promotes=0,
            shadow_counterfactual_no_global_gate_promotes=0,
            shadow_counterfactual_recovered_promotions=0,
            discovery_drop_reason_counts={"no_usable_book": 1},
            discovery_exhaustion_reason_counts={"event_budget_exhausted": 2},
            scan_family_counts={"spread": 1},
            scan_source_counts={"markets": 3},
            runtime_shadow_promotion_block_reason_counts={"forecast_global_shadow_not_accepted": 1},
            shadow_counterfactual_recovered_family_counts={},
            shadow_counterfactual_still_blocked_reason_counts={"forecast_family_not_accepted": 1},
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["cycle_ids"] == [1, 2]
    assert payload["cycle_count"] == 2
    assert payload["evidence_complete"] is True
    assert payload["missing_fields_by_cycle"] == {}
    assert payload["invalid_fields_by_cycle"] == {}
    assert payload["scanned_hypotheses"] == 7
    assert payload["promoted"] == 1
    assert payload["monitored"] == 3
    assert payload["rejected"] == 3
    assert payload["discovery_markets_primary_count"] == 5
    assert payload["discovery_markets_event_count"] == 5
    assert payload["discovery_discovered_total"] == 10
    assert payload["discovery_usable_bundle_target"] == 10
    assert payload["discovery_usable_bundle_total"] == 8
    assert payload["discovery_candidate_budget"] == 17
    assert payload["discovery_candidate_rows_seen"] == 15
    assert payload["discovery_duplicate_market_count"] == 3
    assert payload["discovery_book_probe_attempts"] == 9
    assert payload["discovery_usable_bundle_shortfall"] == 2
    assert payload["budget_exhausted_cycle_count"] == 1
    assert payload["usable_shortfall_cycle_count"] == 1
    assert payload["shadow_counterfactual_current_promotes"] == 1
    assert payload["shadow_counterfactual_no_global_gate_promotes"] == 3
    assert payload["shadow_counterfactual_recovered_promotions"] == 2
    assert payload["discovery_drop_reason_counts"] == {
        "no_clob_token_ids": 1,
        "no_usable_book": 3,
    }
    assert list(payload["discovery_drop_reason_counts"]) == ["no_clob_token_ids", "no_usable_book"]
    assert payload["discovery_exhaustion_reason_counts"] == {
        "event_budget_exhausted": 2,
        "primary_budget_exhausted": 1,
    }
    assert payload["scan_family_counts"] == {"momentum": 2, "spread": 3}
    assert list(payload["scan_family_counts"]) == ["momentum", "spread"]
    assert payload["scan_source_counts"] == {"events": 1, "markets": 6}
    assert list(payload["scan_source_counts"]) == ["events", "markets"]
    assert payload["runtime_shadow_promotion_block_reason_counts"] == {
        "forecast_global_shadow_not_accepted": 3,
    }
    assert payload["shadow_counterfactual_recovered_family_counts"] == {"spread": 2}
    assert payload["shadow_counterfactual_still_blocked_reason_counts"] == {
        "forecast_family_not_accepted": 1,
    }


def test_profitability_gate_dashboard_requires_three_independent_observe_days_for_production_quality(
    tmp_path: Path,
) -> None:
    for cycle_id in (1_700_000_000, 1_700_086_400):
        _write_artifact(
            tmp_path / f"cycle-{cycle_id}.json",
            _complete_artifact(
                cycle_id,
                hyperliquid_observe_row_count=250,
                cross_venue_ev_row_count=10,
                cross_venue_ev_available_count=10,
                cross_venue_ev_positive_after_cost_count=1,
                cross_venue_ev_source_pair_count=60,
                cross_venue_ev_source_exact_pair_count=50,
                cross_venue_ev_source_opportunity_count=10,
            ),
        )

    dashboard = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]

    assert dashboard["production_quality_requirements"] == {
        "hyperliquid_rows": {"observed": 500, "required": 500, "ready": True},
        "exact_equivalence_candidates": {"observed": 100, "required": 100, "ready": True},
        "ev_complete_opportunities": {"observed": 20, "required": 20, "ready": True},
        "independent_days": {"observed": 2, "required": 3, "ready": False},
    }
    assert dashboard["production_quality_targets"]["independent_days_gte_3"] is False
    assert dashboard["gate_blockers"] == ["production_independent_days_below_target"]
    assert dashboard["status"] == "blocked_production_quality_targets"

    _write_artifact(
        tmp_path / "cycle-1700172800.json",
        _complete_artifact(
            1_700_172_800,
            hyperliquid_observe_row_count=0,
            cross_venue_ev_row_count=0,
            cross_venue_ev_available_count=0,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_source_pair_count=0,
            cross_venue_ev_source_exact_pair_count=0,
            cross_venue_ev_source_opportunity_count=0,
        ),
    )

    dashboard = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]

    assert dashboard["production_quality_requirements"]["independent_days"] == {
        "observed": 3,
        "required": 3,
        "ready": True,
    }
    assert dashboard["production_quality_targets"] == {
        "hyperliquid_rows_gte_500": True,
        "exact_equivalence_candidates_gte_100": True,
        "ev_complete_opportunities_gte_20": True,
        "independent_days_gte_3": True,
    }
    assert dashboard["gate_blockers"] == []
    assert dashboard["status"] == "advisory_positive_after_cost_evidence_present"


def test_profitability_gate_dashboard_exposes_roadmap_thresholds_and_stage_gates(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=499,
            cross_venue_ev_row_count=19,
            cross_venue_ev_available_count=19,
            cross_venue_ev_positive_after_cost_count=3,
            cross_venue_ev_source_pair_count=101,
            cross_venue_ev_source_exact_pair_count=99,
            cross_venue_ev_source_opportunity_count=20,
            cross_venue_ev_coverage_reason_counts={"missing_capacity": 2},
        ),
    )

    dashboard = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]

    assert dashboard["stage"] == "stage_0_observe_research"
    assert dashboard["readiness_label"] == "not_ready_for_canary"
    assert dashboard["minimum_coverage_gate"] == {
        "hyperliquid_rows_nonzero": True,
        "exact_equivalence_nonzero": True,
        "cross_venue_opportunities_nonzero": True,
        "cross_venue_ev_rows_nonzero": True,
        "positive_after_cost_nonzero": True,
    }
    assert dashboard["production_quality_targets"] == {
        "hyperliquid_rows_gte_500": False,
        "exact_equivalence_candidates_gte_100": False,
        "ev_complete_opportunities_gte_20": False,
        "independent_days_gte_3": False,
    }
    assert dashboard["gate_blockers"] == [
        "production_hyperliquid_rows_below_target",
        "production_exact_equivalence_below_target",
        "production_ev_complete_below_target",
        "production_independent_days_below_target",
    ]
    assert dashboard["status"] == "blocked_production_quality_targets"
    assert dashboard["next_action"] == "collect_statistically_useful_observe_window_before_oos_or_canary_discussion"


def test_cycle_artifact_cli_renders_profitability_gate_dashboard_markdown(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=0,
            cross_venue_ev_row_count=0,
            cross_venue_ev_available_count=0,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_source_pair_count=0,
            cross_venue_ev_source_exact_pair_count=0,
            cross_venue_ev_source_opportunity_count=0,
            cross_venue_ev_coverage_reason_counts={"no_hyperliquid_rows": 2},
        ),
    )

    result = _run_cycle_artifact_cli(repo_root, tmp_path, "--format", "markdown")

    assert "## Profitability Gate Dashboard" in result.stdout
    assert "Status: blocked_no_hyperliquid_rows" in result.stdout
    assert "Stage: stage_0_observe_research" in result.stdout
    assert "Live execution authorized: false" in result.stdout
    assert "Canary authorized: false" in result.stdout
    assert "- hyperliquid_rows: 0" in result.stdout
    assert "### Production quality requirements" in result.stdout
    assert "- independent_days: 1/3 ready=false" in result.stdout
    assert "- hyperliquid_rows: 0/500 ready=false" in result.stdout
    assert "- no_hyperliquid_rows: 2" in result.stdout
    assert "Next action: repair_hyperliquid_observe_coverage_before_ev_interpretation" in result.stdout
    assert result.stderr == ""


def test_rollup_emits_profitability_gate_dashboard_for_coverage_funnel(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=0,
            cross_venue_ev_row_count=0,
            cross_venue_ev_available_count=0,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_source_pair_count=0,
            cross_venue_ev_source_exact_pair_count=0,
            cross_venue_ev_source_opportunity_count=0,
            cross_venue_ev_coverage_reason_counts={"no_hyperliquid_rows": 1},
            observe_profitability_calibration_blocker_counts={"insufficient_cross_venue_ev_rows": 1},
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            hyperliquid_observe_row_count=50,
            cross_venue_ev_row_count=7,
            cross_venue_ev_available_count=2,
            cross_venue_ev_unavailable_count=5,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_blocked_count=5,
            cross_venue_ev_source_pair_count=11,
            cross_venue_ev_source_exact_pair_count=7,
            cross_venue_ev_source_opportunity_count=4,
            cross_venue_ev_blocked_reason_counts={"missing_fee": 3, "negative_after_cost_edge": 2},
            cross_venue_ev_coverage_reason_counts={"missing_fee": 3, "negative_after_cost_edge": 2},
        ),
    )

    dashboard = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]

    assert dashboard["version"] == 1
    assert dashboard["advisory_only"] is True
    assert dashboard["not_for_runtime_policy"] is True
    assert dashboard["live_execution_authorized"] is False
    assert dashboard["canary_authorized"] is False
    assert dashboard["status"] == "blocked_no_positive_after_cost_evidence"
    assert dashboard["next_action"] == "collect_or_repair_positive_after_cost_evidence_before_canary_discussion"
    assert dashboard["funnel"] == {
        "cycles": 2,
        "hyperliquid_rows": 50,
        "source_pairs": 11,
        "source_exact_pairs": 7,
        "source_opportunities": 4,
        "cross_venue_ev_rows": 7,
        "cross_venue_ev_available": 2,
        "cross_venue_ev_positive_after_cost": 0,
    }
    assert dashboard["funnel_rates"] == {
        "exact_pair_rate": 7 / 11,
        "ev_available_rate": 2 / 7,
        "positive_after_cost_rate": 0.0,
    }
    assert dashboard["top_blockers"] == {
        "missing_fee": 6,
        "negative_after_cost_edge": 4,
        "insufficient_cross_venue_ev_rows": 1,
        "no_hyperliquid_rows": 1,
    }
    assert dashboard["gate_blockers"] == ["no_positive_after_cost_evidence"]



def test_profitability_gate_dashboard_preserves_zero_ev_primary_reason_taxonomy(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=10,
            cross_venue_ev_row_count=5,
            cross_venue_ev_available_count=0,
            cross_venue_ev_unavailable_count=5,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_source_pair_count=5,
            cross_venue_ev_source_exact_pair_count=5,
            cross_venue_ev_source_opportunity_count=5,
            cross_venue_ev_blocked_reason_counts={"missing_fee": 3, "stale_quote": 2},
            cross_venue_ev_coverage_reason_counts={"missing_fee": 3, "stale_quote": 2},
        ),
    )

    zero_ev = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]["zero_ev_summary"]

    assert zero_ev["primary_reason"] == "fee_missing_or_fallback"
    assert zero_ev["secondary_blockers"] == ["missing_fee", "stale_quote"]
    assert zero_ev["reason_counts"] == {"fee_missing_or_fallback": 6, "quote_stale_or_future": 4}
    assert zero_ev["true_no_edge_after_complete_evidence"] is False



def test_profitability_gate_dashboard_maps_no_ev_available_to_probability_unavailable(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=10,
            cross_venue_ev_row_count=5,
            cross_venue_ev_available_count=0,
            cross_venue_ev_unavailable_count=5,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_source_pair_count=5,
            cross_venue_ev_source_exact_pair_count=5,
            cross_venue_ev_source_opportunity_count=5,
            cross_venue_ev_blocked_reason_counts={},
            cross_venue_ev_coverage_reason_counts={},
        ),
    )

    zero_ev = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]["zero_ev_summary"]

    assert zero_ev["primary_reason"] == "probability_unavailable"
    assert zero_ev["reason_counts"] == {"probability_unavailable": 1, "after_cost_ev_nonpositive": 1}
    assert zero_ev["true_no_edge_after_complete_evidence"] is False


def test_profitability_gate_dashboard_uses_true_no_edge_only_after_complete_evidence(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=500,
            cross_venue_ev_row_count=20,
            cross_venue_ev_available_count=20,
            cross_venue_ev_unavailable_count=0,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_blocked_count=0,
            cross_venue_ev_source_pair_count=100,
            cross_venue_ev_source_exact_pair_count=100,
            cross_venue_ev_source_opportunity_count=20,
            cross_venue_ev_blocked_reason_counts={},
            cross_venue_ev_coverage_reason_counts={},
        ),
    )

    zero_ev = rollup_cycle_artifacts(tmp_path).to_dict()["profitability_gate_dashboard"]["zero_ev_summary"]

    assert zero_ev["primary_reason"] == "true_no_edge_after_complete_evidence"
    assert zero_ev["secondary_blockers"] == []
    assert zero_ev["reason_counts"] == {"true_no_edge_after_complete_evidence": 20}
    assert zero_ev["true_no_edge_after_complete_evidence"] is True


def test_rollup_aggregates_alpha_factory_coverage_diagnostics_across_cycles(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            hyperliquid_observe_row_count=0,
            observe_sample_quality_hyperliquid_rows=0,
            cross_venue_ev_row_count=0,
            cross_venue_ev_available_count=0,
            cross_venue_ev_unavailable_count=0,
            cross_venue_ev_positive_after_cost_count=0,
            cross_venue_ev_blocked_count=0,
            cross_venue_ev_source_pair_count=0,
            cross_venue_ev_source_exact_pair_count=0,
            cross_venue_ev_source_opportunity_count=0,
            observe_sample_quality_cross_venue_ev_rows=0,
            observe_sample_quality_cross_venue_ev_available=0,
            cross_venue_ev_blocked_reason_counts={},
            cross_venue_ev_source_blocked_reason_counts={"no_cross_venue_pairs": 1},
            cross_venue_ev_coverage_reason_counts={"no_hyperliquid_rows": 1},
            observe_sample_quality_cross_venue_coverage_reason_counts={"no_hyperliquid_rows": 1},
            observe_sample_quality_blocker_counts={"hyperliquid_degraded_or_missing": 1},
            observe_profitability_calibration_blocker_counts={"insufficient_cross_venue_ev_rows": 1},
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            hyperliquid_observe_row_count=50,
            observe_sample_quality_hyperliquid_rows=50,
            cross_venue_ev_row_count=7,
            cross_venue_ev_available_count=2,
            cross_venue_ev_unavailable_count=5,
            cross_venue_ev_positive_after_cost_count=2,
            cross_venue_ev_blocked_count=5,
            cross_venue_ev_source_pair_count=11,
            cross_venue_ev_source_exact_pair_count=7,
            cross_venue_ev_source_opportunity_count=4,
            observe_sample_quality_cross_venue_ev_rows=7,
            observe_sample_quality_cross_venue_ev_available=2,
            cross_venue_ev_blocked_reason_counts={"missing_fee": 3, "negative_after_cost_edge": 2},
            cross_venue_ev_source_blocked_reason_counts={"stale_quote": 4},
            cross_venue_ev_coverage_reason_counts={"missing_fee": 3, "negative_after_cost_edge": 2},
            observe_sample_quality_cross_venue_coverage_reason_counts={"missing_fee": 3, "negative_after_cost_edge": 2},
            observe_sample_quality_blocker_counts={},
            observe_profitability_calibration_blocker_counts={"insufficient_cross_venue_ev_rows": 1},
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["hyperliquid_observe_row_count"] == 50
    assert payload["observe_sample_quality_hyperliquid_rows"] == 50
    assert payload["cross_venue_ev_row_count"] == 7
    assert payload["cross_venue_ev_available_count"] == 2
    assert payload["cross_venue_ev_unavailable_count"] == 5
    assert payload["cross_venue_ev_positive_after_cost_count"] == 2
    assert payload["cross_venue_ev_blocked_count"] == 5
    assert payload["cross_venue_ev_source_pair_count"] == 11
    assert payload["cross_venue_ev_source_exact_pair_count"] == 7
    assert payload["cross_venue_ev_source_opportunity_count"] == 4
    assert payload["observe_sample_quality_cross_venue_ev_rows"] == 7
    assert payload["observe_sample_quality_cross_venue_ev_available"] == 2
    assert payload["cross_venue_ev_blocked_reason_counts"] == {
        "missing_fee": 3,
        "negative_after_cost_edge": 2,
    }
    assert payload["cross_venue_ev_source_blocked_reason_counts"] == {
        "no_cross_venue_pairs": 1,
        "stale_quote": 4,
    }
    assert payload["cross_venue_ev_coverage_reason_counts"] == {
        "missing_fee": 3,
        "negative_after_cost_edge": 2,
        "no_hyperliquid_rows": 1,
    }
    assert payload["observe_sample_quality_cross_venue_coverage_reason_counts"] == {
        "missing_fee": 3,
        "negative_after_cost_edge": 2,
        "no_hyperliquid_rows": 1,
    }
    assert payload["observe_sample_quality_blocker_counts"] == {"hyperliquid_degraded_or_missing": 1}
    assert payload["observe_profitability_calibration_blocker_counts"] == {"insufficient_cross_venue_ev_rows": 2}


def test_rollup_aggregates_endpoint_error_and_schema_miss_counts_without_requiring_old_artifacts(
    tmp_path: Path,
) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            endpoint_error_counts={"get_book": 2, "get_price": 1},
            schema_miss_counts={"get_midpoint": 1},
        ),
    )
    _write_artifact(tmp_path / "cycle-2.json", _complete_artifact(2))

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["evidence_complete"] is True
    assert payload["missing_fields_by_cycle"] == {}
    assert payload["invalid_fields_by_cycle"] == {}
    assert payload["endpoint_error_counts"] == {"get_book": 2, "get_price": 1}
    assert payload["schema_miss_counts"] == {"get_midpoint": 1}


def test_rollup_marks_invalid_endpoint_error_and_schema_miss_counts_incomplete_when_present(
    tmp_path: Path,
) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            endpoint_error_counts={"get_book": "not-a-count"},
            schema_miss_counts=[],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["evidence_complete"] is False
    assert payload["invalid_fields_by_cycle"] == {
        "1": ["endpoint_error_counts", "schema_miss_counts"]
    }
    assert payload["endpoint_error_counts"] == {}
    assert payload["schema_miss_counts"] == {}


@pytest.mark.parametrize("field", SLICE_1_TO_3_REQUIRED_FIELDS)
def test_rollup_marks_each_slice_1_to_3_field_missing(tmp_path: Path, field: str) -> None:
    artifact = _complete_artifact(7)
    artifact.pop(field)
    _write_artifact(tmp_path / "cycle-7.json", artifact)

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["evidence_complete"] is False
    assert field in payload["missing_fields_by_cycle"]["7"]


def test_rollup_marks_present_but_invalid_fields_as_incomplete_evidence(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-7.json",
        _complete_artifact(
            7,
            scanned_hypotheses="not-a-number",
            discovery_budget_exhausted="maybe",
            discovery_drop_reason_counts=[],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["evidence_complete"] is False
    assert payload["invalid_fields_by_cycle"]["7"] == [
        "discovery_budget_exhausted",
        "discovery_drop_reason_counts",
        "scanned_hypotheses",
    ]
    assert payload["scanned_hypotheses"] == 0
    assert payload["quiet_cycle_driver_counts"] == {"missing_evidence": 1}


def test_rollup_marks_skipped_or_mismatched_artifact_files_as_incomplete_window(tmp_path: Path) -> None:
    _write_artifact(tmp_path / "cycle-1.json", _complete_artifact(1))
    _write_artifact(tmp_path / "cycle-2.json", _complete_artifact(99))
    _write_artifact(tmp_path / "cycle-draft.json", _complete_artifact(3))
    (tmp_path / "cycle-4.json").write_text("{not-json", encoding="utf-8")

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["cycle_ids"] == [1]
    assert payload["evidence_complete"] is False
    assert payload["skipped_artifact_files"] == [
        "cycle-draft.json",
        "cycle_id_mismatch_artifact:cycle-2.json",
        "invalid_cycle_artifact:malformed_json:cycle-4.json",
    ]


def test_rollup_latest_n_reports_duplicate_selected_cycle_ids(tmp_path: Path) -> None:
    _write_artifact(tmp_path / "cycle-1.json", _complete_artifact(1, scanned_hypotheses=1))
    _write_artifact(tmp_path / "cycle-02.json", _complete_artifact(2, scanned_hypotheses=2))
    _write_artifact(tmp_path / "cycle-2.json", _complete_artifact(2, scanned_hypotheses=3))

    payload = rollup_cycle_artifacts(tmp_path, latest_n=1).to_dict()

    assert payload["cycle_ids"] == [2]
    assert payload["cycle_count"] == 1
    assert payload["scanned_hypotheses"] == 2
    assert payload["duplicate_cycle_ids"] == [2]
    assert payload["evidence_complete"] is False


def test_rollup_deduplicates_duplicate_cycle_ids_and_marks_window_incomplete() -> None:
    payload = build_cycle_artifact_rollup(
        [
            _complete_artifact(1, scanned_hypotheses=2),
            _complete_artifact(1, scanned_hypotheses=3),
            _complete_artifact(2, scanned_hypotheses=5),
        ]
    ).to_dict()

    assert payload["cycle_ids"] == [1, 2]
    assert payload["cycle_count"] == 2
    assert payload["scanned_hypotheses"] == 7
    assert payload["duplicate_cycle_ids"] == [1]
    assert payload["evidence_complete"] is False


def test_quiet_cycle_driver_counts_classify_artifact_only_causes(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(1, promoted=0, discovery_usable_bundle_shortfall=2),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(2, promoted=0, discovery_budget_exhausted=True),
    )
    _write_artifact(
        tmp_path / "cycle-3.json",
        _complete_artifact(3, promoted=0, shadow_counterfactual_recovered_promotions=1),
    )
    _write_artifact(
        tmp_path / "cycle-4.json",
        _complete_artifact(
            4,
            promoted=0,
            shadow_counterfactual_recovered_promotions=0,
            shadow_counterfactual_still_blocked_reason_counts={"forecast_family_not_accepted": 2},
        ),
    )
    _write_artifact(tmp_path / "cycle-5.json", {"cycle_id": 5, "promoted": 0})
    _write_artifact(tmp_path / "cycle-6.json", _complete_artifact(6, promoted=0))
    _write_artifact(tmp_path / "cycle-7.json", _complete_artifact(7, promoted=1, discovery_usable_bundle_shortfall=4))
    _write_artifact(
        tmp_path / "cycle-8.json",
        _complete_artifact(
            8,
            promoted=0,
            discovery_usable_bundle_shortfall=2,
            discovery_budget_exhausted=True,
            shadow_counterfactual_recovered_promotions=3,
            shadow_counterfactual_still_blocked_reason_counts={"forecast_family_not_accepted": 1},
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["quiet_cycle_driver_counts"] == {
        "budget_exhausted": 2,
        "coverage_shortfall": 2,
        "family_or_other_shadow_blockers": 2,
        "global_shadow_gate_recoverable": 2,
        "missing_evidence": 1,
        "no_promotions_observed": 1,
    }


def test_rollup_aggregates_degradation_triggers_and_quiet_decision_drivers(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            promoted=0,
            degradation_triggers=[
                ["score met promote threshold; drift_throttle=0.70", 10],
                ["monitor_only capped to monitor; drift_throttle=0.70", 3],
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            promoted=0,
            degradation_triggers=[
                ["score below monitor threshold; drift_throttle=0.35", 7],
                ["score met monitor threshold; drift_throttle=0.35", 3],
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-3.json",
        _complete_artifact(
            3,
            promoted=1,
            degradation_triggers=[["score below monitor threshold", 99]],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["degradation_trigger_counts"] == {
        "monitor_only capped to monitor; drift_throttle=0.70": 3,
        "score below monitor threshold": 99,
        "score below monitor threshold; drift_throttle=0.35": 7,
        "score met monitor threshold; drift_throttle=0.35": 3,
        "score met promote threshold; drift_throttle=0.70": 10,
    }
    assert payload["quiet_cycle_driver_counts"] == {
        "drift_throttle": 2,
        "monitor_only_gate": 1,
        "score_below_promote_threshold": 1,
    }


def test_rollup_candidate_degradation_drilldown_reports_counts_and_trigger_buckets(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            discovery_candidate_rows_seen=20,
            discovery_usable_bundle_total=13,
            scanned_hypotheses=13,
            proposed=13,
            decisions=13,
            decision_traces=13,
            journal_entries=13,
            promoted=0,
            monitored=11,
            rejected=2,
            degradation_triggers=[
                ["score met promote threshold; drift_throttle=0.7", 10],
                ["monitor_only capped to monitor; drift_throttle=0.70", 3],
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            discovery_candidate_rows_seen=20,
            discovery_usable_bundle_total=13,
            scanned_hypotheses=13,
            proposed=13,
            decisions=13,
            decision_traces=13,
            journal_entries=13,
            promoted=0,
            monitored=0,
            rejected=13,
            degradation_triggers=[
                {"reason": "score met monitor threshold; drift_throttle=0.35", "count": 10},
                {"reason": "monitor_only below monitor threshold; drift_throttle=0.35", "count": 3},
                ["unknown degradation reason", 2],
            ],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    drilldown = payload["candidate_degradation_drilldown"]
    assert drilldown["source"] == "cycle_artifacts"
    assert drilldown["granularity"] == "candidate_counts_only"
    assert drilldown["candidate_identity_available"] is False
    assert drilldown["candidate_identity_reason"] == (
        "cycle artifacts expose decision_traces and journal_entries as counts, not candidate objects"
    )
    assert drilldown["missing_candidate_count_fields_by_cycle"] == {}
    assert drilldown["invalid_candidate_count_fields_by_cycle"] == {}
    assert drilldown["candidate_count_totals"] == {
        "discovery_candidate_rows_seen": 40,
        "discovery_usable_bundle_total": 26,
        "scanned_hypotheses": 26,
        "proposed": 26,
        "decisions": 26,
        "decision_traces": 26,
        "journal_entries": 26,
        "promoted": 0,
        "monitored": 11,
        "rejected": 15,
    }
    assert drilldown["degradation_trigger_drilldown"] == {
        "total_count": 28,
        "trigger_kind_counts": {
            "monitor_only_below_monitor_threshold": 3,
            "monitor_only_capped_to_monitor": 3,
            "score_met_monitor_threshold": 10,
            "score_met_promote_threshold": 10,
            "unknown": 2,
        },
        "drift_throttle_counts": {
            "0.35": 13,
            "0.70": 13,
        },
        "trigger_kind_drift_throttle_counts": {
            "monitor_only_below_monitor_threshold": {"0.35": 3},
            "monitor_only_capped_to_monitor": {"0.70": 3},
            "score_met_monitor_threshold": {"0.35": 10},
            "score_met_promote_threshold": {"0.70": 10},
        },
        "malformed_trigger_counts": {},
    }
    assert drilldown["cycles"] == [
        {
            "cycle_id": 1,
            "candidate_counts": {
                "discovery_candidate_rows_seen": 20,
                "discovery_usable_bundle_total": 13,
                "scanned_hypotheses": 13,
                "proposed": 13,
                "decisions": 13,
                "decision_traces": 13,
                "journal_entries": 13,
                "promoted": 0,
                "monitored": 11,
                "rejected": 2,
            },
            "degradation_trigger_counts": {
                "monitor_only capped to monitor; drift_throttle=0.70": 3,
                "score met promote threshold; drift_throttle=0.7": 10,
            },
            "degradation_trigger_drilldown": {
                "total_count": 13,
                "trigger_kind_counts": {
                    "monitor_only_capped_to_monitor": 3,
                    "score_met_promote_threshold": 10,
                },
                "drift_throttle_counts": {"0.70": 13},
                "trigger_kind_drift_throttle_counts": {
                    "monitor_only_capped_to_monitor": {"0.70": 3},
                    "score_met_promote_threshold": {"0.70": 10},
                },
                "malformed_trigger_counts": {},
            },
        },
        {
            "cycle_id": 2,
            "candidate_counts": {
                "discovery_candidate_rows_seen": 20,
                "discovery_usable_bundle_total": 13,
                "scanned_hypotheses": 13,
                "proposed": 13,
                "decisions": 13,
                "decision_traces": 13,
                "journal_entries": 13,
                "promoted": 0,
                "monitored": 0,
                "rejected": 13,
            },
            "degradation_trigger_counts": {
                "monitor_only below monitor threshold; drift_throttle=0.35": 3,
                "score met monitor threshold; drift_throttle=0.35": 10,
                "unknown degradation reason": 2,
            },
            "degradation_trigger_drilldown": {
                "total_count": 15,
                "trigger_kind_counts": {
                    "monitor_only_below_monitor_threshold": 3,
                    "score_met_monitor_threshold": 10,
                    "unknown": 2,
                },
                "drift_throttle_counts": {"0.35": 13},
                "trigger_kind_drift_throttle_counts": {
                    "monitor_only_below_monitor_threshold": {"0.35": 3},
                    "score_met_monitor_threshold": {"0.35": 10},
                },
                "malformed_trigger_counts": {},
            },
        },
    ]


def test_rollup_candidate_degradation_drilldown_reports_optional_count_gaps_without_failing_core_evidence(
    tmp_path: Path,
) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            discovery_candidate_rows_seen=100,
            discovery_usable_bundle_total=100,
            scanned_hypotheses=100,
            proposed=100,
            decisions=100,
            decision_traces=100,
            journal_entries=100,
            degradation_triggers=[["score met promote threshold; drift_throttle=0.90", 100]],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            discovery_candidate_rows_seen=9,
            discovery_usable_bundle_total=5,
            scanned_hypotheses=5,
            decisions="not-a-count",
            decision_traces=True,
            journal_entries=-1,
            rejected=5,
            degradation_triggers=[
                ["score below monitor threshold; drift_throttle=oops", 4],
                ["", 3],
                ["score met monitor threshold", "not-a-count"],
                ["score met promote threshold; drift_throttle=0.70", 2],
                "bad-entry",
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-3.json",
        _complete_artifact(
            3,
            discovery_candidate_rows_seen=10,
            discovery_usable_bundle_total=6,
            scanned_hypotheses=6,
            proposed=6,
            decisions=6,
            decision_traces=6,
            journal_entries=6,
            rejected=6,
            degradation_triggers=[["score below monitor threshold; drift_throttle=0.35", 6]],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path, latest_n=2).to_dict()

    drilldown = payload["candidate_degradation_drilldown"]
    assert payload["cycle_ids"] == [2, 3]
    assert payload["evidence_complete"] is True
    assert [cycle["cycle_id"] for cycle in drilldown["cycles"]] == [2, 3]
    assert drilldown["missing_candidate_count_fields_by_cycle"] == {"2": ["proposed"]}
    assert drilldown["invalid_candidate_count_fields_by_cycle"] == {
        "2": ["decisions", "decision_traces", "journal_entries"]
    }
    assert drilldown["candidate_count_totals"] == {
        "discovery_candidate_rows_seen": 19,
        "discovery_usable_bundle_total": 11,
        "scanned_hypotheses": 11,
        "proposed": 6,
        "decisions": 6,
        "decision_traces": 6,
        "journal_entries": 6,
        "promoted": 0,
        "monitored": 0,
        "rejected": 11,
    }
    assert drilldown["degradation_trigger_drilldown"] == {
        "total_count": 12,
        "trigger_kind_counts": {
            "score_below_monitor_threshold": 10,
            "score_met_promote_threshold": 2,
        },
        "drift_throttle_counts": {
            "0.35": 6,
            "0.70": 2,
        },
        "trigger_kind_drift_throttle_counts": {
            "score_below_monitor_threshold": {"0.35": 6},
            "score_met_promote_threshold": {"0.70": 2},
        },
        "malformed_trigger_counts": {
            "invalid_count": 1,
            "invalid_drift_throttle": 4,
            "invalid_entry": 1,
            "missing_reason": 3,
        },
    }


def test_cycle_artifact_cli_emits_candidate_degradation_drilldown_deterministically(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(
        tmp_path / "cycle-5.json",
        _complete_artifact(
            5,
            discovery_candidate_rows_seen=8,
            discovery_usable_bundle_total=5,
            scanned_hypotheses=5,
            proposed=5,
            decisions=5,
            decision_traces=5,
            journal_entries=5,
            monitored=2,
            rejected=3,
            degradation_triggers=[
                ["score met monitor threshold; drift_throttle=0.35", 2],
                ["score below monitor threshold; drift_throttle=0.35", 3],
            ],
        ),
    )

    first = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1")
    second = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1")

    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout
    payload = json.loads(first.stdout)
    assert payload == rollup_cycle_artifacts(tmp_path, latest_n=1).to_dict()
    assert first.stdout == json.dumps(payload, indent=2, sort_keys=True) + "\n"
    assert payload["candidate_degradation_drilldown"]["candidate_count_totals"]["decision_traces"] == 5
    assert payload["candidate_degradation_drilldown"]["degradation_trigger_drilldown"]["drift_throttle_counts"] == {
        "0.35": 5
    }


def test_rollup_candidate_degradation_drilldown_uses_candidate_evidence(tmp_path: Path) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            discovery_candidate_rows_seen=2,
            discovery_usable_bundle_total=2,
            scanned_hypotheses=2,
            proposed=2,
            decisions=2,
            decision_traces=2,
            journal_entries=2,
            monitored=1,
            rejected=1,
            candidate_evidence=[
                {
                    "candidate_key": "family=spread|market_id=m-2|token_id=tok-2|trade_side=buy|hypothesis_id=h-b",
                    "candidate_key_stable": True,
                    "hypothesis_id": "h-b",
                    "market_id": "m-2",
                    "token_id": "tok-2",
                    "family": "spread",
                    "trade_side": "buy",
                    "source_type": "markets",
                    "decision": "monitor",
                    "validation_decision": "promote",
                    "governance_decision": "monitor",
                    "degradation_reasons": [
                        "score met promote threshold; drift_throttle=0.70",
                        "monitor_only capped to monitor; drift_throttle=0.70",
                    ],
                    "promotion_block_reasons": ["forecast_global_shadow_not_accepted"],
                    "validation_overlay_reasons": ["forecast_shadow_blocked"],
                    "shadow_promotion_eligible": False,
                },
                {
                    "candidate_key": "family=momentum|market_id=m-1|token_id=tok-1|trade_side=sell|hypothesis_id=h-a",
                    "candidate_key_stable": True,
                    "hypothesis_id": "h-a",
                    "market_id": "m-1",
                    "token_id": "tok-1",
                    "family": "momentum",
                    "trade_side": "sell",
                    "source_type": "events",
                    "decision": "reject",
                    "validation_decision": "reject",
                    "governance_decision": "reject",
                    "degradation_reasons": [
                        "score below monitor threshold; drift_throttle=0.35",
                    ],
                    "promotion_block_reasons": [],
                    "validation_overlay_reasons": [],
                    "shadow_promotion_eligible": True,
                },
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            discovery_candidate_rows_seen=1,
            discovery_usable_bundle_total=1,
            scanned_hypotheses=1,
            proposed=1,
            decisions=1,
            decision_traces=1,
            journal_entries=1,
            promoted=1,
            candidate_evidence=[
                {
                    "candidate_key": "family=spread|market_id=m-3|token_id=tok-3|trade_side=buy|hypothesis_id=h-c",
                    "candidate_key_stable": True,
                    "hypothesis_id": "h-c",
                    "market_id": "m-3",
                    "token_id": "tok-3",
                    "family": "spread",
                    "trade_side": "buy",
                    "source_type": "markets",
                    "decision": "promote",
                    "validation_decision": "promote",
                    "governance_decision": "promote",
                    "degradation_reasons": [],
                    "promotion_block_reasons": [],
                    "validation_overlay_reasons": [],
                    "shadow_promotion_eligible": True,
                },
            ],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    drilldown = payload["candidate_degradation_drilldown"]

    assert payload["evidence_complete"] is True
    assert drilldown["granularity"] == "per_candidate"
    assert drilldown["candidate_identity_available"] is True
    assert drilldown["candidate_identity_coverage"] == "complete"

    per_candidate = drilldown["per_candidate_evidence"]
    assert per_candidate["artifact_field"] == "candidate_evidence"
    assert per_candidate["field_present_cycle_ids"] == [1, 2]
    assert per_candidate["field_absent_cycle_ids"] == []
    assert per_candidate["invalid_candidate_evidence_by_cycle"] == {}
    assert per_candidate["candidate_count"] == 3
    assert per_candidate["degraded_candidate_count"] == 2
    assert per_candidate["degradation_reason_count"] == 3
    assert per_candidate["candidate_counts_by_cycle"] == {"1": 2, "2": 1}
    assert per_candidate["decision_counts"] == {"monitor": 1, "promote": 1, "reject": 1}
    assert per_candidate["family_counts"] == {"momentum": 1, "spread": 2}
    assert per_candidate["source_type_counts"] == {"events": 1, "markets": 2}
    assert per_candidate["decision_family_counts"] == {
        "monitor": {"spread": 1},
        "promote": {"spread": 1},
        "reject": {"momentum": 1},
    }
    assert per_candidate["promotion_block_reason_counts"] == {
        "forecast_global_shadow_not_accepted": 1,
    }
    assert per_candidate["validation_overlay_reason_counts"] == {
        "forecast_shadow_blocked": 1,
    }
    assert per_candidate["degradation_trigger_drilldown"] == {
        "total_count": 3,
        "trigger_kind_counts": {
            "monitor_only_capped_to_monitor": 1,
            "score_below_monitor_threshold": 1,
            "score_met_promote_threshold": 1,
        },
        "drift_throttle_counts": {"0.35": 1, "0.70": 2},
        "trigger_kind_drift_throttle_counts": {
            "monitor_only_capped_to_monitor": {"0.70": 1},
            "score_below_monitor_threshold": {"0.35": 1},
            "score_met_promote_threshold": {"0.70": 1},
        },
        "malformed_trigger_counts": {},
    }
    assert per_candidate["trigger_kind_candidate_counts"] == {
        "monitor_only_capped_to_monitor": 1,
        "score_below_monitor_threshold": 1,
        "score_met_promote_threshold": 1,
    }
    assert per_candidate["drift_throttle_candidate_counts"] == {"0.35": 1, "0.70": 1}
    assert [row["hypothesis_id"] for row in per_candidate["candidates"]] == ["h-a", "h-b", "h-c"]


def test_rollup_candidate_degradation_drilldown_handles_mixed_candidate_evidence_windows(
    tmp_path: Path,
) -> None:
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            discovery_candidate_rows_seen=4,
            discovery_usable_bundle_total=4,
            scanned_hypotheses=4,
            proposed=4,
            decisions=4,
            decision_traces=4,
            journal_entries=4,
            monitored=4,
            degradation_triggers=[["score met promote threshold; drift_throttle=0.90", 4]],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _complete_artifact(
            2,
            discovery_candidate_rows_seen=1,
            discovery_usable_bundle_total=1,
            scanned_hypotheses=1,
            proposed=1,
            decisions=1,
            decision_traces=1,
            journal_entries=1,
            rejected=1,
            candidate_evidence=[
                {
                    "candidate_key": "family=spread|market_id=m-2|token_id=tok-2|trade_side=buy|hypothesis_id=h-2",
                    "candidate_key_stable": True,
                    "hypothesis_id": "h-2",
                    "market_id": "m-2",
                    "family": "spread",
                    "source_type": "markets",
                    "decision": "reject",
                    "degradation_reasons": ["score below monitor threshold; drift_throttle=0.35"],
                },
            ],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    drilldown = payload["candidate_degradation_drilldown"]

    assert payload["evidence_complete"] is True
    assert drilldown["granularity"] == "mixed_candidate_counts_and_per_candidate"
    assert drilldown["candidate_identity_available"] is False
    assert drilldown["candidate_identity_coverage"] == "partial"
    assert drilldown["candidate_count_totals"]["decision_traces"] == 5
    per_candidate = drilldown["per_candidate_evidence"]
    assert per_candidate["field_present_cycle_ids"] == [2]
    assert per_candidate["field_absent_cycle_ids"] == [1]
    assert per_candidate["candidate_count"] == 1
    assert per_candidate["candidate_counts_by_cycle"] == {"2": 1}
    assert per_candidate["degradation_trigger_drilldown"]["drift_throttle_counts"] == {"0.35": 1}
    assert drilldown["degradation_trigger_drilldown"]["drift_throttle_counts"] == {"0.90": 4}


def test_rollup_candidate_degradation_drilldown_rejects_invalid_candidate_evidence(
    tmp_path: Path,
) -> None:
    _write_artifact(
        tmp_path / "cycle-3.json",
        _complete_artifact(
            3,
            discovery_candidate_rows_seen=1,
            discovery_usable_bundle_total=1,
            scanned_hypotheses=1,
            proposed=1,
            decisions=1,
            decision_traces=1,
            journal_entries=1,
            rejected=1,
            candidate_evidence=[
                {
                    "candidate_key": "family=spread|market_id=m-3|token_id=tok-3|trade_side=buy|hypothesis_id=h-3",
                    "candidate_key_stable": False,
                    "hypothesis_id": "h-3",
                    "market_id": "m-3",
                    "family": "spread",
                    "source_type": "markets",
                    "decision": "reject",
                    "degradation_reasons": ["score below monitor threshold; drift_throttle=0.35"],
                },
            ],
            candidate_evidence_count=2,
            candidate_evidence_truncated=True,
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    drilldown = payload["candidate_degradation_drilldown"]
    per_candidate = drilldown["per_candidate_evidence"]

    assert payload["evidence_complete"] is False
    assert drilldown["candidate_identity_available"] is False
    assert drilldown["candidate_identity_coverage"] == "invalid"
    assert per_candidate["candidate_count"] == 0
    assert per_candidate["invalid_candidate_evidence_by_cycle"] == {
        "3": [
            "candidate_evidence_count_mismatch",
            "candidate_evidence_truncated",
            "row_0_unstable_candidate_key",
        ]
    }
    assert payload["invalid_fields_by_cycle"] == {
        "3": [
            "candidate_evidence:candidate_evidence_count_mismatch",
            "candidate_evidence:candidate_evidence_truncated",
            "candidate_evidence:row_0_unstable_candidate_key",
        ]
    }


def test_cycle_artifact_cli_strict_evidence_fails_for_invalid_present_candidate_evidence(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(
        tmp_path / "cycle-4.json",
        _complete_artifact(
            4,
            discovery_candidate_rows_seen=1,
            discovery_usable_bundle_total=1,
            scanned_hypotheses=1,
            proposed=1,
            decisions=1,
            decision_traces=1,
            journal_entries=1,
            rejected=1,
            candidate_evidence=[
                {
                    "candidate_key": "family=spread|market_id=m-4|token_id=tok-4|trade_side=buy|hypothesis_id=h-4",
                    "candidate_key_stable": True,
                    "hypothesis_id": "h-4",
                    "market_id": "m-4",
                    "family": "spread",
                    "source_type": "markets",
                    "decision": "reject",
                    "degradation_reasons": [],
                },
            ],
            candidate_evidence_count=2,
        ),
    )

    result = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1", "--strict-evidence", check=False)
    payload = json.loads(result.stdout)

    assert result.returncode == 2
    assert "incomplete cycle artifact evidence" in result.stderr
    assert payload["evidence_complete"] is False
    assert payload["invalid_fields_by_cycle"] == {
        "4": ["candidate_evidence:candidate_evidence_count_mismatch"]
    }


def test_cycle_artifact_cli_emits_candidate_evidence_rollup_deterministically(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    _write_artifact(
        tmp_path / "cycle-5.json",
        _complete_artifact(
            5,
            discovery_candidate_rows_seen=1,
            discovery_usable_bundle_total=1,
            scanned_hypotheses=1,
            proposed=1,
            decisions=1,
            decision_traces=1,
            journal_entries=1,
            rejected=1,
            candidate_evidence=[
                {
                    "candidate_key": "family=spread|market_id=m-5|token_id=tok-5|trade_side=buy|hypothesis_id=h-5",
                    "candidate_key_stable": True,
                    "hypothesis_id": "h-5",
                    "market_id": "m-5",
                    "family": "spread",
                    "source_type": "markets",
                    "decision": "reject",
                    "degradation_reasons": ["score below monitor threshold; drift_throttle=0.35"],
                },
            ],
        ),
    )

    first = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1")
    second = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "1")

    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout
    payload = json.loads(first.stdout)
    assert payload == rollup_cycle_artifacts(tmp_path, latest_n=1).to_dict()
    assert first.stdout == json.dumps(payload, indent=2, sort_keys=True) + "\n"
    assert payload["candidate_degradation_drilldown"]["granularity"] == "per_candidate"
    assert payload["candidate_degradation_drilldown"]["per_candidate_evidence"]["candidate_count"] == 1


def test_rollup_candidate_degradation_analysis_reports_recurring_candidates_families_and_markets(
    tmp_path: Path,
) -> None:
    promote_reason = "score met promote threshold; drift_throttle=0.70"
    monitor_cap_reason = "monitor_only capped to monitor; drift_throttle=0.70"
    reject_reason = "score below monitor threshold; drift_throttle=0.35"
    stable_key = _stable_candidate_key(
        family="spread",
        market_id="m-alpha",
        token_id="tok-alpha",
        trade_side="buy",
        hypothesis_id="h-stable",
    )

    _write_artifact(
        tmp_path / "cycle-1.json",
        _candidate_evidence_artifact(
            1,
            [
                _candidate_evidence_row(
                    family="spread",
                    market_id="m-alpha",
                    token_id="tok-alpha",
                    hypothesis_id="h-stable",
                    decision="monitor",
                    degradation_reasons=[promote_reason, monitor_cap_reason],
                    promotion_block_reasons=["forecast_global_shadow_not_accepted"],
                    validation_overlay_reasons=["forecast_shadow_blocked"],
                    shadow_promotion_eligible=False,
                ),
                _candidate_evidence_row(
                    family="spread",
                    market_id="m-beta",
                    token_id="tok-beta-1",
                    hypothesis_id="h-beta-1",
                    decision="reject",
                    degradation_reasons=[reject_reason],
                ),
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _candidate_evidence_artifact(
            2,
            [
                _candidate_evidence_row(
                    family="spread",
                    market_id="m-alpha",
                    token_id="tok-alpha",
                    hypothesis_id="h-stable",
                    decision="reject",
                    degradation_reasons=[promote_reason],
                ),
            ],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-3.json",
        _candidate_evidence_artifact(
            3,
            [
                _candidate_evidence_row(
                    family="spread",
                    market_id="m-beta",
                    token_id="tok-beta-3",
                    hypothesis_id="h-beta-3",
                    decision="reject",
                    degradation_reasons=[reject_reason],
                ),
                _candidate_evidence_row(
                    family="momentum",
                    market_id="m-gamma",
                    token_id="tok-gamma",
                    hypothesis_id="h-gamma",
                    decision="promote",
                    degradation_reasons=[],
                ),
            ],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    analysis = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "multi_cycle_degradation_analysis"
    ]

    assert payload["evidence_complete"] is True
    assert analysis["source"] == "candidate_evidence"
    assert analysis["coverage"] == "complete"
    assert analysis["comparison_available"] is True
    assert analysis["selected_cycle_ids"] == [1, 2, 3]
    assert analysis["analyzed_cycle_ids"] == [1, 2, 3]
    assert analysis["candidate_recurrence_counts"] == {
        "distinct_candidate_count": 4,
        "recurring_candidate_count": 1,
        "single_cycle_candidate_count": 3,
        "candidate_observation_count": 5,
        "degraded_candidate_observation_count": 4,
    }
    assert analysis["candidate_key_recurrence"] == [
        {
            "candidate_key": stable_key,
            "cycle_ids": [1, 2],
            "cycle_count": 2,
            "occurrence_count": 2,
            "degraded_cycle_ids": [1, 2],
            "degraded_cycle_count": 2,
            "family": "spread",
            "market_id": "m-alpha",
            "hypothesis_id": "h-stable",
            "decision_counts": {"monitor": 1, "reject": 1},
            "degradation_reason_counts": {
                monitor_cap_reason: 1,
                promote_reason: 2,
            },
            "trigger_kind_counts": {
                "monitor_only_capped_to_monitor": 1,
                "score_met_promote_threshold": 2,
            },
            "drift_throttle_counts": {"0.70": 3},
            "promotion_block_reason_counts": {"forecast_global_shadow_not_accepted": 1},
            "validation_overlay_reason_counts": {"forecast_shadow_blocked": 1},
            "shadow_promotion_eligible_counts": {"false": 1, "true": 1},
        }
    ]
    assert analysis["family_degradation_reason_recurrence"] == [
        {
            "family": "spread",
            "reason": reject_reason,
            "cycle_ids": [1, 3],
            "cycle_count": 2,
            "candidate_count": 2,
            "occurrence_count": 2,
            "trigger_kind": "score_below_monitor_threshold",
            "drift_throttle": "0.35",
        },
        {
            "family": "spread",
            "reason": promote_reason,
            "cycle_ids": [1, 2],
            "cycle_count": 2,
            "candidate_count": 1,
            "occurrence_count": 2,
            "trigger_kind": "score_met_promote_threshold",
            "drift_throttle": "0.70",
        },
    ]
    assert analysis["market_degradation_reason_recurrence"] == [
        {
            "family": "spread",
            "market_id": "m-alpha",
            "reason": promote_reason,
            "cycle_ids": [1, 2],
            "cycle_count": 2,
            "candidate_count": 1,
            "occurrence_count": 2,
            "trigger_kind": "score_met_promote_threshold",
            "drift_throttle": "0.70",
        },
        {
            "family": "spread",
            "market_id": "m-beta",
            "reason": reject_reason,
            "cycle_ids": [1, 3],
            "cycle_count": 2,
            "candidate_count": 2,
            "occurrence_count": 2,
            "trigger_kind": "score_below_monitor_threshold",
            "drift_throttle": "0.35",
        },
    ]


def test_rollup_candidate_degradation_analysis_respects_latest_n(tmp_path: Path) -> None:
    old_reason = "score met promote threshold; drift_throttle=0.90"
    new_reason = "score below monitor threshold; drift_throttle=0.35"
    old_key = _stable_candidate_key(
        family="old_family",
        market_id="m-old",
        token_id="tok-old",
        trade_side="buy",
        hypothesis_id="h-old",
    )
    new_key = _stable_candidate_key(
        family="spread",
        market_id="m-new",
        token_id="tok-new",
        trade_side="buy",
        hypothesis_id="h-new",
    )

    for cycle_id in (1, 2):
        _write_artifact(
            tmp_path / f"cycle-{cycle_id}.json",
            _candidate_evidence_artifact(
                cycle_id,
                [
                    _candidate_evidence_row(
                        family="old_family",
                        market_id="m-old",
                        token_id="tok-old",
                        hypothesis_id="h-old",
                        degradation_reasons=[old_reason],
                    )
                ],
            ),
        )
    for cycle_id in (3, 4):
        _write_artifact(
            tmp_path / f"cycle-{cycle_id}.json",
            _candidate_evidence_artifact(
                cycle_id,
                [
                    _candidate_evidence_row(
                        family="spread",
                        market_id="m-new",
                        token_id="tok-new",
                        hypothesis_id="h-new",
                        degradation_reasons=[new_reason],
                    )
                ],
            ),
        )

    payload = rollup_cycle_artifacts(tmp_path, latest_n=2).to_dict()
    analysis = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "multi_cycle_degradation_analysis"
    ]

    assert payload["cycle_ids"] == [3, 4]
    assert analysis["selected_cycle_ids"] == [3, 4]
    assert analysis["analyzed_cycle_ids"] == [3, 4]
    assert [row["candidate_key"] for row in analysis["candidate_key_recurrence"]] == [new_key]
    assert old_key not in [row["candidate_key"] for row in analysis["candidate_key_recurrence"]]
    assert analysis["family_degradation_reason_recurrence"] == [
        {
            "family": "spread",
            "reason": new_reason,
            "cycle_ids": [3, 4],
            "cycle_count": 2,
            "candidate_count": 1,
            "occurrence_count": 2,
            "trigger_kind": "score_below_monitor_threshold",
            "drift_throttle": "0.35",
        }
    ]


def test_rollup_candidate_degradation_analysis_handles_mixed_legacy_windows(
    tmp_path: Path,
) -> None:
    reason = "score met promote threshold; drift_throttle=0.70"
    _write_artifact(
        tmp_path / "cycle-1.json",
        _complete_artifact(
            1,
            discovery_candidate_rows_seen=5,
            discovery_usable_bundle_total=5,
            scanned_hypotheses=5,
            proposed=5,
            decisions=5,
            decision_traces=5,
            journal_entries=5,
            monitored=5,
            degradation_triggers=[[reason, 5]],
        ),
    )
    _write_artifact(
        tmp_path / "cycle-2.json",
        _candidate_evidence_artifact(
            2,
            [
                _candidate_evidence_row(
                    family="spread",
                    market_id="m-alpha",
                    token_id="tok-alpha",
                    hypothesis_id="h-alpha",
                    degradation_reasons=[reason],
                )
            ],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    drilldown = payload["candidate_degradation_drilldown"]
    analysis = drilldown["per_candidate_evidence"]["multi_cycle_degradation_analysis"]

    assert payload["evidence_complete"] is True
    assert drilldown["granularity"] == "mixed_candidate_counts_and_per_candidate"
    assert analysis["coverage"] == "partial"
    assert analysis["comparison_available"] is False
    assert analysis["selected_cycle_ids"] == [1, 2]
    assert analysis["field_present_cycle_ids"] == [2]
    assert analysis["field_absent_cycle_ids"] == [1]
    assert analysis["analyzed_cycle_ids"] == [2]
    assert analysis["candidate_key_recurrence"] == []
    assert analysis["family_degradation_reason_recurrence"] == []
    assert analysis["market_degradation_reason_recurrence"] == []


def test_rollup_candidate_degradation_analysis_excludes_invalid_candidate_evidence(
    tmp_path: Path,
) -> None:
    reason = "score met promote threshold; drift_throttle=0.70"
    row = _candidate_evidence_row(
        family="spread",
        market_id="m-alpha",
        token_id="tok-alpha",
        hypothesis_id="h-alpha",
        degradation_reasons=[reason],
    )
    _write_artifact(tmp_path / "cycle-1.json", _candidate_evidence_artifact(1, [row]))
    _write_artifact(
        tmp_path / "cycle-2.json",
        _candidate_evidence_artifact(2, [row], candidate_evidence_count=2),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    analysis = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "multi_cycle_degradation_analysis"
    ]

    assert payload["evidence_complete"] is False
    assert analysis["coverage"] == "partial_invalid"
    assert analysis["comparison_available"] is False
    assert analysis["selected_cycle_ids"] == [1, 2]
    assert analysis["analyzed_cycle_ids"] == [1]
    assert analysis["invalid_candidate_evidence_by_cycle"] == {
        "2": ["candidate_evidence_count_mismatch"]
    }
    assert analysis["candidate_key_recurrence"] == []
    assert analysis["family_degradation_reason_recurrence"] == []
    assert analysis["market_degradation_reason_recurrence"] == []


def test_rollup_candidate_degradation_analysis_rejects_duplicate_candidate_keys_by_cycle(
    tmp_path: Path,
) -> None:
    reason = "score below monitor threshold; drift_throttle=0.35"
    duplicated = _candidate_evidence_row(
        family="spread",
        market_id="m-dupe",
        token_id="tok-dupe",
        hypothesis_id="h-dupe",
        degradation_reasons=[reason],
    )
    _write_artifact(
        tmp_path / "cycle-1.json",
        _candidate_evidence_artifact(
            1,
            [
                duplicated,
                {**duplicated, "decision": "monitor"},
            ],
        ),
    )
    _write_artifact(tmp_path / "cycle-2.json", _candidate_evidence_artifact(2, [duplicated]))

    payload = rollup_cycle_artifacts(tmp_path).to_dict()
    analysis = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "multi_cycle_degradation_analysis"
    ]

    assert payload["evidence_complete"] is False
    assert analysis["coverage"] == "partial_invalid"
    assert analysis["duplicate_candidate_keys_by_cycle"] == {
        "1": [duplicated["candidate_key"]],
    }
    assert analysis["invalid_candidate_evidence_by_cycle"] == {
        "1": ["duplicate_candidate_key"]
    }
    assert analysis["analyzed_cycle_ids"] == [2]
    assert analysis["candidate_key_recurrence"] == []


def test_cycle_artifact_cli_emits_candidate_degradation_analysis_deterministically_and_read_only(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    reason = "score below monitor threshold; drift_throttle=0.35"
    stable_key = _stable_candidate_key(
        family="spread",
        market_id="m-cli",
        token_id="tok-cli",
        trade_side="buy",
        hypothesis_id="h-cli",
    )
    for cycle_id in (5, 6):
        _write_artifact(
            tmp_path / f"cycle-{cycle_id}.json",
            _candidate_evidence_artifact(
                cycle_id,
                [
                    _candidate_evidence_row(
                        family="spread",
                        market_id="m-cli",
                        token_id="tok-cli",
                        hypothesis_id="h-cli",
                        degradation_reasons=[reason],
                    )
                ],
            ),
        )
    before = {path.name: path.read_text(encoding="utf-8") for path in sorted(tmp_path.glob("cycle-*.json"))}

    first = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "2")
    second = _run_cycle_artifact_cli(repo_root, tmp_path, "--latest-n", "2")

    after = {path.name: path.read_text(encoding="utf-8") for path in sorted(tmp_path.glob("cycle-*.json"))}
    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout
    assert after == before
    payload = json.loads(first.stdout)
    assert payload == rollup_cycle_artifacts(tmp_path, latest_n=2).to_dict()
    analysis = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "multi_cycle_degradation_analysis"
    ]
    assert [row["candidate_key"] for row in analysis["candidate_key_recurrence"]] == [stable_key]


def test_build_cycle_artifact_rollup_accepts_loaded_artifacts(tmp_path: Path) -> None:
    _write_artifact(tmp_path / "cycle-21.json", _complete_artifact(21, scanned_hypotheses=2))

    rollup = build_cycle_artifact_rollup(load_cycle_artifacts(tmp_path))

    assert rollup.to_dict()["cycle_ids"] == [21]
    assert rollup.to_dict()["scanned_hypotheses"] == 2


def test_rollup_treats_expected_value_counterfactual_fields_as_optional_for_old_artifacts(
    tmp_path: Path,
) -> None:
    artifact = _complete_artifact(22, scanned_hypotheses=3)
    for field in (
        "ev_counterfactual_current_promotes",
        "ev_counterfactual_ev_positive_candidates",
        "ev_counterfactual_overlap_count",
        "ev_counterfactual_current_promoted_ev_negative_count",
        "ev_counterfactual_ev_positive_not_promoted_count",
        "ev_counterfactual_family_counts",
    ):
        artifact.pop(field)
    _write_artifact(tmp_path / "cycle-22.json", artifact)

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    assert payload["evidence_complete"] is True
    assert payload["missing_fields_by_cycle"] == {}
    assert payload["ev_counterfactual_current_promotes"] == 0
    assert payload["ev_counterfactual_family_counts"] == {}


def test_per_candidate_evidence_rollup_summarizes_expected_value_diagnostics(tmp_path: Path) -> None:
    positive = _candidate_evidence_row(
        family="spread",
        market_id="m-pos",
        token_id="tok-pos",
        hypothesis_id="h-pos",
        decision="promote",
    )
    positive["expected_value_diagnostics"] = {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": "available",
        "probability_ev_available": True,
        "probability_source": "model_probability",
        "economics_evidence_complete": True,
        "economic_input_blockers": [],
        "quote_freshness_ready": True,
        "net_ev_bps": 24.0,
        "positive_after_cost": True,
        "structural_edge_available": False,
    }
    unavailable_structural = _candidate_evidence_row(
        family="structural_exact_equivalent_monitor",
        market_id="m-struct",
        token_id="tok-struct",
        hypothesis_id="h-struct",
        decision="monitor",
    )
    unavailable_structural["expected_value_diagnostics"] = {
        "version": 1,
        "advisory_only": True,
        "status": "unavailable",
        "probability_ev_available": False,
        "probability_source": "missing",
        "unavailable_reasons": ["missing_probability"],
        "net_ev_bps": None,
        "positive_after_cost": None,
        "structural_edge_available": True,
        "structural_executable_edge_bps": 31.0,
    }
    _write_artifact(tmp_path / "cycle-1.json", _candidate_evidence_artifact(1, [positive, unavailable_structural]))

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    ev = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "expected_value_diagnostics"
    ]
    assert ev["expected_value_diagnostics_version"] == 1
    assert ev["expected_value_diagnostics_advisory_only"] is True
    assert ev["expected_value_candidates_total"] == 2
    assert ev["expected_value_probability_ev_available"] == 1
    assert ev["expected_value_probability_ev_unavailable"] == 1
    assert ev["expected_value_unavailable_reason_counts"] == {"missing_probability": 1}
    assert ev["expected_value_probability_source_counts"] == {"model_probability": 1}
    assert ev["expected_value_positive_after_cost_candidates"] == 1
    assert ev["expected_value_negative_after_cost_candidates"] == 0
    assert ev["expected_value_zero_after_cost_candidates"] == 0
    assert ev["expected_value_structural_edge_candidates"] == 1
    assert ev["expected_value_top_positive_candidates"] == [
        {
            "candidate_key": positive["candidate_key"],
            "hypothesis_id": "h-pos",
            "family": "spread",
            "market_id": "m-pos",
            "net_ev_bps": 24.0,
        }
    ]


def test_per_candidate_evidence_rollup_summarizes_expected_value_input_diagnostics(
    tmp_path: Path,
) -> None:
    with_probability = _candidate_evidence_row(
        family="spread",
        market_id="m-prob",
        token_id="tok-prob",
        hypothesis_id="h-prob",
        source_type="markets",
    )
    with_probability["expected_value_input_diagnostics"] = {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "probability_fields_present": ["model_probability"],
        "probability_fields_missing": [
            "predicted_probability",
            "forecast_probability",
            "hybrid_probability",
        ],
        "price_fields_present": ["reference_price"],
        "price_fields_missing": ["price"],
        "side_fields_present": ["trade_side"],
        "side_fields_missing": ["side", "action"],
        "probability_available": True,
        "price_available": True,
        "side_available": True,
        "probability_recovery_candidate": "none",
        "recovery_candidate_reason": "non_probability_fields_not_used",
    }
    price_without_probability = _candidate_evidence_row(
        family="structural_exact_equivalent_monitor",
        market_id="m-missing-prob",
        token_id="tok-missing-prob",
        hypothesis_id="h-missing-prob",
        source_type="scanner",
    )
    price_without_probability["expected_value_input_diagnostics"] = {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "probability_fields_present": [],
        "probability_fields_missing": [
            "model_probability",
            "predicted_probability",
            "forecast_probability",
            "hybrid_probability",
        ],
        "price_fields_present": ["reference_price"],
        "price_fields_missing": ["price"],
        "side_fields_present": ["trade_side"],
        "side_fields_missing": ["side", "action"],
        "probability_available": False,
        "price_available": True,
        "side_available": True,
        "probability_recovery_candidate": "none",
        "recovery_candidate_reason": "non_probability_fields_not_used",
    }
    invalid_side = _candidate_evidence_row(
        family="momentum",
        market_id="m-invalid-side",
        token_id="tok-invalid-side",
        hypothesis_id="h-invalid-side",
        trade_side="hold",
        source_type="events",
    )
    invalid_side["expected_value_input_diagnostics"] = {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "probability_fields_present": ["predicted_probability"],
        "probability_fields_missing": [
            "model_probability",
            "forecast_probability",
            "hybrid_probability",
        ],
        "price_fields_present": ["price"],
        "price_fields_missing": ["reference_price"],
        "side_fields_present": ["trade_side"],
        "side_fields_missing": ["side", "action"],
        "probability_available": True,
        "price_available": True,
        "side_available": False,
        "probability_recovery_candidate": "none",
        "recovery_candidate_reason": "non_probability_fields_not_used",
    }
    _write_artifact(
        tmp_path / "cycle-1.json",
        _candidate_evidence_artifact(
            1,
            [with_probability, price_without_probability, invalid_side],
        ),
    )

    payload = rollup_cycle_artifacts(tmp_path).to_dict()

    ev_input = payload["candidate_degradation_drilldown"]["per_candidate_evidence"][
        "expected_value_input_diagnostics"
    ]
    assert ev_input["expected_value_input_diagnostics_version"] == 1
    assert ev_input["expected_value_input_candidates_total"] == 3
    assert ev_input["expected_value_input_probability_available"] == 2
    assert ev_input["expected_value_input_probability_unavailable"] == 1
    assert ev_input["expected_value_input_price_available"] == 3
    assert ev_input["expected_value_input_price_unavailable"] == 0
    assert ev_input["expected_value_input_side_available"] == 2
    assert ev_input["expected_value_input_side_unavailable"] == 1
    assert ev_input["expected_value_input_probability_field_presence_counts"] == {
        "model_probability": 1,
        "predicted_probability": 1,
    }
    assert ev_input["expected_value_input_missing_probability_by_family"] == {
        "structural_exact_equivalent_monitor": 1,
    }
    assert ev_input["expected_value_input_missing_probability_by_source_type"] == {
        "scanner": 1,
    }
    assert ev_input["expected_value_input_invalid_or_missing_side_by_family"] == {
        "momentum": 1,
    }
    assert ev_input["expected_value_input_available_price_missing_probability_count"] == 1


def test_cycle_artifact_rollup_aggregates_phase4_ev_compare_only_fields() -> None:
    from src.reporting.cycle_artifacts import build_cycle_artifact_rollup

    rollup = build_cycle_artifact_rollup(
        [
            _complete_artifact(31, phase4_ev_trusted_ev_row_count=2, phase4_ev_mismatch_count=1, phase4_ev_blocker_counts={"unsafe_expected_value_scope_flags": 1}, phase4_ev_positive_family_counts={"alpha": 1}),
            _complete_artifact(32, phase4_ev_trusted_ev_row_count=3, phase4_ev_mismatch_count=2, phase4_ev_blocker_counts={"missing_expected_value_diagnostics": 2}, phase4_ev_positive_family_counts={"alpha": 1, "beta": 1}),
        ]
    )

    payload = rollup.to_dict()
    assert payload["phase4_ev_trusted_ev_row_count"] == 5
    assert payload["phase4_ev_mismatch_count"] == 3
    assert payload["phase4_ev_blocker_counts"] == {
        "missing_expected_value_diagnostics": 2,
        "unsafe_expected_value_scope_flags": 1,
    }
    assert payload["phase4_ev_positive_family_counts"] == {"alpha": 2, "beta": 1}



def _phase4_rollup_artifact(cycle_id: int, **overrides: object) -> dict[str, object]:
    payload = _complete_artifact(
        cycle_id,
        phase4_ev_status="phase4_compare_only_policy_ev_aligned_for_review",
        phase4_ev_compare_only_advisory_only=True,
        phase4_ev_not_for_runtime_policy=True,
        phase4_ev_promotion_policy_changed=False,
        phase4_ev_live_execution_authorized=False,
        phase4_ev_clob_submission_authorized=False,
        phase4_ev_clob_cancellation_authorized=False,
        phase4_ev_trusted_ev_row_count=1,
        phase4_ev_current_promotes=1,
        phase4_ev_positive_candidates=1,
        phase4_ev_overlap_count=1,
    )
    payload.update(overrides)
    return payload


def test_cycle_artifact_rollup_phase4_summary_fails_closed_on_stale_status_and_unsafe_scope() -> None:
    rollup = build_cycle_artifact_rollup(
        [
            _phase4_rollup_artifact(41),
            _phase4_rollup_artifact(
                42,
                phase4_ev_status="phase4_compare_only_policy_ev_aligned_for_review",
                phase4_ev_mismatch_count=1,
            ),
            _phase4_rollup_artifact(
                43,
                phase4_ev_compare_only_advisory_only="true",
                phase4_ev_not_for_runtime_policy=True,
            ),
            _phase4_rollup_artifact(
                44,
                phase4_ev_status="phase4_compare_only_evidence_blocked",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_untrusted_or_missing_row_count=1,
                phase4_ev_blocker_counts={"missing_expected_value_diagnostics": 1},
            ),
        ]
    )

    payload = rollup.to_dict()
    summary = payload["phase4_ev_artifact_rollup_summary"]

    assert payload["evidence_complete"] is False
    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["production_like_cycle_count"] == 4
    assert summary["coverage_complete"] is False
    assert summary["stale_status_by_cycle"] == {
        "42": {
            "source_status": "phase4_compare_only_policy_ev_aligned_for_review",
            "classified_status": "phase4_compare_only_policy_ev_mismatch_detected",
        }
    }
    assert summary["unsafe_scope_cycle_ids"] == [43]
    assert summary["status_counts"] == {
        "phase4_compare_only_evidence_blocked": 2,
        "phase4_compare_only_policy_ev_aligned_for_review": 1,
        "phase4_compare_only_policy_ev_mismatch_detected": 1,
    }
    assert summary["blocker_counts"] == {
        "phase4_ev_source_status_stale": 1,
        "phase4_ev_source_scope_flags_unsafe": 1,
        "missing_expected_value_diagnostics": 1,
    }
    assert payload["invalid_fields_by_cycle"] == {
        "42": ["phase4_ev_source_status_stale"],
        "43": ["phase4_ev_compare_only_advisory_only", "phase4_ev_source_scope_flags_unsafe"],
    }






def test_cycle_artifact_rollup_phase4_summary_prioritizes_valid_evidence_blockers_over_mismatch() -> None:
    payload = build_cycle_artifact_rollup(
        [
            _phase4_rollup_artifact(
                57,
                phase4_ev_status="phase4_compare_only_policy_ev_mismatch_detected",
                phase4_ev_mismatch_count=1,
            ),
            _phase4_rollup_artifact(
                58,
                phase4_ev_status="phase4_compare_only_evidence_blocked",
                phase4_ev_trusted_ev_row_count=1,
                phase4_ev_untrusted_or_missing_row_count=1,
                phase4_ev_blocker_counts={"missing_expected_value_diagnostics": 1},
            ),
        ]
    ).to_dict()
    summary = payload["phase4_ev_artifact_rollup_summary"]

    assert payload["evidence_complete"] is True
    assert payload["invalid_fields_by_cycle"] == {}
    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["next_action"] == "repair_phase4_artifact_rollup_evidence_before_policy_discussion"
    assert summary["status_counts"] == {
        "phase4_compare_only_evidence_blocked": 1,
        "phase4_compare_only_policy_ev_mismatch_detected": 1,
    }


def test_cycle_artifact_rollup_preserves_generated_no_trusted_phase4_status_with_blockers() -> None:
    artifact = _phase4_rollup_artifact(
        53,
        phase4_ev_status="phase4_compare_only_no_trusted_ev_evidence",
        phase4_ev_trusted_ev_row_count=0,
        phase4_ev_untrusted_or_missing_row_count=2,
        phase4_ev_current_promotes=1,
        phase4_ev_positive_candidates=0,
        phase4_ev_overlap_count=0,
        phase4_ev_blocker_counts={"unsafe_expected_value_scope_flags": 2},
    )

    payload = build_cycle_artifact_rollup([artifact]).to_dict()
    summary = payload["phase4_ev_artifact_rollup_summary"]

    assert payload["evidence_complete"] is True
    assert payload["invalid_fields_by_cycle"] == {}
    assert summary["status"] == "phase4_compare_only_no_trusted_ev_evidence"
    assert summary["status_counts"] == {"phase4_compare_only_no_trusted_ev_evidence": 1}
    assert summary["stale_status_by_cycle"] == {}
    assert summary["blocker_counts"] == {"unsafe_expected_value_scope_flags": 2}




def test_cycle_artifact_rollup_phase4_summary_fails_closed_on_malformed_phase4_fields() -> None:
    malformed_numeric = _complete_artifact(54)
    malformed_numeric["phase4_ev_mismatch_count"] = "bad"
    malformed_mapping = _complete_artifact(55)
    malformed_mapping["phase4_ev_blocker_counts"] = {"missing_expected_value_diagnostics": "bad"}

    payload = build_cycle_artifact_rollup([malformed_numeric, malformed_mapping]).to_dict()
    summary = payload["phase4_ev_artifact_rollup_summary"]

    assert payload["evidence_complete"] is False
    assert summary["production_like_cycle_count"] == 2
    assert summary["legacy_cycle_count"] == 0
    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["invalid_fields_by_cycle"] == {
        "54": [
            "phase4_ev_mismatch_count",
            "phase4_ev_source_scope_flags_unsafe",
            "phase4_ev_source_status_missing",
        ],
        "55": [
            "phase4_ev_blocker_counts",
            "phase4_ev_source_scope_flags_unsafe",
            "phase4_ev_source_status_missing",
        ],
    }
    assert payload["invalid_fields_by_cycle"] == {
        "54": [
            "phase4_ev_mismatch_count",
            "phase4_ev_source_scope_flags_unsafe",
            "phase4_ev_source_status_missing",
        ],
        "55": [
            "phase4_ev_blocker_counts",
            "phase4_ev_source_scope_flags_unsafe",
            "phase4_ev_source_status_missing",
        ],
    }




def test_cycle_artifact_rollup_phase4_summary_fails_closed_on_next_action_only_payload() -> None:
    next_action_only = _complete_artifact(56)
    for key in tuple(next_action_only):
        if key.startswith("phase4_ev_"):
            next_action_only.pop(key)
    next_action_only["phase4_ev_next_action"] = "repair_expected_value_evidence_before_alignment_review"

    payload = build_cycle_artifact_rollup([next_action_only]).to_dict()
    summary = payload["phase4_ev_artifact_rollup_summary"]

    assert payload["evidence_complete"] is False
    assert summary["production_like_cycle_count"] == 1
    assert summary["legacy_cycle_count"] == 0
    assert summary["missing_status_cycle_ids"] == [56]
    assert summary["unsafe_scope_cycle_ids"] == [56]
    assert summary["invalid_fields_by_cycle"] == {
        "56": ["phase4_ev_source_scope_flags_unsafe", "phase4_ev_source_status_missing"]
    }


def test_cycle_artifact_rollup_phase4_summary_ignores_legacy_cycles_and_reports_missing_status() -> None:
    phase4_without_status = _phase4_rollup_artifact(52)
    phase4_without_status.pop("phase4_ev_status")

    legacy_cycle = _complete_artifact(51, scanned_hypotheses=2)
    for key in tuple(legacy_cycle):
        if key.startswith("phase4_ev_"):
            legacy_cycle.pop(key)

    rollup = build_cycle_artifact_rollup([
        legacy_cycle,
        phase4_without_status,
    ])

    payload = rollup.to_dict()
    summary = payload["phase4_ev_artifact_rollup_summary"]

    assert summary["production_like_cycle_count"] == 1
    assert summary["legacy_cycle_count"] == 1
    assert summary["status"] == "phase4_compare_only_evidence_blocked"
    assert summary["missing_status_cycle_ids"] == [52]
    assert summary["coverage_complete"] is False
    assert summary["blocker_counts"] == {"phase4_ev_source_status_missing": 1}
    assert payload["invalid_fields_by_cycle"] == {"52": ["phase4_ev_source_status_missing"]}
