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


def test_alpha_factory_status_reports_central_plan_progress_and_next_stage(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    plan_path = Path("docs/plans/2026-05-13-central-alpha-factory-development-plan.md")
    storage = tmp_path / "observe"
    _write_minimal_observe_storage(storage)

    status = build_alpha_factory_status(plan_path=plan_path, observe_storage_dir=storage)

    assert status["schema_version"] == 1
    assert status["central_plan"]["path"] == str(plan_path)
    assert status["central_plan"]["baseline_progress_percent"] == 0.0
    assert status["central_plan"]["current_progress_percent"] == 15.0
    assert status["central_plan"]["completed_stage_weight_percent"] == 5.0
    assert status["central_plan"]["completed_substage_progress_percent"] == 10.0
    assert status["central_plan"]["remaining_iteration_estimate"] == {
        "low": 25,
        "midpoint": 29,
        "high": 31,
    }
    assert status["stage_status"] == {
        "last_completed_stage": "stage_1_clean_observe_loop_and_data_retention_baseline",
        "active_stage": "stage_2_data_coverage_and_exact_equivalence_pipeline",
        "active_substage": "stage_2_1_hyperliquid_observe_correctness_and_telemetry",
        "next_iteration": "Hyperliquid observe correctness and telemetry",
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


def test_alpha_factory_status_cli_outputs_json(tmp_path: Path, capsys) -> None:
    from src.reporting.alpha_factory_status import main

    storage = tmp_path / "observe"
    _write_minimal_observe_storage(storage)

    assert main(["--observe-storage-dir", str(storage), "--indent", "0"]) == 0
    output = capsys.readouterr().out
    payload = json.loads(output)

    assert payload["central_plan"]["current_progress_percent"] == 15.0
    assert payload["stage_status"]["active_substage"] == "stage_2_1_hyperliquid_observe_correctness_and_telemetry"
    assert payload["latest_evidence"]["main_blocker"] == "no_forecast_scorecard_segments"


def test_alpha_factory_status_fails_closed_when_observe_storage_is_missing(tmp_path: Path) -> None:
    from src.reporting.alpha_factory_status import build_alpha_factory_status

    status = build_alpha_factory_status(observe_storage_dir=tmp_path / "missing-observe")

    assert status["central_plan"]["current_progress_percent"] == 15.0
    assert status["latest_evidence"] == {
        "available": False,
        "observe_storage_dir": str(tmp_path / "missing-observe"),
        "main_blocker": "observe_storage_missing_required_file",
        "error": str(tmp_path / "missing-observe" / "decision_journal.jsonl"),
    }
    assert status["safety"]["live_authorized"] is False
    assert status["safety"]["canary_authorized"] is False
