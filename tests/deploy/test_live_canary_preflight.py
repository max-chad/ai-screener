from __future__ import annotations

import json
import os
import subprocess
import sys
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


def _write_fake_python_with_blocked_capability_probe(tmp_path: Path) -> Path:
    fake_python = tmp_path / "fake-python"
    fake_python.write_text(
        '''#!/usr/bin/env python3
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

script = sys.stdin.read()
real_python = os.environ.get("AI_SCREENER_REAL_PYTHON_BIN", sys.executable)
fake_root = Path(os.environ["AI_SCREENER_FAKE_PYTHON_ROOT"])
package_root = fake_root / "src"
(package_root / "live").mkdir(parents=True, exist_ok=True)
(package_root / "signals").mkdir(parents=True, exist_ok=True)
(package_root / "__init__.py").write_text("", encoding="utf-8")
(package_root / "live" / "__init__.py").write_text("", encoding="utf-8")
(package_root / "signals" / "__init__.py").write_text("", encoding="utf-8")
for module in ["run_cycle", "signals/scanner"]:
    target = package_root / f"{module}.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("", encoding="utf-8")
for module in ["polymarket_executor", "polymarket_submitter"]:
    (package_root / "live" / f"{module}.py").write_text("", encoding="utf-8")
(package_root / "live" / "polymarket_capability_probe.py").write_text(
    """
from __future__ import annotations

class Readiness:
    stage = "runtime_control_plane_seeded"
    target_adapter_runtime_enabled = True
    operationally_ready = False
    blockers = ("fake_capability_blocker",)

class Report:
    mode = "target_ready"
    readiness = Readiness()

def probe_polymarket_capabilities(*args, **kwargs):
    return Report()
""",
    encoding="utf-8",
)
env = os.environ.copy()
env["PYTHONPATH"] = str(fake_root)
raise SystemExit(subprocess.run([real_python, "-c", script], cwd=fake_root, env=env).returncode)
''',
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    return fake_python



def test_live_canary_preflight_writes_capability_probe_artifact(tmp_path: Path) -> None:
    artifact_dir = tmp_path / "preflight-artifacts"

    result = _run_preflight(
        _preflight_env(
            AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR=str(artifact_dir),
            AI_SCREENER_PREFLIGHT_ID="unit-preflight",
        )
    )

    artifact_path = artifact_dir / "preflight-unit-preflight.json"
    assert artifact_path.exists()
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["target_adapter_runtime_enabled"] is True
    assert payload["operationally_ready"] is True
    assert payload["blockers"] == []
    assert "[preflight] capability probe artifact:" in result.stdout
    assert str(artifact_path) in result.stdout


def test_live_canary_preflight_reports_target_runtime_capability_probe() -> None:
    result = _run_preflight(_preflight_env())

    assert "[preflight] capability probe: mode=" in result.stdout
    assert "stage=" in result.stdout
    assert "target_adapter_runtime_enabled=True" in result.stdout
    assert "operationally_ready=" in result.stdout
    assert "blockers=" in result.stdout


def test_live_canary_preflight_blocks_target_runtime_enabled_when_capability_probe_blocked_in_dry_run(
    tmp_path: Path,
) -> None:
    fake_python = _write_fake_python_with_blocked_capability_probe(tmp_path)

    result = _run_preflight(
        _preflight_env(
            AI_SCREENER_PYTHON_BIN=str(fake_python),
            AI_SCREENER_REAL_PYTHON_BIN=sys.executable,
            AI_SCREENER_FAKE_PYTHON_ROOT=str(tmp_path / "fake-root"),
            AI_SCREENER_EXECUTOR_DRY_RUN="true",
            AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME="true",
            AI_SCREENER_PREFLIGHT_ARTIFACTS_DIR=str(tmp_path / "blocked-artifacts"),
            AI_SCREENER_PREFLIGHT_ID="blocked-probe",
        ),
        check=False,
    )

    assert result.returncode != 0
    assert "[preflight] capability probe: mode=target_ready" in result.stdout
    assert "target_adapter_runtime_enabled=True" in result.stdout
    assert "operationally_ready=False" in result.stdout
    assert (
        "[preflight] ERROR: target runtime capability probe blocked: fake_capability_blocker"
        in result.stderr
    )

    artifact_path = tmp_path / "blocked-artifacts" / "preflight-blocked-probe.json"
    assert artifact_path.exists()
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["operationally_ready"] is False
    assert payload["blockers"] == ["fake_capability_blocker"]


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
