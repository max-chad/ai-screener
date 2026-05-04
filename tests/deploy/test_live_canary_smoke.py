from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_live_canary_smoke_requires_target_runtime_gate_telemetry() -> None:
    script = (REPO_ROOT / "deploy/scripts/live-canary-smoke.sh").read_text(encoding="utf-8")

    assert "'target_adapter_runtime_enabled'" in script
