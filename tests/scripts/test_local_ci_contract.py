from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
LOCAL_CI = ROOT / "scripts" / "local_ci.sh"
GITIGNORE = ROOT / ".gitignore"


def test_ci_workflow_uses_self_hosted_runner_for_default_gate() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "runs-on: [self-hosted, Linux, X64, ai-screener-ci]" in workflow
    assert "./scripts/local_ci.sh" in workflow
    assert "actions/upload-artifact@v4" in workflow
    assert "AI_SCREENER_LIVE_ENABLED: 'false'" in workflow
    assert "AI_SCREENER_EXECUTOR_DRY_RUN: 'true'" in workflow
    assert "AI_SCREENER_KILL_SWITCH: 'true'" in workflow


def test_ci_workflow_keeps_full_matrix_manual_only() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "full_matrix:" in workflow
    assert "github.event_name == 'workflow_dispatch' && inputs.full_matrix == 'true'" in workflow
    assert "python-version: ['3.11', '3.12', '3.13', '3.14']" in workflow


def test_local_ci_manifest_records_reproducibility_and_safety_fields() -> None:
    script = LOCAL_CI.read_text(encoding="utf-8")

    assert "./scripts/audit_gates.sh" in script
    assert "scripts/analyze_money_readiness_snapshot.py" in script
    assert "branch" in script
    assert "head_sha" in script
    assert "python_version" in script
    assert "live_submit_attempts_in_cycle" in script
    assert "executions_submitted" in script
    assert "runner_must_not_load_live_secrets" in script
    assert "remote_url" not in script
    assert "export AI_SCREENER_LIVE_ENABLED=false" in script
    assert "export AI_SCREENER_EXECUTOR_DRY_RUN=true" in script
    assert "export AI_SCREENER_KILL_SWITCH=true" in script
    assert "unset POLYMARKET_PRIVATE_KEY" in script
    assert "POLYMARKET_L1_PRIVATE_KEY" in script
    assert "POLYMARKET_TRADER_PRIVATE_KEY" in script
    assert "POLYMARKET_PASSPHRASE" in script
    assert "LOCAL_CI_RUN_ID" in script
    assert "<<'PY'" in script


def test_local_ci_artifacts_are_ignored() -> None:
    gitignore = GITIGNORE.read_text(encoding="utf-8")

    assert "artifacts/local-ci/" in gitignore
