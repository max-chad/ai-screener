from __future__ import annotations

import json

from src.run_cycle import CycleRunnerConfig, run_single_cycle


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

    artifact_path = config.artifacts_dir / "cycle-42.json"
    assert artifact_path.exists()
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert payload["cycle_id"] == 42
    assert "regime_state" in payload
