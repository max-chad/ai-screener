from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
import textwrap


ROOT = Path(__file__).resolve().parents[2]


def test_live_canary_preflight_requires_target_runtime_opt_in_before_credentials() -> None:
    script = ROOT / "deploy" / "scripts" / "live-canary-preflight.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_PYTHON_BIN": sys.executable,
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_LIVE_ENABLED": "true",
            "AI_SCREENER_KILL_SWITCH": "false",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "false",
            "AI_SCREENER_ALLOWED_MARKETS": "market-safe",
            "AI_SCREENER_POLYMARKET_ADAPTER_KIND": "target",
            "AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME": "false",
            "AI_SCREENER_SKIP_NETWORK_CHECK": "true",
        }
    )

    result = subprocess.run(
        [str(script)],
        cwd=ROOT,
        env=env,
        check=False,
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0
    assert "AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true is required" in result.stderr
    assert "POLYMARKET_API_KEY is required" not in result.stderr


def test_live_canary_smoke_fails_closed_when_cycle_times_out(tmp_path: Path) -> None:
    fake_python = tmp_path / "python"
    fake_python.write_text(
        textwrap.dedent(
            f"""
            #!/usr/bin/env bash
            set -euo pipefail
            if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "src.run_cycle" ]]; then
              sleep 5
              exit 0
            fi
            exec {sys.executable!r} "$@"
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    script = ROOT / "deploy" / "scripts" / "live-canary-smoke.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_PYTHON_BIN": str(fake_python),
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_LIVE_ENABLED": "true",
            "AI_SCREENER_KILL_SWITCH": "false",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
            "AI_SCREENER_ALLOWED_MARKETS": "market-safe",
            "AI_SCREENER_SKIP_NETWORK_CHECK": "true",
            "AI_SCREENER_CANARY_SMOKE_TIMEOUT_SECONDS": "1",
            "AI_SCREENER_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
        }
    )

    result = subprocess.run(
        [str(script)],
        cwd=ROOT,
        env=env,
        check=False,
        text=True,
        capture_output=True,
        timeout=4,
    )


    assert result.returncode == 124
    assert "run_cycle timed out after 1s" in result.stderr
    assert "live_submit_attempts" in result.stderr


def test_live_canary_smoke_accepts_core_safety_output_without_stale_allowlist_keys(tmp_path: Path) -> None:
    fake_python = tmp_path / "python"
    fake_python.write_text(
        textwrap.dedent(
            f"""
            #!/usr/bin/env bash
            set -euo pipefail
            if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "src.run_cycle" ]]; then
              mkdir -p "$AI_SCREENER_ARTIFACTS_DIR"
              printf '{{}}\n' > "$AI_SCREENER_ARTIFACTS_DIR/cycle-$AI_SCREENER_CYCLE_ID.json"
              printf '%s\n' '{{"execution_mode":"live_canary","executor_dry_run":true,"executor_max_live_submits_per_cycle":3,"executor_max_live_notional_per_cycle":5.0,"live_submit_attempts_in_cycle":0,"live_submit_notional_attempted":0.0,"executions_submitted":0,"executions_dry_run":0,"executions_blocked":0,"executions_side_blocked":0,"executions_cycle_cap_blocked":0,"live_allowed":0,"live_blocked":0}}'
              exit 0
            fi
            exec {sys.executable!r} "$@"
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    script = ROOT / "deploy" / "scripts" / "live-canary-smoke.sh"
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_PYTHON_BIN": str(fake_python),
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_LIVE_ENABLED": "true",
            "AI_SCREENER_KILL_SWITCH": "false",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
            "AI_SCREENER_ALLOWED_MARKETS": "market-safe",
            "AI_SCREENER_SKIP_NETWORK_CHECK": "true",
            "AI_SCREENER_STORAGE_DIR": str(tmp_path / "storage"),
            "AI_SCREENER_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
            "AI_SCREENER_CYCLE_ID": "123456",
        }
    )

    result = subprocess.run(
        [str(script)],
        cwd=ROOT,
        env=env,
        check=False,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert "[smoke] smoke passed" in result.stdout
