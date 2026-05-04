from __future__ import annotations

import os
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def _preflight_env(**overrides: str) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
            "AI_SCREENER_LIVE_ENABLED": "true",
            "AI_SCREENER_KILL_SWITCH": "false",
            "AI_SCREENER_ALLOWED_MARKETS": "test-market",
            "AI_SCREENER_SKIP_NETWORK_CHECK": "true",
            "AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME": "true",
            "AI_SCREENER_MAX_ORDER_NOTIONAL": "1",
            "AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE": "1",
            "AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE": "2",
        }
    )
    env.update(overrides)
    return env


def _run_preflight(
    env: dict[str, str], *, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "deploy/scripts/live-canary-preflight.sh"],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=check,
    )


def test_live_canary_preflight_reports_target_runtime_capability_probe() -> None:
    result = _run_preflight(_preflight_env())

    assert "[preflight] capability probe: mode=" in result.stdout
    assert "stage=" in result.stdout
    assert "target_adapter_runtime_enabled=True" in result.stdout
    assert "operationally_ready=" in result.stdout
    assert "blockers=" in result.stdout


def test_live_canary_preflight_blocks_real_submit_before_secrets_when_target_runtime_disabled() -> (
    None
):
    result = _run_preflight(
        _preflight_env(
            AI_SCREENER_EXECUTOR_DRY_RUN="false",
            AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME="false",
        ),
        check=False,
    )

    assert result.returncode != 0
    assert (
        "[preflight] ERROR: AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME=true "
        "is required when dry_run=false"
    ) in result.stderr
    assert "POLYMARKET_API_KEY" not in result.stderr
