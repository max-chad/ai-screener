from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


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
