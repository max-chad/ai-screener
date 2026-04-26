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
    assert payload["AI_SCREENER_STORAGE_DIR"] == "/tmp/observe-storage-test"
    assert payload["AI_SCREENER_ARTIFACTS_DIR"] == "/tmp/observe-storage-test/artifacts"
    assert payload["credential_env_present_after_sanitization"] == []


def test_observe_only_systemd_units_are_separate_from_live_canary_timer() -> None:
    service = (ROOT / "deploy" / "systemd" / "ai-screener-observe.service").read_text()
    timer = (ROOT / "deploy" / "systemd" / "ai-screener-observe.timer").read_text()

    assert "Description=AI Screener observe-only evidence collector" in service
    assert "WorkingDirectory=/opt/ai-screener" in service
    assert "EnvironmentFile=-/etc/ai-screener/runner.env" in service
    assert "ExecStart=/opt/ai-screener/deploy/scripts/observe-only-cycle.sh" in service
    assert "StateDirectory=ai-screener-observe" in service
    assert "ReadWritePaths=/var/lib/ai-screener-observe" in service
    assert "ai-screener-cycle.service" not in timer
    assert "Unit=ai-screener-observe.service" in timer
    assert "OnUnitActiveSec=30min" in timer
    assert "Persistent=true" in timer
