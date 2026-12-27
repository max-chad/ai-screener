import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
LOCAL_CI = ROOT / "scripts" / "local_ci.sh"
GITIGNORE = ROOT / ".gitignore"


def test_ci_workflow_reserves_self_hosted_runners_for_manual_main_checks() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    gate, matrix = workflow.split("  local-audit-gates-full-matrix:", maxsplit=1)
    assert "runs-on: ubuntu-latest" in gate
    assert "self-hosted" not in gate.split("jobs:", maxsplit=1)[1]
    assert "runs-on: [self-hosted, Linux, X64, ai-screener-ci]" in matrix
    assert "github.ref == 'refs/heads/main'" in matrix
    assert "./scripts/local_ci.sh" in workflow
    assert len(re.findall(r"uses: actions/upload-artifact@[a-f0-9]{40}\b", workflow)) == 2
    assert workflow.count("persist-credentials: false") == workflow.count("uses: actions/checkout@") == 2
    assert workflow.count("/manifest.json") == 2
    assert workflow.count("/manifest.md") == 2
    assert "path: artifacts/local-ci/\n" not in workflow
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
