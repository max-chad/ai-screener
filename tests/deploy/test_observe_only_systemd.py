from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_observe_only_script_forces_safe_mode_and_sanitizes_secret_env() -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_LIVE_ENABLED": "true",
            "AI_SCREENER_KILL_SWITCH": "false",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "false",
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_MARKET_LIMIT": "1",
            "AI_SCREENER_OBSERVE_MARKET_LIMIT": "123",
            "AI_SCREENER_OBSERVE_DISCOVERY_LIMIT": "456",
            "AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT": "78",
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "42",
            "AI_SCREENER_OBSERVE_STORAGE_DIR": "/tmp/observe-storage-test",
            "POLYMARKET_API_KEY": "must-not-survive",
            "POLYMARKET_PRIVATE_KEY": "must-not-survive",
            "POLYMARKET_PASSPHRASE": "must-not-survive",
            "POLYMARKET_L1_PRIVATE_KEY": "must-not-survive",
            "POLYMARKET_TRADER_PRIVATE_KEY": "must-not-survive",
        }
    )

    result = subprocess.run(
        [str(script), "--print-effective-env"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )

    payload = json.loads(result.stdout)
    assert payload["AI_SCREENER_LIVE_ENABLED"] == "false"
    assert payload["AI_SCREENER_KILL_SWITCH"] == "true"
    assert payload["AI_SCREENER_EXECUTOR_DRY_RUN"] == "true"
    assert payload["AI_SCREENER_EXECUTION_MODE"] == "paper"
    assert payload["AI_SCREENER_EXECUTOR_FORCE_BLOCK"] == "true"
    assert payload["AI_SCREENER_MARKET_LIMIT"] == "123"
    assert payload["AI_SCREENER_DISCOVERY_LIMIT"] == "456"
    assert payload["AI_SCREENER_BOOK_PROBE_LIMIT"] == "78"
    assert payload["AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"] == "42"
    assert payload["AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS"] == "42"
    assert payload["AI_SCREENER_RELAXED_PAPER_DISCOVERY_ENABLED"] == "true"
    assert payload["AI_SCREENER_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD"] == "0.60"
    assert payload["AI_SCREENER_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS"] == "500"
    assert payload["AI_SCREENER_STORAGE_DIR"] == "/tmp/observe-storage-test"
    assert payload["AI_SCREENER_ARTIFACTS_DIR"] == "/tmp/observe-storage-test/artifacts"
    assert payload["credential_env_present_after_sanitization"] == []


def test_observe_only_script_defaults_heartbeat_interval_to_ten_minutes() -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.pop("AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS", None)
    env.pop("AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS", None)
    env.update(
        {
            "AI_SCREENER_OBSERVE_MARKET_LIMIT": "123",
            "AI_SCREENER_OBSERVE_DISCOVERY_LIMIT": "456",
            "AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT": "78",
        }
    )

    result = subprocess.run(
        [str(script), "--print-effective-env"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )

    payload = json.loads(result.stdout)
    assert payload["AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"] == "600"
    assert payload["AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS"] == "600"


def test_observe_only_preflight_reports_heartbeat_interval() -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_OBSERVE_MARKET_LIMIT": "123",
            "AI_SCREENER_OBSERVE_DISCOVERY_LIMIT": "456",
            "AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT": "78",
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "17",
        }
    )

    result = subprocess.run(
        [str(script), "--preflight-only"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )

    payload = json.loads(result.stdout)
    assert payload["observe_preflight"] == "passed"
    assert payload["heartbeat_interval_seconds"] == 17


def test_observe_only_systemd_units_are_separate_from_live_canary_timer() -> None:
    service = (ROOT / "deploy" / "systemd" / "ai-screener-observe.service").read_text()
    timer = (ROOT / "deploy" / "systemd" / "ai-screener-observe.timer").read_text()

    assert "Description=AI Screener observe-only evidence collector" in service
    assert "WorkingDirectory=/opt/ai-screener" in service
    assert "EnvironmentFile=-/etc/ai-screener/runner.env" in service
    assert "ExecStart=/opt/ai-screener/deploy/scripts/observe-only-cycle.sh" in service
    assert "StateDirectory=ai-screener-observe" in service
    assert "ReadWritePaths=/var/lib/ai-screener-observe" in service
    assert "Environment=AI_SCREENER_OBSERVE_MARKET_LIMIT=2000" in service
    assert "Environment=AI_SCREENER_OBSERVE_DISCOVERY_LIMIT=150000" in service
    assert "Environment=AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT=2000" in service
    assert "Environment=AI_SCREENER_OBSERVE_RELAXED_PAPER_DISCOVERY_ENABLED=true" in service
    assert "Environment=AI_SCREENER_OBSERVE_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD=0.60" in service
    assert "Environment=AI_SCREENER_OBSERVE_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS=500" in service
    assert "TimeoutStartSec=4h" in service
    assert "ai-screener-cycle.service" not in timer
    assert "Unit=ai-screener-observe.service" in timer
    assert "OnUnitInactiveSec=30min" in timer
    assert "OnUnitActiveSec=" not in timer
    assert "Persistent=true" in timer


def test_observe_only_script_summarizes_cycle_stdout_without_candidate_dump(
    tmp_path: Path,
) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    cycle_stdout = tmp_path / "cycle.json"
    cycle_stdout.write_text(
        json.dumps(
            {
                "cycle_id": 42,
                "scanned_hypotheses": 3,
                "discovery_candidate_rows_seen": 99,
                "discovery_usable_bundle_total": 7,
                "discovery_book_probe_attempts": 8,
                "promoted": 2,
                "monitored": 1,
                "rejected": 0,
                "advisory_forecast_probability_available_count": 4,
                "ev_counterfactual_ev_positive_candidates": 5,
                "forecast_gate_relaxation_score_positive_candidate_count": 6,
                "forecast_gate_relaxation_strict_advisory_segment_count": 1,
                "relaxed_paper_discovery_enabled": True,
                "relaxed_paper_discovery_selected_candidate_count": 7,
                "relaxed_paper_discovery_incremental_observation_count": 8,
                "relaxed_paper_discovery_shadow_pnl_observation_count": 9,
                "shadow_pnl_observation_count": 11,
                "shadow_markout_enriched_prior_observed_markout_count": 12,
                "execution_mode": "paper",
                "executor_dry_run": True,
                "live_allowed": 0,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "candidate_evidence": [{"huge": "payload"}],
            }
        )
    )

    result = subprocess.run(
        [str(script), "--summarize-cycle-output", str(cycle_stdout)],
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=True,
    )

    summary = json.loads(result.stdout)
    assert summary["cycle_id"] == 42
    assert summary["live_submit_attempts_in_cycle"] == 0
    assert summary["relaxed_paper_discovery_selected_candidate_count"] == 7
    assert summary["relaxed_paper_discovery_incremental_observation_count"] == 8
    assert summary["relaxed_paper_discovery_shadow_pnl_observation_count"] == 9
    assert summary["executions_submitted"] == 0
    assert "candidate_evidence" not in summary
    assert "huge" not in result.stdout


def test_observe_only_script_emits_compact_heartbeat_without_candidate_dump(
    tmp_path: Path,
) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    cycle_stdout = tmp_path / "cycle.json"
    cycle_stdout.write_text(
        json.dumps(
            {
                "candidate_evidence": [{"secret": "candidate-payload"}],
                "POLYMARKET_PRIVATE_KEY": "must-not-leak",
            }
        )
    )
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_OBSERVE_MARKET_LIMIT": "123",
            "AI_SCREENER_OBSERVE_DISCOVERY_LIMIT": "456",
            "AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT": "78",
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_OBSERVE_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
            "POLYMARKET_API_KEY": "must-not-survive",
        }
    )

    result = subprocess.run(
        [
            str(script),
            "--emit-heartbeat-once",
            str(cycle_stdout),
            "4242",
            "37",
        ],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )

    assert result.stderr == ""
    heartbeat = json.loads(result.stdout)
    assert heartbeat == {
        "artifacts_dir": str(tmp_path / "artifacts"),
        "book_probe_limit": 78,
        "child_pid": 4242,
        "cycle_stdout_bytes": cycle_stdout.stat().st_size,
        "discovery_limit": 456,
        "elapsed_seconds": 37,
        "enable_live": False,
        "execution_mode": "paper",
        "executor_dry_run": True,
        "executor_force_block": True,
        "kill_switch": True,
        "market_limit": 123,
        "observe_heartbeat": "running",
        "storage_dir": str(tmp_path / "storage"),
    }
    assert "candidate-payload" not in result.stdout
    assert "must-not" not in result.stdout
