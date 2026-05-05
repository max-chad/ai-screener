from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from src.reporting.hyperliquid_probability_comparison_rollup import (
    build_hyperliquid_probability_comparison_rollup,
    rollup_hyperliquid_probability_comparison_artifacts,
)


def _artifact(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema": "hyperliquid_probability_market_comparison_v1",
        "version": 1,
        "venue": "hyperliquid",
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "source_schema": "hyperliquid_probability_artifact_v1",
        "price_source": "best_bid_ask_depth",
        "row_count": 2,
        "available_count": 1,
        "unavailable_count": 1,
        "unavailable_reason_counts": {"missing_probability": 1},
        "rows": [
            {
                "venue_market_id": "btc-up",
                "asset_id": "100000010",
                "side": "above",
                "status": "available",
                "forecast_minus_mid_bps": 120.0,
                "buy_gap_bps": 80.0,
                "sell_gap_bps": -160.0,
                "uncertainty_margin_bps": 25.0,
                "positive_after_cost": True,
                "positive_after_cost_side": "buy",
                "after_cost_edge_bps": 55.0,
                "advisory_only": True,
                "compare_only": True,
                "not_for_runtime_policy": True,
                "generates_signals": False,
                "all_mids_executable_evidence": False,
            },
            {
                "venue_market_id": "eth-up",
                "asset_id": "100000020",
                "side": "above",
                "status": "unavailable",
                "forecast_minus_mid_bps": None,
                "buy_gap_bps": None,
                "sell_gap_bps": None,
                "unavailable_reasons": ["missing_probability"],
                "advisory_only": True,
                "compare_only": True,
                "not_for_runtime_policy": True,
                "generates_signals": False,
                "all_mids_executable_evidence": False,
            },
        ],
    }
    payload.update(overrides)
    return payload


def _write(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def _run_cli(repo_root: Path, artifacts_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(repo_root / "src/reporting/hyperliquid_probability_comparison_rollup.py"),
            str(artifacts_dir),
            *args,
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )


def test_probability_comparison_rollup_aggregates_edges_and_reasons() -> None:
    rollup = build_hyperliquid_probability_comparison_rollup(
        [
            (2, _artifact()),
            (
                3,
                _artifact(
                    row_count=1,
                    available_count=1,
                    unavailable_count=0,
                    unavailable_reason_counts={},
                    rows=[
                        {
                            "venue_market_id": "sol-up",
                            "asset_id": "100000030",
                            "side": "above",
                            "status": "available",
                            "forecast_minus_mid_bps": 220.0,
                            "buy_gap_bps": -20.0,
                            "sell_gap_bps": 35.0,
                            "uncertainty_margin_bps": 10.0,
                            "positive_after_cost": True,
                            "positive_after_cost_side": "sell",
                            "after_cost_edge_bps": 25.0,
                            "advisory_only": True,
                            "compare_only": True,
                            "not_for_runtime_policy": True,
                            "generates_signals": False,
                            "all_mids_executable_evidence": False,
                        }
                    ],
                ),
            ),
        ]
    ).to_dict()

    assert rollup["schema"] == "hyperliquid_probability_comparison_rollup_v1"
    assert rollup["advisory_only"] is True
    assert rollup["compare_only"] is True
    assert rollup["not_for_runtime_policy"] is True
    assert rollup["generates_signals"] is False
    assert rollup["all_mids_executable_evidence"] is False
    assert rollup["cycle_ids"] == [2, 3]
    assert rollup["artifact_count"] == 2
    assert rollup["evidence_complete"] is True
    assert rollup["row_count"] == 3
    assert rollup["available_count"] == 2
    assert rollup["unavailable_count"] == 1
    assert rollup["unavailable_reason_counts"] == {"missing_probability": 1}
    assert rollup["positive_buy_gap_count"] == 1
    assert rollup["positive_sell_gap_count"] == 1
    assert rollup["positive_after_cost_count"] == 2
    assert rollup["max_after_cost_edge_bps"] == 55.0
    assert rollup["max_forecast_minus_mid_bps"] == 220.0
    assert rollup["max_buy_gap_bps"] == 80.0
    assert rollup["max_sell_gap_bps"] == 35.0
    assert rollup["top_edges"][0]["venue_market_id"] == "sol-up"
    assert rollup["top_edges"][0]["forecast_minus_mid_bps"] == 220.0


def test_probability_comparison_rollup_fail_closes_invalid_artifacts(tmp_path: Path) -> None:
    _write(tmp_path / "hyperliquid-probability-comparison-cycle-1.json", _artifact())
    _write(
        tmp_path / "hyperliquid-probability-comparison-cycle-2.json",
        _artifact(advisory_only=False, unavailable_reason_counts={"missing_executable_book_evidence": 2}),
    )
    _write(tmp_path / "hyperliquid-probability-comparison-cycle-3.json", {"schema": "wrong"})
    _write(tmp_path / "hyperliquid-probability-comparison-cycle-x.json", _artifact())
    _write(tmp_path / "hyperliquid-probability-comparison-cycle-4.json", ["not-object"])

    payload = rollup_hyperliquid_probability_comparison_artifacts(tmp_path).to_dict()

    assert payload["cycle_ids"] == [1, 2, 3, 4]
    assert payload["evidence_complete"] is False
    assert payload["invalid_artifacts_by_cycle"] == {
        "2": ["source_guardrail_violation"],
        "3": ["invalid_schema"],
        "4": ["payload_not_object"],
    }
    assert payload["skipped_artifact_files"] == ["hyperliquid-probability-comparison-cycle-x.json"]
    assert payload["source_guardrail_violation_count"] == 1
    assert payload["row_count"] == 2
    assert payload["unavailable_reason_counts"] == {
        "missing_executable_book_evidence": 2,
        "missing_probability": 1,
    }


def test_probability_comparison_rollup_cli_is_deterministic_and_read_only(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    artifact_path = tmp_path / "hyperliquid-probability-comparison-cycle-10.json"
    _write(artifact_path, _artifact())
    before = artifact_path.read_text(encoding="utf-8")

    first = _run_cli(repo_root, tmp_path, "--latest-n", "1")
    second = _run_cli(repo_root, tmp_path, "--latest-n", "1")

    assert artifact_path.read_text(encoding="utf-8") == before
    assert first.stderr == ""
    assert second.stderr == ""
    assert first.stdout == second.stdout
    payload = json.loads(first.stdout)
    assert payload == rollup_hyperliquid_probability_comparison_artifacts(tmp_path, latest_n=1).to_dict()
    assert payload["cycle_ids"] == [10]
    assert first.stdout == json.dumps(payload, indent=2, sort_keys=True) + "\n"


def test_probability_comparison_rollup_cli_emits_operator_markdown(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    artifact_path = tmp_path / "hyperliquid-probability-comparison-cycle-11.json"
    _write(artifact_path, _artifact())
    before = artifact_path.read_text(encoding="utf-8")

    result = _run_cli(repo_root, tmp_path, "--latest-n", "1", "--format", "markdown")

    assert artifact_path.read_text(encoding="utf-8") == before
    assert result.stderr == ""
    assert result.stdout.startswith("# Hyperliquid probability comparison rollup\n")
    assert "- schema: `hyperliquid_probability_comparison_rollup_v1`" in result.stdout
    assert "- advisory_only: `true`" in result.stdout
    assert "- not_for_runtime_policy: `true`" in result.stdout
    assert "- generates_signals: `false`" in result.stdout
    assert "- cycle_ids: `11`" in result.stdout
    assert "- evidence_complete: `true`" in result.stdout
    assert "- row_count: `2`" in result.stdout
    assert "- positive_buy_gap_count: `1`" in result.stdout
    assert "## Top edges" in result.stdout
    assert "btc-up" in result.stdout
    assert "forecast_minus_mid_bps=`120.0`" in result.stdout


def test_probability_comparison_rollup_fail_closes_empty_selected_window(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]

    payload = rollup_hyperliquid_probability_comparison_artifacts(tmp_path).to_dict()

    assert payload["cycle_ids"] == []
    assert payload["artifact_count"] == 0
    assert payload["evidence_complete"] is False
    assert payload["evidence_issue_counts"] == {"no_artifacts_selected": 1}

    result = subprocess.run(
        [
            sys.executable,
            str(repo_root / "src/reporting/hyperliquid_probability_comparison_rollup.py"),
            str(tmp_path),
            "--strict-evidence",
            "--format",
            "markdown",
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "- evidence_complete: `false`" in result.stdout
    assert "no_artifacts_selected" in result.stdout
    assert "incomplete hyperliquid probability comparison evidence" in result.stderr
