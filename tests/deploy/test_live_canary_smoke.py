from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_live_canary_smoke_requires_target_runtime_gate_telemetry() -> None:
    script = (REPO_ROOT / "deploy/scripts/live-canary-smoke.sh").read_text(encoding="utf-8")

    assert "'target_adapter_runtime_enabled'" in script


def _smoke_env(
    tmp_path: Path,
    *,
    include_artifact_target_runtime: bool = True,
    artifact_target_runtime_enabled: bool = True,
    required_preflight_artifact: Path | None = None,
    canary_evidence_manifest: Path | None = None,
) -> dict[str, str]:
    env = {
        **os.environ,
        "AI_SCREENER_PYTHON_BIN": str(_write_fake_python(tmp_path)),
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
        "AI_SCREENER_STORAGE_DIR": str(tmp_path / "storage"),
        "AI_SCREENER_ARTIFACTS_DIR": str(tmp_path / "artifacts"),
        "AI_SCREENER_CYCLE_ID": "12345",
        "AI_SCREENER_FAKE_ARTIFACT_INCLUDE_TARGET_RUNTIME": (
            "true" if include_artifact_target_runtime else "false"
        ),
        "AI_SCREENER_FAKE_ARTIFACT_TARGET_RUNTIME_ENABLED": (
            "true" if artifact_target_runtime_enabled else "false"
        ),
    }
    if required_preflight_artifact is not None:
        env["AI_SCREENER_REQUIRED_PREFLIGHT_ARTIFACT"] = str(required_preflight_artifact)
    if canary_evidence_manifest is not None:
        env["AI_SCREENER_CANARY_EVIDENCE_MANIFEST"] = str(canary_evidence_manifest)
    return env


def _write_fake_python(tmp_path: Path) -> Path:
    fake_python = tmp_path / "fake-python"
    real_python = sys.executable
    fake_python.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "src.run_cycle" ]]; then
  artifact_dir="${{AI_SCREENER_ARTIFACTS_DIR:?}}"
  cycle_id="${{AI_SCREENER_CYCLE_ID:?}}"
  mkdir -p "$artifact_dir"
  artifact_path="$artifact_dir/cycle-$cycle_id.json"
  output_payload='{{"execution_mode":"live_canary","executor_dry_run":true,"target_adapter_runtime_enabled":true,"executor_max_live_submits_per_cycle":1,"executor_max_live_notional_per_cycle":2,"live_submit_attempts_in_cycle":0,"live_submit_notional_attempted":0,"executions_submitted":0,"executions_dry_run":0,"executions_blocked":0,"executions_side_blocked":0,"executions_cycle_cap_blocked":0,"live_allowed":0,"live_blocked":0,"promoted_live_allow_rate":0,"allowlist_block_market_counts":{{}},"allowlist_block_top_markets":[]}}'
  if [[ "${{AI_SCREENER_FAKE_ARTIFACT_INCLUDE_TARGET_RUNTIME:-true}}" == "true" ]]; then
    if [[ "${{AI_SCREENER_FAKE_ARTIFACT_TARGET_RUNTIME_ENABLED:-true}}" == "true" ]]; then
      target_line=', "target_adapter_runtime_enabled": true'
    else
      target_line=', "target_adapter_runtime_enabled": false'
    fi
  else
    target_line=''
  fi

  printf '%s\n' "$output_payload"
  printf '{{"execution_mode":"live_canary","executor_dry_run":true%s,"executor_max_live_submits_per_cycle":1,"executor_max_live_notional_per_cycle":2,"live_submit_attempts_in_cycle":0,"live_submit_notional_attempted":0,"executions_submitted":0,"executions_dry_run":0,"executions_blocked":0,"executions_side_blocked":0,"executions_cycle_cap_blocked":0,"live_allowed":0,"live_blocked":0,"promoted_live_allow_rate":0,"allowlist_block_market_counts":{{}},"allowlist_block_top_markets":[]}}\n' "$target_line" > "$artifact_path"
  exit 0
fi
exec {real_python!r} "$@"
""",
        encoding="utf-8",
    )
    fake_python.chmod(0o755)
    return fake_python


def test_live_canary_smoke_validates_target_runtime_gate_in_cycle_artifact(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert "[smoke] smoke passed" in result.stdout


def test_live_canary_smoke_fails_when_cycle_artifact_omits_target_runtime_gate(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, include_artifact_target_runtime=False),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "[smoke] missing keys in artifact" in result.stderr + result.stdout
    assert "target_adapter_runtime_enabled" in result.stderr + result.stdout


def test_live_canary_smoke_fails_when_cycle_artifact_mismatches_target_runtime_gate(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, artifact_target_runtime_enabled=False),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "[smoke] artifact key mismatch" in result.stderr + result.stdout
    assert "target_adapter_runtime_enabled" in result.stderr + result.stdout



def _write_preflight_artifact(
    path: Path,
    *,
    target_adapter_runtime_enabled: bool = True,
    operationally_ready: bool = True,
    blockers: list[str] | None = None,
    include_schema_version: bool = True,
    advisory_only: bool = True,
    not_for_runtime_policy: bool = True,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "advisory_only": advisory_only,
        "not_for_runtime_policy": not_for_runtime_policy,
        "mode": "target_ready",
        "stage": "runtime_control_plane_seeded",
        "target_adapter_runtime_enabled": target_adapter_runtime_enabled,
        "operationally_ready": operationally_ready,
        "blockers": blockers or [],
    }
    if include_schema_version:
        payload["schema_version"] = 1
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def test_live_canary_smoke_validates_required_preflight_artifact(tmp_path: Path) -> None:
    preflight_artifact = tmp_path / "preflight" / "preflight-smoke.json"
    _write_preflight_artifact(preflight_artifact)

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, required_preflight_artifact=preflight_artifact),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert f"[smoke] preflight artifact: {preflight_artifact}" in result.stdout


def test_live_canary_smoke_fails_when_required_preflight_artifact_is_blocked(tmp_path: Path) -> None:
    preflight_artifact = tmp_path / "preflight" / "preflight-blocked.json"
    _write_preflight_artifact(
        preflight_artifact,
        operationally_ready=False,
        blockers=["fake_capability_blocker"],
    )

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, required_preflight_artifact=preflight_artifact),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "[smoke] preflight artifact not operationally ready" in result.stderr + result.stdout
    assert "fake_capability_blocker" in result.stderr + result.stdout


def test_live_canary_smoke_fails_when_required_preflight_artifact_mismatches_target_runtime(
    tmp_path: Path,
) -> None:
    preflight_artifact = tmp_path / "preflight" / "preflight-mismatch.json"
    _write_preflight_artifact(preflight_artifact, target_adapter_runtime_enabled=False)

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, required_preflight_artifact=preflight_artifact),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "[smoke] preflight artifact target_adapter_runtime_enabled mismatch" in result.stderr + result.stdout


def test_live_canary_smoke_generates_and_requires_same_run_preflight_artifact_by_default(
    tmp_path: Path,
) -> None:
    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path),
        text=True,
        capture_output=True,
        check=False,
    )

    expected_preflight_artifact = tmp_path / "artifacts" / "preflight-12345.json"
    assert result.returncode == 0, result.stderr + result.stdout
    assert expected_preflight_artifact.exists()
    assert f"[preflight] capability probe artifact: {expected_preflight_artifact}" in result.stdout
    assert f"[smoke] preflight artifact: {expected_preflight_artifact}" in result.stdout


def test_live_canary_smoke_writes_validated_evidence_manifest(tmp_path: Path) -> None:
    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path),
        text=True,
        capture_output=True,
        check=False,
    )

    manifest_path = tmp_path / "artifacts" / "canary-evidence-12345.json"
    assert result.returncode == 0, result.stderr + result.stdout
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["advisory_only"] is True
    assert manifest["not_for_runtime_policy"] is True
    assert manifest["cycle_id"] == 12345
    assert manifest["preflight_artifact_path"].endswith("preflight-12345.json")
    assert manifest["cycle_artifact_path"].endswith("cycle-12345.json")
    assert manifest["preflight_operationally_ready"] is True
    assert manifest["target_adapter_runtime_enabled"] is True
    assert manifest["cycle_artifact_validated"] is True
    assert manifest["preflight_artifact_validated"] is True
    assert f"[smoke] evidence manifest: {manifest_path}" in result.stdout


def test_live_canary_smoke_writes_evidence_manifest_to_operator_path(tmp_path: Path) -> None:
    manifest_path = tmp_path / "operator-reviewed" / "canary-evidence.json"

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, canary_evidence_manifest=manifest_path),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr + result.stdout
    assert manifest_path.exists()
    assert f"[smoke] evidence manifest: {manifest_path}" in result.stdout


def test_live_canary_smoke_fails_when_required_preflight_artifact_omits_schema_version(
    tmp_path: Path,
) -> None:
    preflight_artifact = tmp_path / "preflight" / "preflight-missing-schema.json"
    _write_preflight_artifact(preflight_artifact, include_schema_version=False)

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, required_preflight_artifact=preflight_artifact),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "[smoke] preflight artifact missing keys" in result.stderr + result.stdout
    assert "schema_version" in result.stderr + result.stdout


def test_live_canary_smoke_fails_when_required_preflight_artifact_is_runtime_policy(
    tmp_path: Path,
) -> None:
    preflight_artifact = tmp_path / "preflight" / "preflight-runtime-policy.json"
    _write_preflight_artifact(preflight_artifact, not_for_runtime_policy=False)

    result = subprocess.run(
        ["bash", "deploy/scripts/live-canary-smoke.sh"],
        cwd=REPO_ROOT,
        env=_smoke_env(tmp_path, required_preflight_artifact=preflight_artifact),
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "[smoke] preflight artifact must be advisory-only evidence" in result.stderr + result.stdout
