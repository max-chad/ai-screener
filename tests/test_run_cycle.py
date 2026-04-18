from __future__ import annotations

import json

from src.agents.discovery_agent import Hypothesis
from src.run_cycle import CycleRunnerConfig, _build_hypotheses, run_single_cycle


def test_build_hypotheses_propagates_token_id_from_scan_rows() -> None:
    rows = [
        {
            "id": "h1",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-safe",
            "token_id": "tok-yes",
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["token_id"] == "tok-yes"


def test_run_single_cycle_writes_artifact_and_journal(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "spread-mr:m-safe",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-safe",
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        market_limit=5,
        cycle_id=42,
        enable_live=False,
        kill_switch=True,
        max_order_notional=2.0,
        allowed_markets=("m-safe",),
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 42
    assert summary["proposed"] >= 1
    assert summary["decisions"] == summary["decision_traces"]
    assert summary["journal_entries"] == summary["decisions"]
    assert summary["execution_mode"] == "paper"
    assert summary["executions_reconciled"] == 0
    assert summary["executions_unreconciled"] == 0
    assert summary["executions_kill_switched"] == 0
    assert summary["guard_submit_error_streak"] == 0
    assert summary["guard_reconcile_error_streak"] == 0
    assert "execution_reason_counts" in summary
    assert "live_block_reason_counts" in summary

    artifact_path = config.artifacts_dir / "cycle-42.json"
    assert artifact_path.exists()
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["cycle_id"] == 42
    assert "regime_state" in payload


def test_run_single_cycle_live_canary_dry_run_tracks_execution(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict]) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={"market_id": "m-safe", "token_id": "tok-1", "order_notional": "2"},
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=43,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["execution_mode"] == "live_canary"
    assert summary["executor_dry_run"] is True
    assert summary["executions_dry_run"] >= 1
    assert summary["executions_kill_switched"] == 0
    assert summary["execution_reconciliation_status_counts"] == {}
    assert summary["execution_reason_counts"].get("dry_run", 0) >= 1


def test_run_single_cycle_force_block_reflects_summary(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict]) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={"market_id": "m-safe", "token_id": "tok-1", "order_notional": "2"},
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=44,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="k",
        polymarket_private_key="p",
        executor_force_block=True,
    )

    summary = run_single_cycle(config)

    assert summary["executions_force_blocked"] >= 1
    assert summary["execution_reason_counts"].get("execution_kill_switch_forced", 0) >= 1


def test_run_single_cycle_blocks_execution_below_min_adjusted_score(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict]) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={"market_id": "m-safe", "token_id": "tok-1", "order_notional": "2"},
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.95,
    )

    summary = run_single_cycle(config)

    assert summary["live_allowed"] >= 1
    assert summary["executions_score_blocked"] >= 1
    assert summary["executions_dry_run"] == 0
    assert summary["executions_blocked"] == 0


def test_run_single_cycle_skips_execution_when_live_safety_blocks(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "spread_dislocation_mean_reversion", "market_id": "m-unsafe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict]) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={"market_id": "m-unsafe", "token_id": "tok-1", "order_notional": "2"},
            ),
        )

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=45,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] >= 1
    assert summary["executions_submitted"] == 0
    assert summary["executions_dry_run"] == 0
    assert summary["executions_blocked"] == 0
    assert summary["execution_reason_counts"] == {}
    assert summary["live_block_reason_counts"].get("market_not_allowlisted", 0) >= 1
