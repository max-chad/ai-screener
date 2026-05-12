import json
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def test_observe_analytics_report_summarizes_decisions_shadow_and_latest_artifact(tmp_path: Path) -> None:
    from src.reporting.observe_analytics import build_observe_analytics_report

    storage = tmp_path / "observe"
    artifacts = storage / "artifacts"
    artifacts.mkdir(parents=True)
    _write_jsonl(
        storage / "decision_journal.jsonl",
        [
            {
                "cycle_id": 1,
                "decision_ts": 100.0,
                "market_id": "m1",
                "market_title": "Alpha market",
                "family": "orderbook_imbalance_reversion",
                "decision": "promote",
                "live_allowed": False,
                "live_reason": "live_trading_disabled,kill_switch_enabled",
                "validation_score": 0.91,
                "forecast_probability": 0.0,
                "hybrid_probability": 0.0,
                "ev": 0.0,
                "edge_bps": 0.0,
                "spread_bps": 1000.0,
                "book_depth_notional": 250.0,
            },
            {
                "cycle_id": 2,
                "decision_ts": 200.0,
                "market_id": "m2",
                "market_title": "Beta market",
                "family": "spread_dislocation_mean_reversion",
                "decision": "reject",
                "live_allowed": False,
                "live_reason": "not_promoted_for_live",
                "validation_score": 0.25,
                "forecast_probability": 0.0,
                "hybrid_probability": 0.0,
                "spread_bps": 25.0,
                "book_depth_notional": 10.0,
            },
        ],
    )
    _write_jsonl(
        storage / "shadow_trade_observations.jsonl",
        [
            {
                "cycle_id": 1,
                "family": "orderbook_imbalance_reversion",
                "market_id": "m1",
                "market_title": "Alpha market",
                "trade_side": "buy",
                "observation_status": "observed",
                "requested_notional": 1.0,
                "executable_notional": 1.0,
                "net_entry_edge_bps": -100.0,
                "spread_slippage_bps": 100.0,
                "markout_30m_bps": 20.0,
                "markout_status_by_horizon": {"30m": "observed"},
            },
            {
                "cycle_id": 2,
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m2",
                "market_title": "Beta market",
                "trade_side": "sell",
                "observation_status": "observed",
                "requested_notional": 2.0,
                "executable_notional": 1.0,
                "net_entry_edge_bps": -300.0,
                "spread_slippage_bps": 300.0,
                "markout_30m_bps": -40.0,
                "markout_status_by_horizon": {"30m": "observed"},
            },
            {
                "cycle_id": 2,
                "family": "semantic_resolution_risk_monitor",
                "observation_status": "blocked",
                "blocked_reasons": ["monitor_only_family"],
            },
        ],
    )
    (artifacts / "cycle-1.json").write_text(json.dumps({"cycle_id": 1}), encoding="utf-8")
    (artifacts / "cycle-2.json").write_text(
        json.dumps(
            {
                "cycle_id": 2,
                "execution_mode": "paper",
                "executor_dry_run": True,
                "live_submit_attempts_in_cycle": 0,
                "executions_submitted": 0,
                "monetization_candidate_live_canary_segments": [],
                "monetization_positive_watch_segments": [],
                "monetization_noisy_monitor_segments": ["family:orderbook_imbalance_reversion"],
                "monetization_live_readiness_blockers": ["kill_switch_enabled"],
            }
        ),
        encoding="utf-8",
    )

    report = build_observe_analytics_report(storage)

    assert report["schema_version"] == 1
    assert report["decision_summary"]["row_count"] == 2
    assert report["decision_summary"]["unique_market_count"] == 2
    assert report["decision_summary"]["high_score_blocked_count"] == 1
    assert report["decision_summary"]["family_counts"] == {
        "orderbook_imbalance_reversion": 1,
        "spread_dislocation_mean_reversion": 1,
    }
    assert report["shadow_summary"]["row_count"] == 3
    assert report["shadow_summary"]["trade_candidate_count"] == 2
    assert report["shadow_summary"]["blocked_count"] == 1
    assert report["shadow_summary"]["markout_summary"]["30m"]["count"] == 2
    assert report["shadow_summary"]["markout_summary"]["30m"]["mean_bps"] == -10.0
    assert report["shadow_summary"]["family_rollups"][0]["family"] == "orderbook_imbalance_reversion"
    assert report["latest_cycle"]["cycle_id"] == 2
    assert report["safety_summary"]["executions_submitted"] == 0
    assert report["safety_summary"]["live_readiness_blockers"] == ["kill_switch_enabled"]


def test_observe_analytics_report_fails_closed_on_missing_storage(tmp_path: Path) -> None:
    from src.reporting.observe_analytics import build_observe_analytics_report

    try:
        build_observe_analytics_report(tmp_path / "missing")
    except FileNotFoundError as exc:
        assert "decision_journal.jsonl" in str(exc)
    else:
        raise AssertionError("missing storage should fail closed")
