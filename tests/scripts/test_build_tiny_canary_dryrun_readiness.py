from __future__ import annotations

from pathlib import Path

from scripts.build_tiny_canary_dryrun_readiness import build_tiny_canary_dryrun_readiness


ROOT = Path(__file__).resolve().parents[2]
SDK_MODULES = {
    "py_clob_client.client",
    "py_clob_client.signer",
    "py_clob_client.clob_types",
}


def _importer_for(available: set[str]):
    def import_module(name: str) -> object:
        if name not in available:
            raise ModuleNotFoundError(name)
        return object()

    return import_module


def test_tiny_canary_dryrun_readiness_passes_with_safe_defaults_and_capability_probe() -> None:
    payload = build_tiny_canary_dryrun_readiness(
        ROOT,
        env={
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_LIVE_ENABLED": "false",
            "AI_SCREENER_KILL_SWITCH": "true",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
        },
        importer=_importer_for(SDK_MODULES),
    )

    assert payload["ready"] is True
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["runtime_policy_changed"] is False
    assert payload["separate_pr_required"] is True
    assert payload["explicit_user_approval_required_before_live"] is True
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False
    assert payload["safety_defaults"] == {
        "execution_mode": "live_canary",
        "live_enabled": False,
        "kill_switch": True,
        "executor_dry_run": True,
        "ready": True,
        "blockers": [],
    }
    assert payload["capability_probe"]["readiness"]["operationally_ready"] is True
    assert payload["runbook"]["available"] is True
    assert payload["readiness_command"].startswith("AI_SCREENER_EXECUTOR_DRY_RUN=true")
    assert payload["dry_run_smoke_command"] is None
    assert "does not relax that gate" in payload["dry_run_smoke_blocked_reason"]


def test_tiny_canary_dryrun_readiness_blocks_live_or_kill_switch_off_settings() -> None:
    payload = build_tiny_canary_dryrun_readiness(
        ROOT,
        env={
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_LIVE_ENABLED": "true",
            "AI_SCREENER_KILL_SWITCH": "false",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "false",
        },
        importer=_importer_for(SDK_MODULES),
    )

    assert payload["ready"] is False
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False
    assert payload["safety_defaults"]["blockers"] == [
        "live_enabled_must_remain_false_for_b1",
        "kill_switch_must_remain_on_for_b1",
        "executor_dry_run_must_remain_true_for_b1",
    ]


def test_tiny_canary_dryrun_readiness_blocks_missing_capability_probe() -> None:
    payload = build_tiny_canary_dryrun_readiness(
        ROOT,
        env={
            "AI_SCREENER_EXECUTION_MODE": "live_canary",
            "AI_SCREENER_LIVE_ENABLED": "false",
            "AI_SCREENER_KILL_SWITCH": "true",
            "AI_SCREENER_EXECUTOR_DRY_RUN": "true",
        },
        importer=_importer_for(set()),
    )

    assert payload["ready"] is False
    assert "capability_probe_not_operationally_ready" in payload["blockers"]
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False
