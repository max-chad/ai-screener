from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_secret_scan(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "secret_scan.py"), *args],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


def test_secret_scan_catches_provider_bearer_jwt_polymarket_and_high_entropy(tmp_path: Path) -> None:
    sample = tmp_path / "leaks.txt"
    sample.write_text(
        "\n".join(
            [
                "OPENAI_API_KEY=sk-proj-" + "A" * 40,
                "ANTHROPIC_API_KEY=sk-ant-" + "B" * 40,
                "Authorization: Bearer " + "C" * 36,
                "jwt=eyJ" + "a" * 16 + "." + "b" * 16 + "." + "c" * 16,
                "POLYMARKET_PRIVATE_KEY=0x" + "1" * 64,
                '{"apiKey":"pm-key","secret":"' + "D" * 40 + '"}',
                "service_secret=" + "E1f2G3h4I5j6K7l8M9n0P1q2R3s4T5u6V7w8X9y0",
            ]
        ),
        encoding="utf-8",
    )

    result = _run_secret_scan(str(sample))
    assert result.returncode == 1, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    kinds = {finding["kind"] for finding in payload["findings"]}
    assert {
        "openai_api_key",
        "anthropic_api_key",
        "generic_bearer_token",
        "jwt",
        "polymarket_hex_private_key",
        "polymarket_credential_json",
        "high_entropy_secret_assignment",
    } <= kinds
    assert all(finding["redacted"] is True for finding in payload["findings"])


def test_secret_scan_generated_output_report_includes_scope_archive_and_redaction_metadata(tmp_path: Path) -> None:
    artifact = tmp_path / "report.json"
    artifact.write_text('{"ok": true}\n', encoding="utf-8")
    archive = tmp_path / "bundle.tar"
    archive.write_text("bundle", encoding="utf-8")

    result = _run_secret_scan("--generated-output", "--archive-path", str(archive), "--deleted-artifact-count", "3", str(artifact))

    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["secret_scan_passed"] is True
    assert payload["generated_output_scan"] is True
    assert payload["scan_scope"] == [str(artifact)]
    assert payload["finding_count"] == 0
    assert payload["redaction_status"] == "no_findings"
    assert payload["archive_path"] == str(archive)
    assert payload["archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert payload["deleted_artifact_count"] == 3


def test_ci_workflow_runs_local_audit_gates_across_python_compatibility_matrix() -> None:
    workflow = ROOT / ".github" / "workflows" / "ci.yml"
    text = workflow.read_text(encoding="utf-8")
    assert "pull_request:" in text
    assert "strategy:" in text
    assert "fail-fast: false" in text
    assert "python-version: ['3.11', '3.12', '3.13', '3.14']" in text
    assert "python-version: ${{ matrix.python-version }}" in text
    assert "continue-on-error" not in text
    assert "python -m pip install -e '.[dev]'" in text
    assert "./scripts/audit_gates.sh" in text


def test_python_314_migration_plan_preserves_baseline_and_forbids_data_loss() -> None:
    plan = (ROOT / "docs" / "plans" / "2026-05-14-python-314-migration-plan.md").read_text(encoding="utf-8")
    assert "Python 3.14" in plan
    assert "keep Python 3.11 green" in plan
    assert "no artifact deletion" in plan
    assert "no schema rewrite" in plan
    assert "Premortem" in plan
    assert "rollback" in plan
    assert "advisory-only" in plan


def test_operator_docs_block_live_and_split_restricted_credentials() -> None:
    ops = (ROOT / "docs" / "runbooks" / "mvp-ops.md").read_text(encoding="utf-8")
    appendix = (ROOT / "docs" / "runbooks" / "live-credential-restricted-appendix.md").read_text(encoding="utf-8")

    assert "Canary/live blocked by default" in ops
    assert "separate runtime/canary safety PR" in ops
    assert "AI_SCREENER_EXECUTOR_DRY_RUN=true" in ops
    assert "live-credential-restricted-appendix.md" in ops
    assert "POLYMARKET_API_KEY=***" not in ops
    assert "POLYMARKET_PRIVATE_KEY=***" not in ops

    assert "restricted / blocked" in appendix
    assert "POLYMARKET_API_KEY=[REDACTED]" in appendix
    assert "POLYMARKET_PRIVATE_KEY=[REDACTED]" in appendix
    assert "python scripts/secret_scan.py --generated-output" in appendix
