from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat_path = Path(f"/proc/{pid}/stat")
    try:
        stat_parts = stat_path.read_text(encoding="utf-8").split()
    except OSError:
        return True
    if len(stat_parts) >= 3 and stat_parts[2] == "Z":
        return False
    return True


def _write_fake_python_for_run_cycle(tmp_path: Path) -> Path:
    fake_python = tmp_path / "fake-python"
    fake_cycle_payload = json.dumps(
        {
            "cycle_id": 77,
            "scanned_hypotheses": 3,
            "promoted": 1,
            "execution_mode": "paper",
            "executor_dry_run": True,
            "live_submit_attempts_in_cycle": 0,
            "executions_submitted": 0,
            "candidate_evidence": [{"secret": "raw-candidate-evidence"}],
        }
    )
    fake_python.write_text(
        "\n".join(
            [
                "#!/usr/bin/env bash",
                "set -euo pipefail",
                'if [[ "${1:-}" == "-m" && "${2:-}" == "src.run_cycle" ]]; then',
                f"  printf '%s\\n' {shlex.quote(fake_cycle_payload)}",
                '  sleep_seconds="${FAKE_RUN_CYCLE_SLEEP_SECONDS:-0}"',
                '  if [[ "$sleep_seconds" != "0" ]]; then',
                '    sleep "$sleep_seconds"',
                "  fi",
                '  exit "${FAKE_RUN_CYCLE_STATUS:-0}"',
                "fi",
                f"exec {shlex.quote(sys.executable)} \"$@\"",
                "",
            ]
        )
    )
    fake_python.chmod(0o755)
    return fake_python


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
            "AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SIZE": "26",
            "AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SLEEP_SECONDS": "0.15",
            "AI_SCREENER_OBSERVE_DECISION_JOURNAL_HISTORY_LIMIT": "2345",
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "37",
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
    assert payload["AI_SCREENER_BOOK_PROBE_CHUNK_SIZE"] == "26"
    assert payload["AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS"] == "0.15"
    assert payload["AI_SCREENER_DECISION_JOURNAL_HISTORY_LIMIT"] == "2345"
    assert payload["AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS"] == "37"
    assert payload["AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS"] == "37"
    assert payload["AI_SCREENER_STORAGE_DIR"] == "/tmp/observe-storage-test"
    assert payload["AI_SCREENER_ARTIFACTS_DIR"] == "/tmp/observe-storage-test/artifacts"
    assert payload["credential_env_present_after_sanitization"] == []


def test_observe_only_effective_env_defaults_heartbeat_interval_to_600() -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.pop("AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS", None)
    env.pop("AI_SCREENER_HEARTBEAT_INTERVAL_SECONDS", None)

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


def test_observe_only_effective_env_enables_public_hyperliquid_observe_by_default() -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED": "false",
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_ENABLED": "true",
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED": "true",
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE": '{"BTC":1}',
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS": "999",
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC": "1234567890",
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT": "0.42",
        }
    )
    env.pop("AI_SCREENER_OBSERVE_HYPERLIQUID_OBSERVE_ENABLED", None)
    env.pop("AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ENABLED", None)
    env.pop("AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED", None)
    env.pop("AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_SPOT_PRICE", None)

    result = subprocess.run(
        [str(script), "--print-effective-env"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )

    payload = json.loads(result.stdout)
    assert payload["AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED"] == "true"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_ENABLED"] == "false"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED"] == "false"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS"] == "0"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE"] == ""
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC"] == ""
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT"] == "0"


def test_observe_only_effective_env_accepts_hyperliquid_probability_observe_overrides() -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_OBSERVE_HYPERLIQUID_OBSERVE_ENABLED": "false",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ENABLED": "true",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED": "true",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS": "12.5",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_SPOT_PRICE": '{"BTC":100000}',
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE": '{"BTC":"manual_probe"}',
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY": '{"BTC":0.55}',
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE": '{"BTC":"manual_vol"}',
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_NOW_TS_UTC": "1234567890",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_NOW_TS_UTC_SOURCE": "fixture_now",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_DRIFT": "0.01",
            "AI_SCREENER_OBSERVE_HYPERLIQUID_PROBABILITY_DRIFT_SOURCE": "fixture_drift",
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
    assert payload["AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED"] == "false"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_ENABLED"] == "true"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED"] == "true"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS"] == "12.5"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE"] == '{"BTC":100000}'
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE"] == '{"BTC":"manual_probe"}'
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY"] == '{"BTC":0.55}'
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE"] == '{"BTC":"manual_vol"}'
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC"] == "1234567890"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC_SOURCE"] == "fixture_now"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT"] == "0.01"
    assert payload["AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT_SOURCE"] == "fixture_drift"


def test_observe_only_preflight_reports_heartbeat_interval(tmp_path: Path) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_OBSERVE_DECISION_JOURNAL_HISTORY_LIMIT": "3456",
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "23",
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
    assert payload["decision_journal_history_limit"] == 3456
    assert payload["heartbeat_interval_seconds"] == 23


def test_observe_only_emit_heartbeat_once_writes_allowlisted_json_to_stderr(
    tmp_path: Path,
) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    cycle_stdout = tmp_path / "cycle.json"
    cycle_stdout.write_text(
        json.dumps(
            {
                "cycle_id": 42,
                "candidate_evidence": [{"secret": "raw-candidate-evidence"}],
                "token": "raw-token-value",
            }
        )
    )
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_OBSERVE_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
            "AI_SCREENER_OBSERVE_MARKET_LIMIT": "12",
            "AI_SCREENER_OBSERVE_DISCOVERY_LIMIT": "34",
            "AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT": "5",
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "23",
            "POLYMARKET_API_KEY": "must-not-survive",
            "POLYMARKET_PRIVATE_KEY": "must-not-survive",
            "POLYMARKET_PASSPHRASE": "must-not-survive",
            "POLYMARKET_L1_PRIVATE_KEY": "must-not-survive",
        }
    )

    result = subprocess.run(
        [str(script), "--emit-heartbeat-once", str(cycle_stdout), "4242", "31"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
    )

    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert set(payload) == {
        "artifacts_dir",
        "book_probe_limit",
        "book_probe_chunk_size",
        "book_probe_chunk_sleep_seconds",
        "child_pid",
        "discovery_limit",
        "elapsed_seconds",
        "enable_live",
        "event",
        "execution_mode",
        "executor_dry_run",
        "executor_force_block",
        "heartbeat_interval_seconds",
        "kill_switch",
        "market_limit",
        "storage_dir",
        "stdout_temp_path",
        "temp_stdout_bytes",
        "type",
    }
    assert payload["event"] == "observe_heartbeat"
    assert payload["type"] == "progress"
    assert payload["elapsed_seconds"] == 31
    assert payload["child_pid"] == 4242
    assert payload["stdout_temp_path"] == str(cycle_stdout)
    assert payload["temp_stdout_bytes"] == cycle_stdout.stat().st_size
    assert payload["storage_dir"] == str(tmp_path / "storage")
    assert payload["artifacts_dir"] == str(tmp_path / "artifacts")
    assert payload["market_limit"] == 12
    assert payload["discovery_limit"] == 34
    assert payload["book_probe_limit"] == 5
    assert payload["book_probe_chunk_size"] == 200
    assert payload["book_probe_chunk_sleep_seconds"] == 0.05
    assert payload["execution_mode"] == "paper"
    assert payload["executor_dry_run"] is True
    assert payload["enable_live"] is False
    assert payload["kill_switch"] is True
    assert payload["executor_force_block"] is True
    assert payload["heartbeat_interval_seconds"] == 23
    assert "raw-candidate-evidence" not in result.stderr
    assert "raw-token-value" not in result.stderr
    assert "must-not-survive" not in result.stderr
    assert "POLYMARKET" not in result.stderr


def test_observe_only_run_emits_heartbeat_to_stderr_and_summary_to_stdout(
    tmp_path: Path,
) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    fake_python = _write_fake_python_for_run_cycle(tmp_path)
    # Freeze wall time without changing the host clock or the lock timestamp.
    fake_date = tmp_path / "date"
    fake_date.write_text(
        '#!/bin/sh\nif [ "$1" = "+%s" ]; then echo 12345; else exec /bin/date "$@"; fi\n'
    )
    fake_date.chmod(0o755)
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{tmp_path}{os.pathsep}{env['PATH']}",
            "AI_SCREENER_PYTHON_BIN": str(fake_python),
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "1",
            "FAKE_RUN_CYCLE_SLEEP_SECONDS": "2",
        }
    )

    result = subprocess.run(
        [str(script), "--run"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
        timeout=10,
    )

    summary = json.loads(result.stdout)
    assert summary["cycle_id"] == 77
    assert summary["observe_output_summarized"] is True
    assert summary["live_submit_attempts_in_cycle"] == 0
    assert summary["executions_submitted"] == 0
    assert "raw-candidate-evidence" not in result.stdout

    stderr_payloads = [
        json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")
    ]
    heartbeats = [
        payload
        for payload in stderr_payloads
        if payload.get("event") == "observe_heartbeat"
    ]
    assert heartbeats
    heartbeat = heartbeats[0]
    assert heartbeat["type"] == "progress"
    assert heartbeat["elapsed_seconds"] >= 1
    assert heartbeat["child_pid"] > 0
    assert heartbeat["temp_stdout_bytes"] > 0
    assert heartbeat["heartbeat_interval_seconds"] == 1
    assert heartbeat["enable_live"] is False
    assert heartbeat["kill_switch"] is True
    assert heartbeat["executor_dry_run"] is True
    assert heartbeat["executor_force_block"] is True
    assert "raw-candidate-evidence" not in result.stderr


def test_observe_only_run_preserves_failed_temp_stdout_and_child_status(
    tmp_path: Path,
) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    fake_python = _write_fake_python_for_run_cycle(tmp_path)
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_PYTHON_BIN": str(fake_python),
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "1",
            "FAKE_RUN_CYCLE_STATUS": "7",
        }
    )

    result = subprocess.run(
        [str(script), "--run"],
        cwd=ROOT,
        env=env,
        check=False,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 7
    assert result.stdout == ""
    match = re.search(r"stdout preserved at (\S+)", result.stderr)
    assert match is not None
    preserved_stdout = Path(match.group(1))
    assert preserved_stdout.exists()
    preserved_payload = json.loads(preserved_stdout.read_text())
    assert preserved_payload["cycle_id"] == 77
    assert preserved_payload["candidate_evidence"][0]["secret"] == "raw-candidate-evidence"


def test_observe_only_run_skips_when_active_lock_owner_is_alive(tmp_path: Path) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    fake_python = _write_fake_python_for_run_cycle(tmp_path)
    storage = tmp_path / "storage"
    storage.mkdir()
    lock_path = storage / ".observe-only-cycle.lock"
    ready_path = tmp_path / "flock-ready"
    holder = subprocess.Popen(
        ["flock", str(lock_path), "bash", "-c", f"touch {shlex.quote(str(ready_path))}; sleep 30"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(50):
            if ready_path.exists():
                break
            subprocess.run([sys.executable, "-c", "import time; time.sleep(0.05)"], check=True)
        assert ready_path.exists()
        (Path(f"{lock_path}.owner")).write_text(f"{holder.pid}\n", encoding="utf-8")

        env = os.environ.copy()
        env.update(
            {
                "AI_SCREENER_PYTHON_BIN": str(fake_python),
                "AI_SCREENER_OBSERVE_STORAGE_DIR": str(storage),
                "FAKE_RUN_CYCLE_STATUS": "9",
            }
        )

        result = subprocess.run(
            [str(script), "--run"],
            cwd=ROOT,
            env=env,
            check=True,
            text=True,
            capture_output=True,
            timeout=10,
        )

        payload = json.loads(result.stdout)
        assert payload == {
            "observe_run_skipped": True,
            "reason": "skipped_due_to_active_observe",
            "lock_dir": str(lock_path),
            "owner_pid": str(holder.pid),
        }
        assert "cycle_id" not in result.stdout
    finally:
        holder.terminate()
        try:
            holder.wait(timeout=5)
        except subprocess.TimeoutExpired:
            holder.kill()
            holder.wait(timeout=5)


def test_observe_only_run_reclaims_dead_lock_owner_and_runs_cycle(tmp_path: Path) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    fake_python = _write_fake_python_for_run_cycle(tmp_path)
    storage = tmp_path / "storage"
    storage.mkdir()
    lock_path = storage / ".observe-only-cycle.lock"
    lock_path.write_text("", encoding="utf-8")
    (Path(f"{lock_path}.owner")).write_text("999999999\n", encoding="utf-8")
    (Path(f"{lock_path}.created_at")).write_text("stale\n", encoding="utf-8")

    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_PYTHON_BIN": str(fake_python),
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(storage),
        }
    )

    result = subprocess.run(
        [str(script), "--run"],
        cwd=ROOT,
        env=env,
        check=True,
        text=True,
        capture_output=True,
        timeout=10,
    )

    summary = json.loads(result.stdout)
    assert summary["cycle_id"] == 77
    assert summary["observe_output_summarized"] is True
    assert lock_path.exists()
    assert not Path(f"{lock_path}.owner").exists()
    assert not Path(f"{lock_path}.created_at").exists()


def test_observe_only_systemd_units_are_separate_from_live_canary_timer() -> None:
    service = (ROOT / "deploy" / "systemd" / "ai-screener-observe.service").read_text()
    timer = (ROOT / "deploy" / "systemd" / "ai-screener-observe.timer").read_text()

    assert "Description=AI Screener observe-only evidence collector" in service
    assert "WorkingDirectory=/opt/ai-screener" in service
    assert "EnvironmentFile=-/etc/ai-screener/runner.env" in service
    assert "ExecStart=/opt/ai-screener/deploy/scripts/observe-only-cycle.sh" in service
    assert "StateDirectory=ai-screener-observe" in service
    assert "AI_SCREENER_OBSERVE_MARKET_LIMIT=1000" in service
    assert "AI_SCREENER_OBSERVE_DISCOVERY_LIMIT=240000" in service
    assert "AI_SCREENER_OBSERVE_BOOK_PROBE_LIMIT=2000" in service
    assert "AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SIZE=200" in service
    assert "AI_SCREENER_OBSERVE_BOOK_PROBE_CHUNK_SLEEP_SECONDS=0.05" in service
    assert "AI_SCREENER_OBSERVE_DECISION_JOURNAL_HISTORY_LIMIT=10000" in service
    assert "ReadWritePaths=/var/lib/ai-screener-observe" in service
    assert "ai-screener-cycle.service" not in timer
    assert "Unit=ai-screener-observe.service" in timer
    assert "OnUnitActiveSec=60min" in timer
    assert "Persistent=true" in timer


def test_observe_only_run_cleans_entire_child_process_group_on_stop(tmp_path: Path) -> None:
    script = ROOT / "deploy" / "scripts" / "observe-only-cycle.sh"
    fake_python = tmp_path / "fake-python-with-grandchild"
    grandchild_pid_path = tmp_path / "grandchild.pid"
    fake_python.write_text(
        "\n".join(
            [
                "#!/usr/bin/env bash",
                "set -euo pipefail",
                'if [[ "${1:-}" == "-m" && "${2:-}" == "src.run_cycle" ]]; then',
                f"  (trap '' TERM; sleep 60) & echo $! > {shlex.quote(str(grandchild_pid_path))}",
                "  wait",
                "fi",
                f"exec {shlex.quote(sys.executable)} \"$@\"",
                "",
            ]
        )
    )
    fake_python.chmod(0o755)
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_PYTHON_BIN": str(fake_python),
            "AI_SCREENER_OBSERVE_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_OBSERVE_HEARTBEAT_INTERVAL_SECONDS": "1",
        }
    )

    proc = subprocess.Popen(
        [str(script), "--run"],
        cwd=ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        for _ in range(50):
            if grandchild_pid_path.exists():
                break
            subprocess.run([sys.executable, "-c", "import time; time.sleep(0.05)"], check=True)
        assert grandchild_pid_path.exists()
        grandchild_pid = int(grandchild_pid_path.read_text().strip())
        assert _pid_is_alive(grandchild_pid)

        proc.terminate()
        stdout, stderr = proc.communicate(timeout=10)

        assert proc.returncode is not None
        assert not _pid_is_alive(grandchild_pid), stderr + stdout
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate(timeout=5)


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
    assert summary["executions_submitted"] == 0
    assert "candidate_evidence" not in summary
    assert "huge" not in result.stdout
