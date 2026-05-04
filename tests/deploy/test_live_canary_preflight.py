from __future__ import annotations

import os
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_live_canary_preflight_reports_target_runtime_capability_probe() -> None:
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

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-preflight.sh"],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )

    assert "[preflight] capability probe: mode=target_ready" in result.stdout
    assert "stage=runtime_control_plane_seeded" in result.stdout
    assert "operationally_ready=True" in result.stdout
    assert "blockers=none" in result.stdout
