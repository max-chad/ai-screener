from __future__ import annotations

import argparse
import json
from types import MappingProxyType, SimpleNamespace

import pytest

from src.agents.discovery_agent import Hypothesis
from src.live.polymarket_executor import ExecutionRequest, ExecutionResult
from src.storage import DecisionJournalEntry, JsonlStorage
from src.run_cycle import (
    CycleRunnerConfig,
    _build_hypotheses,
    _build_runtime_drift_metrics,
    _build_runtime_regime_metrics,
    _load_managed_inventory_positions,
    _safe_float,
    _select_auto_allowlist_markets,
    apply_cli_overrides,
    load_config_from_env,
    run_single_cycle,
)
from src.validation.feedback import FeedbackStats, FeedbackSummary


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


def test_build_hypotheses_propagates_directional_metadata_from_scan_rows() -> None:
    rows = [
        {
            "id": "h1",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-safe",
            "token_id": "tok-yes",
            "trade_side": "sell",
            "reference_price": 0.61,
            "signal_strength": 0.73,
            "liquidity_score": 0.55,
            "volume": 4321,
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["trade_side"] == "sell"
    assert built[0].metadata["reference_price"] == "0.61"
    assert built[0].metadata["signal_strength"] == "0.73"
    assert built[0].metadata["liquidity_score"] == "0.55"
    assert built[0].metadata["volume"] == "4321"


def test_build_hypotheses_propagates_semantic_market_metadata() -> None:
    rows = [
        {
            "id": "h-sem",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-sem",
            "token_id": "tok-sem",
            "slug": "market-sem",
            "question": "Will X happen?",
            "rules_text": "Rule text",
            "resolution_source": "Official source",
            "end_date": "2026-05-01T00:00:00Z",
            "event_id": "e-sem",
            "event_slug": "event-sem",
            "event_title": "Event title",
            "neg_risk": True,
            "neg_risk_augmented": False,
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["market_slug"] == "market-sem"
    assert built[0].metadata["question"] == "Will X happen?"
    assert built[0].metadata["rules_text"] == "Rule text"
    assert built[0].metadata["resolution_source"] == "Official source"
    assert built[0].metadata["end_date"] == "2026-05-01T00:00:00Z"
    assert built[0].metadata["event_id"] == "e-sem"
    assert built[0].metadata["event_slug"] == "event-sem"
    assert built[0].metadata["event_title"] == "Event title"
    assert built[0].metadata["neg_risk"] == "true"
    assert built[0].metadata["neg_risk_augmented"] == "false"


def test_build_hypotheses_fail_closes_semantic_risk_blocked_rows() -> None:
    rows = [
        {
            "id": "h-risk",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-risk",
            "token_id": "tok-risk",
            "trade_side": "buy",
            "signal_strength": 0.95,
            "semantic_risk_score": 0.82,
            "semantic_risk_level": "blocked",
            "semantic_risk_flags": ["rules_missing", "resolution_source_missing"],
            "semantic_risk_blocked": True,
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].confidence == 0.0
    assert built[0].metadata["semantic_risk_score"] == "0.82"
    assert built[0].metadata["semantic_risk_level"] == "blocked"
    assert built[0].metadata["semantic_risk_flags"] == "rules_missing,resolution_source_missing"
    assert built[0].metadata["semantic_risk_blocked"] == "true"



def test_build_hypotheses_propagates_claim_graph_metadata() -> None:
    rows = [
        {
            "id": "h-graph",
            "family": "oracle_lag_update_lag",
            "market_id": "m-graph",
            "token_id": "tok-graph",
            "claim_cluster_id": "event:e-fed",
            "claim_graph_peer_count": 2,
            "claim_graph_peer_market_ids": ["m-peer-a", "m-peer-b"],
            "claim_graph_flags": ["event_cluster_multi_market", "event_cluster_neg_risk"],
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["claim_cluster_id"] == "event:e-fed"
    assert built[0].metadata["claim_graph_peer_count"] == "2"
    assert built[0].metadata["claim_graph_peer_market_ids"] == "m-peer-a,m-peer-b"
    assert built[0].metadata["claim_graph_flags"] == "event_cluster_multi_market,event_cluster_neg_risk"



def test_build_hypotheses_caps_monitor_only_structural_rows_below_promote_threshold() -> None:
    rows = [
        {
            "id": "h-struct",
            "family": "structural_complementary_action_monitor",
            "market_id": "m-struct",
            "token_id": "tok-struct",
            "monitor_only": True,
            "signal_strength": 0.95,
            "claim_relation_count": 2,
            "claim_relation_peer_market_ids": ["m-peer-a", "m-peer-b"],
            "claim_relation_types": ["complementary_action"],
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].confidence < 0.8
    assert built[0].metadata["monitor_only"] == "true"
    assert built[0].metadata["trade_side"] == ""



def test_build_hypotheses_propagates_structural_gap_metadata() -> None:
    rows = [
        {
            "id": "h-struct-gap",
            "family": "structural_threshold_ladder_monitor",
            "market_id": "m-gap",
            "token_id": "tok-gap",
            "monitor_only": True,
            "signal_strength": 0.91,
            "structural_gap_bps": 1100.0,
            "structural_gap_peer_market_ids": ["m-peer"],
            "structural_opportunity_score": 0.736,
            "structural_opportunity_rank": 1,
            "structural_dislocation_case": "strict_threshold_overpriced",
            "structural_dislocation_summary": "stricter threshold priced above looser threshold",
            "structural_trade_template": "sell_strict_buy_loose_threshold",
            "structural_anchor_market_ids": ["m-peer"],
            "structural_net_edge_bps": 980.0,
            "claim_relation_count": 1,
            "claim_relation_peer_market_ids": ["m-peer"],
            "claim_relation_types": ["threshold_ladder"],
            "rule": [],
        }
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 1
    assert built[0].metadata["structural_gap_bps"] == "1100"
    assert built[0].metadata["structural_gap_peer_market_ids"] == "m-peer"
    assert built[0].metadata["structural_opportunity_score"] == "0.736"
    assert built[0].metadata["structural_opportunity_rank"] == "1"
    assert built[0].metadata["structural_dislocation_case"] == "strict_threshold_overpriced"
    assert built[0].metadata["structural_dislocation_summary"] == "stricter threshold priced above looser threshold"
    assert built[0].metadata["structural_trade_template"] == "sell_strict_buy_loose_threshold"
    assert built[0].metadata["structural_anchor_market_ids"] == "m-peer"
    assert built[0].metadata["structural_net_edge_bps"] == "980"
    assert "structural_gap_bps=1100" in built[0].rationale
    assert "structural_opportunity_score=0.736" in built[0].rationale
    assert "structural_opportunity_rank=1" in built[0].rationale
    assert "structural_dislocation_case=strict_threshold_overpriced" in built[0].rationale
    assert "structural_net_edge_bps=980" in built[0].rationale


def test_build_hypotheses_uses_scan_order_notional_with_safe_fallback() -> None:
    rows = [
        {
            "id": "h-custom",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-custom",
            "token_id": "tok-custom",
            "trade_side": "buy",
            "order_notional": "0.75",
            "rule": [],
        },
        {
            "id": "h-invalid",
            "family": "spread_dislocation_mean_reversion",
            "market_id": "m-invalid",
            "token_id": "tok-invalid",
            "trade_side": "buy",
            "order_notional": "0",
            "rule": [],
        },
    ]

    built = _build_hypotheses(rows)

    assert len(built) == 2
    assert built[0].metadata["order_notional"] == "0.75"
    assert built[1].metadata["order_notional"] == "1"


def test_runtime_drift_metrics_use_unique_actionable_markets_for_realized_edge() -> None:
    hypotheses = tuple(
        [
            Hypothesis(
                hypothesis_id=f"h-low-{idx}",
                title="low",
                rationale="r",
                confidence=0.8,
                metadata={"market_id": "m-low", "signal_strength": "0.8", "liquidity_score": "0.8", "spread_bps": "18"},
            )
            for idx in range(9)
        ]
        + [
            Hypothesis(
                hypothesis_id="h-high",
                title="high",
                rationale="r",
                confidence=0.9,
                metadata={"market_id": "m-high", "signal_strength": "0.9", "liquidity_score": "0.8", "spread_bps": "18"},
            )
        ]
    )
    summary = FeedbackSummary(
        family=MappingProxyType({}),
        market=MappingProxyType(
            {
                "m-low": FeedbackStats(samples=12, mean_markout_bps=0.0, win_rate=0.4, score=0.35),
                "m-high": FeedbackStats(samples=12, mean_markout_bps=20.0, win_rate=0.9, score=0.9),
            }
        ),
    )

    payload = _build_runtime_drift_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.5,
    )

    assert payload["realized_edge_bps"] == pytest.approx(20.0)


def test_runtime_regime_metrics_edge_decay_uses_actionable_market_filter() -> None:
    hypotheses = tuple(
        [
            Hypothesis(
                hypothesis_id=f"h-low-{idx}",
                title="low",
                rationale="r",
                confidence=0.8,
                metadata={"market_id": "m-low", "signal_strength": "0.8", "liquidity_score": "0.8", "spread_bps": "18"},
            )
            for idx in range(9)
        ]
        + [
            Hypothesis(
                hypothesis_id="h-high",
                title="high",
                rationale="r",
                confidence=0.9,
                metadata={"market_id": "m-high", "signal_strength": "0.9", "liquidity_score": "0.8", "spread_bps": "18"},
            )
        ]
    )
    summary = FeedbackSummary(
        family=MappingProxyType({}),
        market=MappingProxyType(
            {
                "m-low": FeedbackStats(samples=12, mean_markout_bps=0.0, win_rate=0.4, score=0.35),
                "m-high": FeedbackStats(samples=12, mean_markout_bps=20.0, win_rate=0.9, score=0.9),
            }
        ),
    )

    payload = _build_runtime_regime_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.5,
    )

    assert payload["edge_decay_bps"] == pytest.approx(0.0)


def test_runtime_regime_metrics_ignores_monitor_only_rows() -> None:
    hypotheses = (
        Hypothesis(
            "h-live",
            "live",
            "r",
            0.82,
            metadata={
                "market_id": "m-live",
                "signal_strength": "0.82",
                "liquidity_score": "0.8",
                "spread_bps": "18",
            },
        ),
        Hypothesis(
            "h-monitor",
            "monitor",
            "r",
            0.79,
            metadata={
                "market_id": "m-monitor",
                "signal_strength": "0.79",
                "liquidity_score": "0.1",
                "spread_bps": "400",
                "monitor_only": "true",
            },
        ),
    )
    summary = FeedbackSummary(family=MappingProxyType({}), market=MappingProxyType({}))

    payload = _build_runtime_regime_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.5,
    )

    assert payload["spread_bps"] == pytest.approx(18.0)
    assert payload["depth_score"] == pytest.approx(0.8)
    assert payload["fill_rate"] == pytest.approx(1.0)



def test_runtime_drift_metrics_ignores_monitor_only_rows_in_edge_selection() -> None:
    hypotheses = (
        Hypothesis(
            "h-live",
            "live",
            "r",
            0.82,
            metadata={
                "market_id": "m-live",
                "signal_strength": "0.82",
                "liquidity_score": "0.8",
                "spread_bps": "18",
            },
        ),
        Hypothesis(
            "h-monitor",
            "monitor",
            "r",
            0.79,
            metadata={
                "market_id": "m-monitor",
                "signal_strength": "0.79",
                "liquidity_score": "0.1",
                "spread_bps": "400",
                "monitor_only": "true",
            },
        ),
    )
    summary = FeedbackSummary(
        family=MappingProxyType({}),
        market=MappingProxyType(
            {
                "m-live": FeedbackStats(samples=7, mean_markout_bps=6.0, win_rate=0.5, score=0.9),
                "m-monitor": FeedbackStats(samples=7, mean_markout_bps=19.0, win_rate=0.8, score=0.95),
            }
        ),
    )

    payload = _build_runtime_drift_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.5,
    )

    assert payload["realized_edge_bps"] == pytest.approx(6.0)
    assert payload["realized_fill_rate"] == pytest.approx(1.0)



def test_runtime_drift_metrics_fallbacks_to_sample_only_when_score_filter_excludes_all() -> None:
    hypotheses = (
        Hypothesis("h-a", "a", "r", 0.8, metadata={"market_id": "m-a", "signal_strength": "0.8", "liquidity_score": "0.8", "spread_bps": "18"}),
        Hypothesis("h-b", "b", "r", 0.8, metadata={"market_id": "m-b", "signal_strength": "0.8", "liquidity_score": "0.8", "spread_bps": "18"}),
    )
    summary = FeedbackSummary(
        family=MappingProxyType({}),
        market=MappingProxyType(
            {
                "m-a": FeedbackStats(samples=7, mean_markout_bps=5.0, win_rate=0.5, score=0.35),
                "m-b": FeedbackStats(samples=7, mean_markout_bps=15.0, win_rate=0.6, score=0.4),
            }
        ),
    )

    payload = _build_runtime_drift_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.8,
    )

    assert payload["realized_edge_bps"] == pytest.approx(10.0)


def test_runtime_metrics_sanitize_non_finite_feedback_values() -> None:
    hypotheses = (
        Hypothesis("h-nan", "nan", "r", 0.8, metadata={"market_id": "m-nan", "signal_strength": "0.8", "liquidity_score": "0.8", "spread_bps": "18"}),
    )
    summary = FeedbackSummary(
        family=MappingProxyType({}),
        market=MappingProxyType(
            {
                "m-nan": FeedbackStats(samples=5, mean_markout_bps=float("nan"), win_rate=0.5, score=float("nan")),
            }
        ),
    )

    drift_payload = _build_runtime_drift_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.5,
    )
    regime_payload = _build_runtime_regime_metrics(
        hypotheses,
        summary,
        min_feedback_samples=3,
        min_market_score=0.5,
    )

    assert drift_payload["realized_edge_bps"] == pytest.approx(0.0)
    assert regime_payload["edge_decay_bps"] == pytest.approx(20.0)


def test_runtime_drift_metrics_fallbacks_to_all_market_stats_when_sample_gate_excludes_all() -> None:
    hypotheses = (
        Hypothesis("h-a", "a", "r", 0.8, metadata={"market_id": "m-a", "signal_strength": "0.8", "liquidity_score": "0.8", "spread_bps": "18"}),
    )
    summary = FeedbackSummary(
        family=MappingProxyType({}),
        market=MappingProxyType(
            {
                "m-a": FeedbackStats(samples=1, mean_markout_bps=7.0, win_rate=0.5, score=0.9),
            }
        ),
    )

    payload = _build_runtime_drift_metrics(
        hypotheses,
        summary,
        min_feedback_samples=5,
        min_market_score=0.95,
    )

    assert payload["realized_edge_bps"] == pytest.approx(7.0)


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
    assert "regime_reasons" in payload
    assert "regime_reason_counts" in payload
    assert "drift_reason_counts" in payload


def test_run_single_cycle_reports_semantic_risk_counts(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-risk",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-risk",
                "semantic_risk_score": 0.82,
                "semantic_risk_level": "blocked",
                "semantic_risk_flags": ["rules_missing", "resolution_source_missing"],
                "semantic_risk_blocked": True,
                "rule": [],
            },
            {
                "id": "h-safe",
                "family": "oracle_lag_update_lag",
                "market_id": "m-safe",
                "semantic_risk_score": 0.0,
                "semantic_risk_level": "low",
                "semantic_risk_flags": [],
                "semantic_risk_blocked": False,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=77,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-safe", "m-risk"),
        )
    )

    assert summary["semantic_risk_blocked_candidates"] == 1
    assert summary["semantic_risk_flag_counts"] == {
        "resolution_source_missing": 1,
        "rules_missing": 1,
    }



def test_run_single_cycle_reports_claim_graph_counts(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-a",
                "family": "oracle_lag_update_lag",
                "market_id": "m-a",
                "claim_cluster_id": "event:e-fed",
                "claim_graph_peer_count": 1,
                "claim_graph_peer_market_ids": ["m-b"],
                "claim_graph_flags": ["event_cluster_multi_market", "event_cluster_neg_risk"],
                "rule": [],
            },
            {
                "id": "h-b",
                "family": "oracle_lag_update_lag",
                "market_id": "m-b",
                "claim_cluster_id": "event:e-fed",
                "claim_graph_peer_count": 1,
                "claim_graph_peer_market_ids": ["m-a"],
                "claim_graph_flags": ["event_cluster_multi_market", "event_cluster_neg_risk"],
                "rule": [],
            },
            {
                "id": "h-c",
                "family": "oracle_lag_update_lag",
                "market_id": "m-c",
                "claim_cluster_id": "event:e-solo",
                "claim_graph_peer_count": 0,
                "claim_graph_peer_market_ids": [],
                "claim_graph_flags": [],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=78,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a", "m-b", "m-c"),
        )
    )

    assert summary["claim_graph_peer_candidates"] == 2
    assert summary["claim_graph_cluster_count"] == 2
    assert summary["claim_graph_flag_counts"] == {
        "event_cluster_multi_market": 2,
        "event_cluster_neg_risk": 2,
    }



def test_run_single_cycle_tracks_claim_relation_summary_fields(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-a",
                "family": "oracle_lag_update_lag",
                "market_id": "m-a",
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action", "threshold_ladder"],
                "rule": [],
            },
            {
                "id": "h-b",
                "family": "oracle_lag_update_lag",
                "market_id": "m-b",
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-a"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
            {
                "id": "h-c",
                "family": "oracle_lag_update_lag",
                "market_id": "m-c",
                "claim_relation_count": 0,
                "claim_relation_peer_market_ids": [],
                "claim_relation_types": [],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=79,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a", "m-b", "m-c"),
        )
    )

    assert summary["claim_relation_candidates"] == 2
    assert summary["claim_relation_type_counts"] == {
        "complementary_action": 2,
        "threshold_ladder": 1,
    }



def test_run_single_cycle_tracks_structural_monitor_summary_without_double_counting_relation_types(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-base",
                "family": "oracle_lag_update_lag",
                "market_id": "m-a",
                "semantic_risk_blocked": True,
                "semantic_risk_flags": ["rules_missing"],
                "claim_graph_peer_count": 1,
                "claim_graph_flags": ["event_cluster_multi_market"],
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
            {
                "id": "h-struct",
                "family": "structural_complementary_action_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "semantic_risk_blocked": True,
                "semantic_risk_flags": ["rules_missing"],
                "claim_graph_peer_count": 1,
                "claim_graph_flags": ["event_cluster_multi_market"],
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=80,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a", "m-b"),
        )
    )

    assert summary["claim_relation_candidates"] == 1
    assert summary["claim_relation_type_counts"] == {"complementary_action": 1}
    assert summary["structural_monitor_candidates"] == 1
    assert summary["structural_monitor_family_counts"] == {"structural_complementary_action_monitor": 1}
    assert summary["semantic_risk_blocked_candidates"] == 1
    assert summary["semantic_risk_flag_counts"] == {"rules_missing": 1}
    assert summary["claim_graph_peer_candidates"] == 1
    assert summary["claim_graph_flag_counts"] == {"event_cluster_multi_market": 1}
    assert summary["structural_dislocation_candidates"] == 0
    assert summary["structural_dislocation_family_counts"] == {}
    assert summary["structural_dislocation_max_gap_bps"] == 0.0



def test_run_single_cycle_uses_monitor_only_rows_for_summary_when_no_base_row(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-struct-only",
                "family": "structural_complementary_action_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "semantic_risk_blocked": True,
                "semantic_risk_flags": ["rules_missing"],
                "claim_cluster_id": "event:e-fed",
                "claim_graph_peer_count": 1,
                "claim_graph_flags": ["event_cluster_multi_market"],
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
            {
                "id": "h-struct-only-threshold",
                "family": "structural_threshold_ladder_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "semantic_risk_blocked": True,
                "semantic_risk_flags": ["rules_missing"],
                "claim_cluster_id": "event:e-fed",
                "claim_graph_peer_count": 1,
                "claim_graph_flags": ["event_cluster_multi_market"],
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-c"],
                "claim_relation_types": ["threshold_ladder"],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=81,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a", "m-b", "m-c"),
        )
    )

    assert summary["structural_monitor_candidates"] == 2
    assert summary["structural_monitor_family_counts"] == {
        "structural_complementary_action_monitor": 1,
        "structural_threshold_ladder_monitor": 1,
    }
    assert summary["semantic_risk_blocked_candidates"] == 1
    assert summary["semantic_risk_flag_counts"] == {"rules_missing": 1}
    assert summary["claim_graph_peer_candidates"] == 1
    assert summary["claim_graph_flag_counts"] == {"event_cluster_multi_market": 1}
    assert summary["claim_relation_candidates"] == 1
    assert summary["claim_relation_type_counts"] == {
        "complementary_action": 1,
        "threshold_ladder": 1,
    }


def test_run_single_cycle_preserves_multiple_monitor_only_relation_types_per_market(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-comp",
                "family": "structural_complementary_action_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "semantic_risk_blocked": True,
                "semantic_risk_flags": ["rules_missing"],
                "claim_graph_peer_count": 1,
                "claim_graph_flags": ["event_cluster_multi_market"],
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
            {
                "id": "h-threshold",
                "family": "structural_threshold_ladder_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "semantic_risk_blocked": True,
                "semantic_risk_flags": ["rules_missing"],
                "claim_graph_peer_count": 1,
                "claim_graph_flags": ["event_cluster_multi_market"],
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-c"],
                "claim_relation_types": ["threshold_ladder"],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=81,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a",),
        )
    )

    assert summary["claim_relation_candidates"] == 1
    assert summary["claim_relation_type_counts"] == {
        "complementary_action": 1,
        "threshold_ladder": 1,
    }
    assert summary["structural_monitor_candidates"] == 2
    assert summary["structural_monitor_family_counts"] == {
        "structural_complementary_action_monitor": 1,
        "structural_threshold_ladder_monitor": 1,
    }
    assert summary["semantic_risk_blocked_candidates"] == 1
    assert summary["semantic_risk_flag_counts"] == {"rules_missing": 1}
    assert summary["claim_graph_peer_candidates"] == 1
    assert summary["claim_graph_flag_counts"] == {"event_cluster_multi_market": 1}



def test_run_single_cycle_tracks_structural_dislocation_summary_metrics(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-struct-gap",
                "family": "structural_complementary_action_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "structural_gap_bps": 1700.0,
                "structural_gap_peer_market_ids": ["m-b"],
                "structural_dislocation_case": "complement_overround",
                "structural_dislocation_summary": "mutually exclusive pair sums above 100%",
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
            {
                "id": "h-struct-flat",
                "family": "structural_threshold_ladder_monitor",
                "market_id": "m-c",
                "monitor_only": True,
                "structural_gap_bps": 0.0,
                "structural_gap_peer_market_ids": [],
                "structural_dislocation_case": "",
                "structural_dislocation_summary": "",
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-d"],
                "claim_relation_types": ["threshold_ladder"],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=82,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a", "m-b", "m-c", "m-d"),
        )
    )

    assert summary["structural_monitor_candidates"] == 2
    assert summary["structural_dislocation_candidates"] == 1
    assert summary["structural_dislocation_family_counts"] == {"structural_complementary_action_monitor": 1}
    assert summary["structural_dislocation_case_counts"] == {"complement_overround": 1}
    assert summary["structural_dislocation_max_gap_bps"] == 1700.0



def test_run_single_cycle_tracks_ranked_structural_opportunities(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-struct-best",
                "family": "structural_complementary_action_monitor",
                "market_id": "m-a",
                "monitor_only": True,
                "structural_gap_bps": 1700.0,
                "structural_gap_peer_market_ids": ["m-b"],
                "structural_opportunity_score": 0.736,
                "structural_opportunity_rank": 1,
                "structural_dislocation_case": "complement_overround",
                "structural_dislocation_summary": "mutually exclusive pair sums above 100%",
                "structural_trade_template": "",
                "structural_anchor_market_ids": ["m-b"],
                "structural_net_edge_bps": 1600.0,
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-b"],
                "claim_relation_types": ["complementary_action"],
                "rule": [],
            },
            {
                "id": "h-struct-next",
                "family": "structural_threshold_ladder_monitor",
                "market_id": "m-c",
                "monitor_only": True,
                "structural_gap_bps": 900.0,
                "structural_gap_peer_market_ids": ["m-d"],
                "structural_opportunity_score": 0.2884,
                "structural_opportunity_rank": 2,
                "structural_dislocation_case": "strict_threshold_overpriced",
                "structural_dislocation_summary": "stricter threshold priced above looser threshold",
                "structural_trade_template": "sell_strict_buy_loose_threshold",
                "structural_anchor_market_ids": ["m-d"],
                "structural_net_edge_bps": 820.0,
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-d"],
                "claim_relation_types": ["threshold_ladder"],
                "rule": [],
            },
            {
                "id": "h-struct-flat",
                "family": "structural_comparator_split_monitor",
                "market_id": "m-e",
                "monitor_only": True,
                "structural_gap_bps": 0.0,
                "structural_gap_peer_market_ids": [],
                "structural_opportunity_score": 0.0,
                "structural_opportunity_rank": 0,
                "structural_dislocation_case": "",
                "structural_dislocation_summary": "",
                "structural_trade_template": "",
                "structural_anchor_market_ids": [],
                "structural_net_edge_bps": 0.0,
                "claim_relation_count": 1,
                "claim_relation_peer_market_ids": ["m-f"],
                "claim_relation_types": ["comparator_split"],
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            market_limit=5,
            cycle_id=83,
            enable_live=False,
            kill_switch=True,
            max_order_notional=2.0,
            allowed_markets=("m-a", "m-b", "m-c", "m-d", "m-e", "m-f"),
        )
    )

    assert summary["structural_opportunity_candidates"] == 2
    assert summary["structural_opportunity_max_score"] == 0.736
    assert summary["structural_net_edge_max_bps"] == 1600.0
    assert summary["structural_opportunity_top_candidates"] == [
        {
            "anchor_market_ids": ["m-b"],
            "case": "complement_overround",
            "family": "structural_complementary_action_monitor",
            "gap_bps": 1700.0,
            "market_id": "m-a",
            "net_edge_bps": 1600.0,
            "peer_market_ids": ["m-b"],
            "rank": 1,
            "row_id": "h-struct-best",
            "score": 0.736,
            "template": "",
        },
        {
            "anchor_market_ids": ["m-d"],
            "case": "strict_threshold_overpriced",
            "family": "structural_threshold_ladder_monitor",
            "gap_bps": 900.0,
            "market_id": "m-c",
            "net_edge_bps": 820.0,
            "peer_market_ids": ["m-d"],
            "rank": 2,
            "row_id": "h-struct-next",
            "score": 0.2884,
            "template": "sell_strict_buy_loose_threshold",
        },
    ]



def test_run_single_cycle_live_canary_dry_run_tracks_execution(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [{"id": "h1", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe", "rule": []}]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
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

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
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

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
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

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h1",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-unsafe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.5",
                    "signal_strength": "0.8",
                },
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
    assert summary["promoted_live_allow_rate"] == 0.0
    assert summary["allowlist_block_market_counts"] == {"m-unsafe": 1}
    assert summary["allowlist_block_top_markets"] == [{"market_id": "m-unsafe", "count": 1}]


def test_run_single_cycle_reports_live_family_counts(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-allow", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe", "rule": []},
            {"id": "h-allowlist-block", "family": "orderbook_imbalance_reversion", "market_id": "m-unsafe", "rule": []},
            {"id": "h-notional-block", "family": "spread_dislocation_mean_reversion", "market_id": "m-safe-2", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        hypotheses: list[Hypothesis] = []
        for row in scan_rows:
            hypotheses.append(
                Hypothesis(
                    hypothesis_id=str(row["id"]),
                    title="t",
                    rationale="r",
                    confidence=0.9,
                    metadata={
                        "market_id": str(row["market_id"]),
                        "token_id": f"tok-{row['id']}",
                        "order_notional": "3" if row["id"] == "h-notional-block" else "1",
                        "trade_side": "buy",
                        "family": str(row["family"]),
                        "reference_price": "0.5",
                        "signal_strength": "0.8",
                    },
                )
            )
        return tuple(hypotheses)

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe", "m-safe-2"),
        execution_mode="live_canary",
        executor_dry_run=True,
        max_order_notional=2.0,
    )

    summary = run_single_cycle(config)

    assert summary["live_allowed"] == 1
    assert summary["live_blocked"] == 2
    assert summary["live_allow_family_counts"] == {"spread_dislocation_mean_reversion": 1}
    assert summary["live_block_family_counts"] == {
        "orderbook_imbalance_reversion": 1,
        "spread_dislocation_mean_reversion": 1,
    }
    assert summary["allowlist_block_family_counts"] == {"orderbook_imbalance_reversion": 1}
    assert summary["live_block_reason_counts"] == {
        "market_not_allowlisted": 1,
        "order_notional_too_large": 1,
    }


def test_run_single_cycle_uses_dynamic_allowlist_from_feedback_history(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-top", trade_side="buy", reference_price=0.40),
            DecisionJournalEntry(2, "h2", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-top", trade_side="buy", reference_price=0.42),
            DecisionJournalEntry(1, "h3", "m-low", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-low", trade_side="buy", reference_price=0.40),
            DecisionJournalEntry(2, "h4", "m-low", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-low", trade_side="buy", reference_price=0.42),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "top", "family": "spread_dislocation_mean_reversion", "market_id": "m-top", "token_id": "tok-top", "trade_side": "buy", "reference_price": 0.46, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
            {"id": "low", "family": "spread_dislocation_mean_reversion", "market_id": "m-low", "token_id": "tok-low", "trade_side": "buy", "reference_price": 0.39, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        dynamic_allowlist_size=1,
        dynamic_allowlist_min_score=0.5,
        feedback_min_samples=1,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["dynamic_allowed_markets"] == ["m-top"]
    assert summary["effective_allowed_markets"] == ["m-top"]
    assert summary["live_allowed"] == 1


def test_run_single_cycle_fails_closed_when_dynamic_allowlist_resolves_empty(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "top", "family": "spread_dislocation_mean_reversion", "market_id": "m-top", "token_id": "tok-top", "trade_side": "buy", "reference_price": 0.46, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []}
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        dynamic_allowlist_size=1,
        dynamic_allowlist_min_score=0.9,
        feedback_min_samples=3,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["dynamic_allowed_markets"] == []
    assert summary["effective_allowed_markets"] == []
    assert summary["dynamic_allowlist_fail_closed"] is True
    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] >= 1


def test_run_single_cycle_fails_closed_when_static_and_dynamic_allowlists_do_not_overlap(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-top", trade_side="buy", reference_price=0.40),
            DecisionJournalEntry(2, "h2", "m-top", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-top", trade_side="buy", reference_price=0.42),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "top", "family": "spread_dislocation_mean_reversion", "market_id": "m-top", "token_id": "tok-top", "trade_side": "buy", "reference_price": 0.47, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
            {"id": "static", "family": "spread_dislocation_mean_reversion", "market_id": "m-static", "token_id": "tok-static", "trade_side": "buy", "reference_price": 0.47, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 10000, "rule": []},
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=46,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-static",),
        dynamic_allowlist_size=1,
        dynamic_allowlist_min_score=0.5,
        feedback_min_samples=1,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["dynamic_allowed_markets"] == ["m-top"]
    assert summary["effective_allowed_markets"] == []
    assert summary["dynamic_allowlist_fail_closed"] is True
    assert summary["live_allowed"] == 0
    assert summary["live_blocked"] >= 1


def test_select_auto_allowlist_markets_prefers_recurrent_recent_promoted_allowlist_blocks() -> None:
    entries = [
        DecisionJournalEntry(1, "h-old-1", "m-old", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-old-2", "m-old", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-new-1", "m-new", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted,direction_uninferred"),
        DecisionJournalEntry(4, "h-new-2", "m-new", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="direction_uninferred,market_not_allowlisted"),
        DecisionJournalEntry(4, "h-ignore-1", "m-ignore", "monitor", "ok", 0.9, 0.9, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(5, "h-ignore-2", "m-ignore", "promote", "ok", 0.9, 0.9, "ok", True, live_reason="market_not_allowlisted"),
    ]

    selected = _select_auto_allowlist_markets(entries, limit=2, min_block_count=2, window_cycles=0)

    assert selected == ("m-new", "m-old")


def test_select_auto_allowlist_markets_uses_unique_cycle_hits_for_min_block_count() -> None:
    entries = [
        DecisionJournalEntry(10, "h-burst-1", "m-burst", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(10, "h-burst-2", "m-burst", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(10, "h-burst-3", "m-burst", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(11, "h-steady-1", "m-steady", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(12, "h-steady-2", "m-steady", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
    ]

    selected = _select_auto_allowlist_markets(entries, limit=1, min_block_count=2, window_cycles=0)

    assert selected == ("m-steady",)


def test_select_auto_allowlist_markets_respects_family_priority_filter() -> None:
    entries = [
        DecisionJournalEntry(1, "h-spread-1", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(2, "h-spread-2", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(1, "h-momentum-1", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal"),
        DecisionJournalEntry(2, "h-momentum-2", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal"),
    ]

    selected = _select_auto_allowlist_markets(
        entries,
        limit=1,
        min_block_count=2,
        window_cycles=0,
        preferred_families=("momentum_exhaustion_reversal",),
    )

    assert selected == ("m-momentum",)


def test_select_auto_allowlist_markets_fills_remaining_slots_outside_priority_family() -> None:
    entries = [
        DecisionJournalEntry(1, "h-momentum-1", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal"),
        DecisionJournalEntry(2, "h-momentum-2", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal"),
        DecisionJournalEntry(1, "h-spread-1", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(2, "h-spread-2", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(3, "h-spread-3", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
    ]

    selected = _select_auto_allowlist_markets(
        entries,
        limit=2,
        min_block_count=2,
        window_cycles=0,
        preferred_families=("momentum_exhaustion_reversal",),
    )

    assert selected == ("m-spread", "m-momentum")


def test_select_auto_allowlist_markets_uses_priority_as_tiebreak_not_hard_override() -> None:
    entries = [
        DecisionJournalEntry(1, "h-momentum-1", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal"),
        DecisionJournalEntry(2, "h-momentum-2", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal"),
        DecisionJournalEntry(1, "h-spread-1", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(2, "h-spread-2", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(3, "h-spread-3", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
        DecisionJournalEntry(4, "h-spread-4", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion"),
    ]

    selected = _select_auto_allowlist_markets(
        entries,
        limit=1,
        min_block_count=2,
        window_cycles=0,
        preferred_families=("momentum_exhaustion_reversal",),
    )

    assert selected == ("m-spread",)


def test_select_auto_allowlist_markets_backfills_stale_slots_with_current_promoted_markets() -> None:
    entries = [
        DecisionJournalEntry(1, "h-stale-a-1", "m-stale-a", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-stale-a-2", "m-stale-a", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-stale-a-3", "m-stale-a", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(4, "h-stale-b-1", "m-stale-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(5, "h-stale-b-2", "m-stale-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-live-1", "m-live", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-live-2", "m-live", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
    ]

    selected = _select_auto_allowlist_markets(
        entries,
        limit=2,
        min_block_count=2,
        window_cycles=0,
        current_promoted_markets=("m-live",),
    )

    assert selected == ("m-stale-a", "m-live")


def test_select_auto_allowlist_markets_extends_tie_bucket_with_cap() -> None:
    entries = [
        DecisionJournalEntry(1, "h-a1", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-a2", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-a3", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-b1", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(4, "h-b2", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(5, "h-c1", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(6, "h-c2", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(7, "h-d1", "m-d", "promote", "ok", 0.85, 0.85, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(8, "h-d2", "m-d", "promote", "ok", 0.85, 0.85, "ok", False, live_reason="market_not_allowlisted"),
    ]

    selected_without_extension = _select_auto_allowlist_markets(
        entries,
        limit=2,
        min_block_count=2,
        window_cycles=0,
        tie_extension_limit=0,
    )
    selected_with_extension = _select_auto_allowlist_markets(
        entries,
        limit=2,
        min_block_count=2,
        window_cycles=0,
        tie_extension_limit=1,
    )

    assert selected_without_extension == ("m-a", "m-d")
    assert selected_with_extension == ("m-a", "m-d", "m-c")


def test_select_auto_allowlist_markets_excludes_static_markets_and_backfills_next_candidate() -> None:
    entries = [
        DecisionJournalEntry(1, "h-static-1", "m-static", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-static-2", "m-static", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-static-3", "m-static", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-next-1", "m-next", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-next-2", "m-next", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-third-1", "m-third", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-third-2", "m-third", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
    ]

    selected = _select_auto_allowlist_markets(
        entries,
        limit=2,
        min_block_count=2,
        window_cycles=0,
        excluded_markets=("m-static",),
    )

    assert selected == ("m-next", "m-third")


def test_select_auto_allowlist_markets_extends_near_cutoff_with_remaining_cap() -> None:
    entries = [
        DecisionJournalEntry(1, "h-a1", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-a2", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-a3", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(4, "h-b1", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(5, "h-b2", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(6, "h-c1", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(7, "h-c2", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(8, "h-d1", "m-d", "promote", "ok", 0.85, 0.85, "ok", False, live_reason="market_not_allowlisted"),
    ]

    selected_without_near_cutoff = _select_auto_allowlist_markets(
        entries,
        limit=1,
        min_block_count=1,
        window_cycles=0,
        tie_extension_limit=2,
        near_cutoff_delta=0,
    )
    selected_with_near_cutoff = _select_auto_allowlist_markets(
        entries,
        limit=1,
        min_block_count=1,
        window_cycles=0,
        tie_extension_limit=2,
        near_cutoff_delta=1,
    )

    assert selected_without_near_cutoff == ("m-a",)
    assert selected_with_near_cutoff == ("m-a", "m-c", "m-b")


def test_select_auto_allowlist_markets_extends_near_cutoff_even_when_tie_budget_is_consumed() -> None:
    entries = [
        DecisionJournalEntry(1, "h-a1", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-a2", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-a3", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-b1", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-b2", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-b3", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-c1", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-c2", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(3, "h-c3", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-d1", "m-d", "promote", "ok", 0.85, 0.85, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-d2", "m-d", "promote", "ok", 0.85, 0.85, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(1, "h-e1", "m-e", "promote", "ok", 0.86, 0.86, "ok", False, live_reason="market_not_allowlisted"),
        DecisionJournalEntry(2, "h-e2", "m-e", "promote", "ok", 0.86, 0.86, "ok", False, live_reason="market_not_allowlisted"),
    ]

    selected = _select_auto_allowlist_markets(
        entries,
        limit=1,
        min_block_count=1,
        window_cycles=0,
        tie_extension_limit=2,
        near_cutoff_delta=1,
        near_cutoff_limit=2,
    )

    assert selected == ("m-a", "m-b", "m-c", "m-d", "m-e")


def test_run_single_cycle_auto_allowlist_expands_static_allowlist_from_recent_promoted_blocks(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h-a", "m-new", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-new", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-b", "m-new", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-new", trade_side="buy", reference_price=0.46),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-new",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-new",
                "token_id": "tok-new",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=57,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        auto_allowlist_size=1,
        auto_allowlist_window_cycles=10,
        auto_allowlist_min_block_count=2,
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["auto_allowlist_markets"] == ["m-new"]
    assert summary["effective_allowed_markets"] == ["m-safe", "m-new"]
    assert summary["auto_allowlist_fail_closed"] is False
    assert summary["live_allowed"] == 1


def test_run_single_cycle_auto_allowlist_skips_static_overlap_and_keeps_net_new_slot(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h-static-1", "m-static", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-static", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-static-2", "m-static", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-static", trade_side="buy", reference_price=0.46),
            DecisionJournalEntry(3, "h-static-3", "m-static", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-static", trade_side="buy", reference_price=0.47),
            DecisionJournalEntry(1, "h-new-1", "m-new", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-new", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-new-2", "m-new", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-new", trade_side="buy", reference_price=0.46),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-new",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-new",
                "token_id": "tok-new",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=571,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-static",),
        auto_allowlist_size=1,
        auto_allowlist_window_cycles=10,
        auto_allowlist_min_block_count=2,
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["configured_allowed_markets"] == ["m-static"]
    assert summary["auto_allowlist_markets"] == ["m-new"]
    assert summary["effective_allowed_markets"] == ["m-static", "m-new"]
    assert summary["live_allowed"] == 1


def test_run_single_cycle_auto_allowlist_replaces_stale_slots_with_current_promoted_markets(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h-stale-a-1", "m-stale-a", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted", token_id="tok-stale-a", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-stale-a-2", "m-stale-a", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted", token_id="tok-stale-a", trade_side="buy", reference_price=0.46),
            DecisionJournalEntry(3, "h-stale-a-3", "m-stale-a", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted", token_id="tok-stale-a", trade_side="buy", reference_price=0.47),
            DecisionJournalEntry(4, "h-stale-b-1", "m-stale-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-stale-b", trade_side="buy", reference_price=0.48),
            DecisionJournalEntry(5, "h-stale-b-2", "m-stale-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-stale-b", trade_side="buy", reference_price=0.49),
            DecisionJournalEntry(1, "h-live-1", "m-live", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-live", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-live-2", "m-live", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-live", trade_side="buy", reference_price=0.46),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-live",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-live",
                "token_id": "tok-live",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.92,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=572,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        auto_allowlist_size=2,
        auto_allowlist_tie_extension_limit=0,
        auto_allowlist_window_cycles=10,
        auto_allowlist_min_block_count=2,
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.76,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["auto_allowlist_markets"] == ["m-stale-a", "m-live"]
    assert summary["effective_allowed_markets"] == ["m-stale-a", "m-live"]
    assert summary["auto_allowlist_candidate_top_markets"] == [
        {"market_id": "m-stale-a", "cycle_hits": 3, "hypothesis_hits": 3},
        {"market_id": "m-stale-b", "cycle_hits": 2, "hypothesis_hits": 2},
    ]
    assert summary["auto_allowlist_candidate_overlap_markets"] == ["m-stale-a"]
    assert summary["auto_allowlist_candidate_overlap_count"] == 1
    assert summary["live_allowed"] == 1
    assert summary["live_block_reason_counts"] == {}


def test_run_single_cycle_auto_allowlist_prioritizes_configured_family(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h-spread-1", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion", token_id="tok-spread", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-spread-2", "m-spread", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", family="spread_dislocation_mean_reversion", token_id="tok-spread", trade_side="buy", reference_price=0.46),
            DecisionJournalEntry(1, "h-momentum-1", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal", token_id="tok-momentum", trade_side="buy", reference_price=0.47),
            DecisionJournalEntry(2, "h-momentum-2", "m-momentum", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", family="momentum_exhaustion_reversal", token_id="tok-momentum", trade_side="buy", reference_price=0.48),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-momentum",
                "family": "momentum_exhaustion_reversal",
                "market_id": "m-momentum",
                "token_id": "tok-momentum",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=570,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        auto_allowlist_size=1,
        auto_allowlist_tie_extension_limit=0,
        auto_allowlist_window_cycles=10,
        auto_allowlist_min_block_count=2,
        auto_allowlist_family_priority=("momentum_exhaustion_reversal",),
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["auto_allowlist_markets"] == ["m-momentum"]
    assert summary["auto_allowlist_family_priority"] == ["momentum_exhaustion_reversal"]
    assert summary["effective_allowed_markets"] == ["m-momentum"]
    assert summary["live_allowed"] == 1


def test_run_single_cycle_auto_allowlist_applies_tie_extension_limit(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h-a1", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-a", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-a2", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-a", trade_side="buy", reference_price=0.46),
            DecisionJournalEntry(3, "h-b1", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-b", trade_side="buy", reference_price=0.47),
            DecisionJournalEntry(4, "h-b2", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-b", trade_side="buy", reference_price=0.48),
            DecisionJournalEntry(5, "h-c1", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted", token_id="tok-c", trade_side="buy", reference_price=0.49),
            DecisionJournalEntry(6, "h-c2", "m-c", "promote", "ok", 0.84, 0.84, "ok", False, live_reason="market_not_allowlisted", token_id="tok-c", trade_side="buy", reference_price=0.50),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-b",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-b",
                "token_id": "tok-b",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=58,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        auto_allowlist_size=1,
        auto_allowlist_tie_extension_limit=1,
        auto_allowlist_window_cycles=10,
        auto_allowlist_min_block_count=2,
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["auto_allowlist_markets"] == ["m-c", "m-b"]
    assert summary["effective_allowed_markets"] == ["m-c", "m-b"]
    assert summary["auto_allowlist_tie_extension_limit"] == 1
    assert summary["auto_allowlist_near_cutoff_delta"] == 0
    assert summary["auto_allowlist_near_cutoff_limit"] == 0
    assert summary["live_allowed"] == 1


def test_run_single_cycle_auto_allowlist_applies_near_cutoff_extension_limit(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h-a1", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-a", trade_side="buy", reference_price=0.45),
            DecisionJournalEntry(2, "h-a2", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-a", trade_side="buy", reference_price=0.46),
            DecisionJournalEntry(3, "h-a3", "m-a", "promote", "ok", 0.82, 0.82, "ok", False, live_reason="market_not_allowlisted", token_id="tok-a", trade_side="buy", reference_price=0.47),
            DecisionJournalEntry(4, "h-b1", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-b", trade_side="buy", reference_price=0.48),
            DecisionJournalEntry(5, "h-b2", "m-b", "promote", "ok", 0.83, 0.83, "ok", False, live_reason="market_not_allowlisted", token_id="tok-b", trade_side="buy", reference_price=0.49),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-b",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-b",
                "token_id": "tok-b",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=59,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        auto_allowlist_size=1,
        auto_allowlist_tie_extension_limit=1,
        auto_allowlist_near_cutoff_delta=1,
        auto_allowlist_window_cycles=10,
        auto_allowlist_min_block_count=1,
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["auto_allowlist_markets"] == ["m-a", "m-b"]
    assert summary["effective_allowed_markets"] == ["m-a", "m-b"]
    assert summary["auto_allowlist_tie_extension_limit"] == 1
    assert summary["auto_allowlist_near_cutoff_delta"] == 1
    assert summary["auto_allowlist_near_cutoff_limit"] == 0
    assert summary["live_allowed"] == 1


def test_run_single_cycle_auto_allowlist_fails_closed_when_no_candidates_and_no_static_allowlist(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-unsafe",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-unsafe",
                "token_id": "tok-unsafe",
                "trade_side": "buy",
                "reference_price": 0.53,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 5000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=58,
        enable_live=True,
        kill_switch=False,
        allowed_markets=(),
        auto_allowlist_size=2,
        auto_allowlist_window_cycles=5,
        auto_allowlist_min_block_count=1,
        dynamic_allowlist_size=0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        monitor_threshold=0.4,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["auto_allowlist_markets"] == []
    assert summary["effective_allowed_markets"] == []
    assert summary["auto_allowlist_fail_closed"] is True
    assert summary["live_allowed"] == 0
    assert summary["live_block_reason_counts"].get("market_not_allowlisted", 0) >= 1


def test_run_single_cycle_uses_allocator_notional_and_trade_side(tmp_path, monkeypatch) -> None:
    captured_requests = []
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m-sell", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-sell", trade_side="sell", reference_price=0.70),
            DecisionJournalEntry(2, "h2", "m-sell", "promote", "ok", 0.84, 0.84, "ok", True, family="spread_dislocation_mean_reversion", token_id="tok-sell", trade_side="sell", reference_price=0.68),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-sell", "family": "spread_dislocation_mean_reversion", "market_id": "m-sell", "token_id": "tok-sell", "trade_side": "sell", "reference_price": 0.62, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 20000, "rule": []}
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=47,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-sell",),
        max_order_notional=3.0,
        allocation_bankroll=6.0,
        allocation_max_notional_per_market=3.0,
        allocation_max_notional_per_family=3.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["allocator_candidates"] == 1
    assert summary["allocated_notional_total"] > 0
    assert len(captured_requests) == 1
    assert captured_requests[0].token_id == "tok-sell"
    assert captured_requests[0].side == "sell"
    assert captured_requests[0].notional > 0


def test_run_single_cycle_blocks_missing_token_id_before_execution(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-missing-token",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-missing-token",
                "trade_side": "buy",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=469,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-missing-token",),
        execution_mode="live_canary",
        executor_dry_run=True,
        promote_threshold=0.7,
    )

    summary = run_single_cycle(config)

    assert captured_requests == []
    assert summary["executions_blocked"] == 1
    assert summary["execution_status_counts"] == {"blocked": 1}
    assert summary["execution_reason_counts"] == {"token_id_missing": 1}


def test_run_single_cycle_missing_token_does_not_pollute_execution_metrics_when_not_live_allowed(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-missing-token-paper",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-missing-token-paper",
                "trade_side": "buy",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="paper_mode", reasons=("paper_mode",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=470,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-missing-token-paper",),
        execution_mode="paper",
        executor_dry_run=True,
        promote_threshold=0.7,
    )

    summary = run_single_cycle(config)

    assert len(captured_requests) == 1
    assert captured_requests[0].token_id == ""
    assert summary["execution_reason_counts"].get("token_id_missing", 0) == 0
    assert summary["execution_status_counts"] == {"paper_mode": 1}
    assert summary["executions_blocked"] == 0


def test_run_single_cycle_blocks_invalid_trade_side_before_execution(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-bad-side",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-bad-side",
                "token_id": "tok-bad-side",
                "trade_side": "hold",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-bad-side",
                title="t",
                rationale="r",
                confidence=0.95,
                metadata={
                    "market_id": "m-bad-side",
                    "token_id": "tok-bad-side",
                    "trade_side": "hold",
                    "order_notional": "1",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.61",
                    "signal_strength": "0.9",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=470,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-bad-side",),
        execution_mode="live_canary",
        executor_dry_run=True,
        promote_threshold=0.7,
    )

    summary = run_single_cycle(config)

    assert captured_requests == []
    assert summary["executions_side_blocked"] >= 1
    assert summary["execution_reason_counts"].get("trade_side_invalid", 0) >= 1


def test_run_single_cycle_caps_real_submit_attempts_per_cycle(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-cap-1", "family": "spread_dislocation_mean_reversion", "market_id": "m-cap", "token_id": "tok-cap-1", "trade_side": "buy", "reference_price": 0.61, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 12000, "rule": []},
            {"id": "h-cap-2", "family": "spread_dislocation_mean_reversion", "market_id": "m-cap", "token_id": "tok-cap-2", "trade_side": "buy", "reference_price": 0.60, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 12000, "rule": []},
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-1", reconciliation_status="accepted")

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=471,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-cap",),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=2.0,
        allocation_bankroll=4.0,
        allocation_max_notional_per_market=2.0,
        allocation_max_notional_per_family=4.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=1,
        executor_max_live_notional_per_cycle=10.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert len(captured_requests) == 1
    assert summary["live_submit_attempts_in_cycle"] == 1
    assert summary["executions_cycle_cap_blocked"] >= 1
    assert summary["execution_reason_counts"].get("cycle_submit_cap_reached", 0) >= 1


def test_run_single_cycle_pre_submit_block_does_not_consume_real_submit_cap(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-blocked", "family": "spread_dislocation_mean_reversion", "market_id": "m-blocked", "token_id": "tok-blocked", "trade_side": "sell", "reference_price": 0.61, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 12000, "rule": []},
            {"id": "h-live", "family": "spread_dislocation_mean_reversion", "market_id": "m-live", "token_id": "tok-live", "trade_side": "buy", "reference_price": 0.60, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 12000, "rule": []},
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-2", reconciliation_status="accepted")

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4711,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-blocked", "m-live"),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=2.0,
        allocation_bankroll=4.0,
        allocation_max_notional_per_market=2.0,
        allocation_max_notional_per_family=4.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=1,
        executor_max_live_notional_per_cycle=10.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert len(captured_requests) == 1
    assert captured_requests[0].side == "buy"
    assert summary["live_submit_attempts_in_cycle"] == 1
    assert summary["executions_submitted"] == 1
    assert summary["executions_cycle_cap_blocked"] == 0
    assert summary["execution_status_counts"] == {"blocked": 1, "submitted": 1}
    assert summary["execution_reason_counts"].get("conditional_token_balance_insufficient", 0) == 1
    assert summary["execution_reason_counts"].get("cycle_submit_cap_reached", 0) == 0


def test_run_single_cycle_prioritizes_managed_exit_requests_before_entries(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-entry",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-entry",
                "token_id": "tok-entry",
                "trade_side": "buy",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-exit", reconciliation_status="accepted")

    monkeypatch.setattr(
        "src.run_cycle._build_managed_exit_requests",
        lambda *args, **kwargs: (
            ExecutionRequest(
                market_id="m-held",
                token_id="tok-held",
                side="sell",
                notional=1.0,
                client_order_id="managed-exit:tok-held",
                limit_price=0.55,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4712,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-held", "m-entry"),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=1.0,
        allocation_bankroll=2.0,
        allocation_max_notional_per_market=1.0,
        allocation_max_notional_per_family=2.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=1,
        executor_max_live_notional_per_cycle=2.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert len(captured_requests) == 1
    assert captured_requests[0].side == "sell"
    assert captured_requests[0].limit_price == pytest.approx(0.55)
    assert summary["managed_exit_candidates"] == 1
    assert summary["managed_exit_submitted"] == 1
    assert summary["execution_reason_counts"].get("cycle_submit_cap_reached", 0) >= 1


def test_run_single_cycle_managed_exit_honors_allowlist(tmp_path, monkeypatch) -> None:
    captured_requests = []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", lambda self, limit=50: [])
    monkeypatch.setattr(
        "src.run_cycle._build_managed_exit_requests",
        lambda *args, **kwargs: (
            ExecutionRequest(
                market_id="m-held",
                token_id="tok-held",
                side="sell",
                notional=1.0,
                client_order_id="managed-exit:tok-held",
                limit_price=0.55,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr(
        "src.run_cycle.execute_live_order",
        lambda request, *, config, guard_state, force_block: captured_requests.append(request) or ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-allowlist", reconciliation_status="accepted"),
    )

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            cycle_id=47121,
            enable_live=True,
            kill_switch=False,
            allowed_markets=("m-other",),
            execution_mode="live_canary",
            executor_dry_run=False,
            polymarket_api_key="key",
            polymarket_private_key="priv",
            max_order_notional=1.0,
            feedback_min_samples=1,
            promote_threshold=0.7,
            execution_min_adjusted_score=0.0,
        )
    )

    assert captured_requests == []
    assert summary["managed_exit_blocked"] == 1
    assert summary["execution_reason_counts"].get("market_not_allowlisted", 0) == 1


def test_run_single_cycle_managed_exit_honors_kill_switch(tmp_path, monkeypatch) -> None:
    captured_requests = []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", lambda self, limit=50: [])
    monkeypatch.setattr(
        "src.run_cycle._build_managed_exit_requests",
        lambda *args, **kwargs: (
            ExecutionRequest(
                market_id="m-held",
                token_id="tok-held",
                side="sell",
                notional=1.0,
                client_order_id="managed-exit:tok-held",
                limit_price=0.55,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr(
        "src.run_cycle.execute_live_order",
        lambda request, *, config, guard_state, force_block: captured_requests.append(request) or ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-kill", reconciliation_status="accepted"),
    )

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            cycle_id=47122,
            enable_live=True,
            kill_switch=True,
            allowed_markets=("m-held",),
            execution_mode="live_canary",
            executor_dry_run=False,
            polymarket_api_key="key",
            polymarket_private_key="priv",
            max_order_notional=1.0,
            feedback_min_samples=1,
            promote_threshold=0.7,
            execution_min_adjusted_score=0.0,
        )
    )

    assert captured_requests == []
    assert summary["managed_exit_blocked"] == 1
    assert summary["execution_reason_counts"].get("kill_switch_enabled", 0) == 1


def test_run_single_cycle_managed_exit_honors_dynamic_fail_closed_allowlist(tmp_path, monkeypatch) -> None:
    captured_requests = []

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", lambda self, limit=50: [])
    monkeypatch.setattr(
        "src.run_cycle._build_managed_exit_requests",
        lambda *args, **kwargs: (
            ExecutionRequest(
                market_id="m-held",
                token_id="tok-held",
                side="sell",
                notional=1.0,
                client_order_id="managed-exit:tok-held",
                limit_price=0.55,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr(
        "src.run_cycle._resolve_allowed_markets",
        lambda *args, **kwargs: ((), (), True),
    )
    monkeypatch.setattr(
        "src.run_cycle.execute_live_order",
        lambda request, *, config, guard_state, force_block: captured_requests.append(request) or ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-dynamic", reconciliation_status="accepted"),
    )

    summary = run_single_cycle(
        CycleRunnerConfig(
            storage_dir=tmp_path / "storage",
            artifacts_dir=tmp_path / "artifacts",
            cycle_id=47123,
            enable_live=True,
            kill_switch=False,
            allowed_markets=(),
            dynamic_allowlist_size=1,
            execution_mode="live_canary",
            executor_dry_run=False,
            polymarket_api_key="key",
            polymarket_private_key="priv",
            max_order_notional=1.0,
            feedback_min_samples=1,
            promote_threshold=0.7,
            execution_min_adjusted_score=0.0,
        )
    )

    assert captured_requests == []
    assert summary["managed_exit_blocked"] == 1
    assert summary["execution_reason_counts"].get("market_not_allowlisted", 0) == 1


def test_run_single_cycle_blocks_signal_sell_below_cost_basis(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-sell-loss",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-sell",
                "token_id": "tok-sell",
                "trade_side": "sell",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-unexpected", reconciliation_status="accepted")

    monkeypatch.setattr(
        "src.run_cycle._load_managed_inventory_positions",
        lambda *args, **kwargs: (
            SimpleNamespace(
                market_id="m-sell",
                token_id="tok-sell",
                quantity=10.0,
                avg_cost=0.6,
                midpoint=0.4,
                covered_sell_quantity=0.0,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr("src.run_cycle._build_managed_exit_requests", lambda *args, **kwargs: (), raising=False)
    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4713,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-sell",),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=1.0,
        allocation_bankroll=2.0,
        allocation_max_notional_per_market=1.0,
        allocation_max_notional_per_family=2.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=1,
        executor_max_live_notional_per_cycle=2.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert captured_requests == []
    assert summary["executions_submitted"] == 0
    assert summary["execution_reason_counts"].get("sell_below_cost_basis", 0) == 1


def test_run_single_cycle_reserves_sell_inventory_within_cycle(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-sell-covered",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-sell",
                "token_id": "tok-sell",
                "trade_side": "sell",
                "reference_price": 0.51,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "order_notional": 1.0,
                "rule": [],
            }
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-managed", reconciliation_status="accepted")

    monkeypatch.setattr(
        "src.run_cycle._load_managed_inventory_positions",
        lambda *args, **kwargs: (
            SimpleNamespace(
                market_id="m-sell",
                token_id="tok-sell",
                quantity=2.0,
                avg_cost=0.4,
                midpoint=0.5,
                covered_sell_quantity=0.0,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr(
        "src.run_cycle._build_managed_exit_requests",
        lambda *args, **kwargs: (
            ExecutionRequest(
                market_id="m-sell",
                token_id="tok-sell",
                side="sell",
                notional=0.8,
                client_order_id="managed-exit:tok-sell",
                limit_price=0.4,
            ),
        ),
        raising=False,
    )
    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4714,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-sell",),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=1.0,
        allocation_bankroll=2.0,
        allocation_max_notional_per_market=1.0,
        allocation_max_notional_per_family=2.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=2,
        executor_max_live_notional_per_cycle=2.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert len(captured_requests) == 1
    assert captured_requests[0].client_order_id == "managed-exit:tok-sell"
    assert summary["managed_exit_submitted"] == 1
    assert summary["execution_reason_counts"].get("conditional_token_balance_insufficient", 0) == 1


def test_load_managed_inventory_positions_uses_top_level_taker_trade_when_needed(tmp_path, monkeypatch) -> None:
    class _FakeClient:
        def get_orders(self):
            return []

        def get_trades(self):
            return [
                {
                    "owner": "api-key",
                    "asset_id": "tok-top-level",
                    "side": "buy",
                    "size": "3.5",
                    "price": "0.42",
                    "match_time": "1",
                    "maker_orders": [],
                }
            ]

        def get_midpoint(self, token_id: str):
            return {"mid": 0.44}

    monkeypatch.setattr("src.run_cycle._build_live_account_client", lambda config: _FakeClient())

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        polymarket_api_key="api-key",
        polymarket_private_key="priv",
        polymarket_passphrase="pp",
        polymarket_l1_private_key="0x" + "1" * 64,
    )
    storage = JsonlStorage(root_dir=config.storage_dir)

    positions = _load_managed_inventory_positions(config, storage)

    assert len(positions) == 1
    assert positions[0].token_id == "tok-top-level"
    assert positions[0].quantity == pytest.approx(3.5)
    assert positions[0].avg_cost == pytest.approx(0.42)


def test_load_managed_inventory_positions_normalizes_fixed_math_sizes_and_live_status(tmp_path, monkeypatch) -> None:
    class _FakeClient:
        def get_orders(self):
            return [
                {
                    "status": "ORDER_STATUS_LIVE",
                    "side": "SELL",
                    "asset_id": "123456789",
                    "original_size": "2500000",
                    "size_matched": "500000",
                }
            ]

        def get_trades(self):
            return [
                {
                    "match_time": "1",
                    "maker_orders": [
                        {
                            "owner": "api-key",
                            "asset_id": "123456789",
                            "side": "BUY",
                            "matched_amount": "3500000",
                            "price": "0.42",
                        }
                    ],
                }
            ]

        def get_midpoint(self, token_id: str):
            return {"mid": 0.44}

    monkeypatch.setattr("src.run_cycle._build_live_account_client", lambda config: _FakeClient())

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        polymarket_api_key="api-key",
        polymarket_private_key="priv",
        polymarket_passphrase="pp",
        polymarket_l1_private_key="0x" + "1" * 64,
    )
    storage = JsonlStorage(root_dir=config.storage_dir)

    positions = _load_managed_inventory_positions(config, storage)

    assert len(positions) == 1
    assert positions[0].quantity == pytest.approx(3.5)
    assert positions[0].covered_sell_quantity == pytest.approx(2.0)


def test_run_single_cycle_records_execution_reason_side_counts(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-sell", "family": "spread_dislocation_mean_reversion", "market_id": "m-sell", "rule": []},
            {"id": "h-buy", "family": "spread_dislocation_mean_reversion", "market_id": "m-buy", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-sell",
                title="sell",
                rationale="r",
                confidence=0.95,
                metadata={
                    "market_id": "m-sell",
                    "token_id": "tok-sell",
                    "trade_side": "sell",
                    "order_notional": "1",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.61",
                    "signal_strength": "0.9",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
            Hypothesis(
                hypothesis_id="h-buy",
                title="buy",
                rationale="r",
                confidence=0.95,
                metadata={
                    "market_id": "m-buy",
                    "token_id": "tok-buy",
                    "trade_side": "buy",
                    "order_notional": "1",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.60",
                    "signal_strength": "0.9",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
        )

    def _fake_execute(request, *, config, guard_state, force_block):
        if request.side == "sell":
            return ExecutionResult(submitted=False, status="blocked", reasons=("conditional_token_balance_insufficient",))
        return ExecutionResult(submitted=False, status="blocked", reasons=("order_size_below_minimum",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4712,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-sell", "m-buy"),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=2.0,
        allocation_bankroll=4.0,
        allocation_max_notional_per_market=2.0,
        allocation_max_notional_per_family=4.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=2,
        executor_max_live_notional_per_cycle=10.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert summary["execution_reason_counts"] == {
        "conditional_token_balance_insufficient": 1,
        "order_size_below_minimum": 1,
    }
    assert summary["execution_reason_side_counts"] == {
        "conditional_token_balance_insufficient": {"sell": 1},
        "order_size_below_minimum": {"buy": 1},
    }


def test_run_single_cycle_records_execution_reason_family_counts(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-submitted",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-submit",
                "token_id": "tok-submit",
                "trade_side": "buy",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            },
            {
                "id": "h-cap-blocked",
                "family": "orderbook_imbalance_reversion",
                "market_id": "m-cap",
                "token_id": "tok-cap",
                "trade_side": "buy",
                "reference_price": 0.60,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            },
        ]

    def _fake_allocate(*args, **kwargs):
        return {"h-submitted": 1.0, "h-cap-blocked": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block):
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-cap", reconciliation_status="accepted")

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4713,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-submit", "m-cap"),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=2.0,
        allocation_bankroll=4.0,
        allocation_max_notional_per_market=2.0,
        allocation_max_notional_per_family=4.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=1,
        executor_max_live_notional_per_cycle=10.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert summary["execution_reason_counts"].get("cycle_submit_cap_reached", 0) == 1
    assert summary["execution_reason_family_counts"] == {
        "cycle_submit_cap_reached": {"orderbook_imbalance_reversion": 1}
    }


def test_run_single_cycle_caps_real_submit_notional_per_cycle(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-notional-1", "family": "spread_dislocation_mean_reversion", "market_id": "m-notional", "token_id": "tok-n-1", "trade_side": "buy", "reference_price": 0.61, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 12000, "rule": []},
            {"id": "h-notional-2", "family": "spread_dislocation_mean_reversion", "market_id": "m-notional", "token_id": "tok-n-2", "trade_side": "buy", "reference_price": 0.60, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 12000, "rule": []},
        ]

    def _fake_allocate(*args, **kwargs):
        return {"h-notional-1": 1.6, "h-notional-2": 1.0}

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=True, status="submitted", reasons=(), order_id="ord-2", reconciliation_status="accepted")

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=472,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-notional",),
        execution_mode="live_canary",
        executor_dry_run=False,
        polymarket_api_key="key",
        polymarket_private_key="priv",
        max_order_notional=2.0,
        feedback_min_samples=1,
        promote_threshold=0.7,
        executor_max_live_submits_per_cycle=5,
        executor_max_live_notional_per_cycle=2.0,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert len(captured_requests) == 1
    assert summary["live_submit_attempts_in_cycle"] == 1
    assert summary["live_submit_notional_attempted"] == pytest.approx(1.6)
    assert summary["executions_cycle_cap_blocked"] >= 1
    assert summary["execution_status_counts"] == {"blocked": 1, "submitted": 1}
    assert summary["execution_reason_counts"].get("cycle_notional_cap_reached", 0) >= 1


def test_run_single_cycle_blocks_execution_when_allocator_approves_no_budget(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-low-budget", "family": "spread_dislocation_mean_reversion", "market_id": "m-low-budget", "token_id": "tok-low-budget", "trade_side": "buy", "reference_price": 0.51, "signal_strength": 0.9, "liquidity_score": 0.8, "volume": 15000, "rule": []}
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=47,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-low-budget",),
        allocation_bankroll=0.0,
        execution_mode="live_canary",
        executor_dry_run=True,
    )

    summary = run_single_cycle(config)

    assert summary["allocator_candidates"] == 1
    assert summary["allocated_notional_total"] == 0
    assert summary["executions_allocation_blocked"] == 1
    assert captured_requests == []


def test_run_single_cycle_uses_max_order_notional_for_scanner_rows(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-default-notional",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-safe",
                "token_id": "tok-safe",
                "trade_side": "buy",
                "reference_price": 0.61,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "order_notional": 5.0,
                "rule": [],
            }
        ]

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=4710,
        enable_live=True,
        kill_switch=False,
        max_order_notional=1.0,
        allowed_markets=("m-safe",),
        allocation_bankroll=1.0,
        allocation_max_notional_per_market=1.0,
        allocation_max_notional_per_family=1.0,
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.0,
        promote_threshold=0.7,
        monitor_threshold=0.4,
    )

    summary = run_single_cycle(config)

    assert summary["live_block_reason_counts"].get("order_notional_too_large", 0) == 0
    assert summary["executions_dry_run"] == 1
    assert captured_requests
    assert captured_requests[0].notional <= 1.0


def test_run_single_cycle_wires_auto_calibration_and_runtime_metrics(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(2, "h2", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(3, "h3", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(4, "h4", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(5, "h5", "m3", "monitor", "ok", 0.7, 0.7, "ok", False),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-auto", "family": "spread_dislocation_mean_reversion", "market_id": "m-auto", "token_id": "tok-auto", "trade_side": "buy", "reference_price": 0.55, "signal_strength": 0.9, "liquidity_score": 0.7, "volume": 12000, "spread_bps": 18, "rule": []}
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=48,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=100,
        calibration_target_promote_rate=0.4,
        calibration_tolerance=0.05,
        calibration_threshold_step=0.05,
        calibration_min_samples=5,
    )

    summary = run_single_cycle(config)

    assert summary["calibration_report"] is not None
    assert summary["calibration_report"]["action"] == "tighten"
    assert summary["runtime_regime_metrics"]["fill_rate"] > 0
    assert summary["runtime_drift_metrics"]["realized_fill_rate"] > 0


def test_run_single_cycle_preserves_spread_signal_in_runtime_regime_metrics(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-wide", "family": "spread_dislocation_mean_reversion", "market_id": "m-wide", "token_id": "tok-wide", "trade_side": "buy", "reference_price": 0.52, "signal_strength": 0.9, "liquidity_score": 0.7, "volume": 9000, "spread_bps": 150, "rule": []}
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=49,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_regime_metrics"]["spread_bps"] == 150.0
    assert summary["regime_state"] in {"monitor", "halt"}


def test_run_single_cycle_normalizes_low_reference_spread_in_runtime_regime_metrics(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-low-ref",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-low-ref",
                "token_id": "tok-low-ref",
                "trade_side": "buy",
                "reference_price": 0.05,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "spread_bps": 2000,
                "rule": [],
            },
            {
                "id": "h-mid-ref",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-mid-ref",
                "token_id": "tok-mid-ref",
                "trade_side": "buy",
                "reference_price": 0.6,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "spread_bps": 80,
                "rule": [],
            },
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=50,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    # h-low-ref spread: 2000 bps @ 0.05 reference becomes 125 bps on 0.8 floor.
    # Median of [125, 80] => 102.5 bps.
    assert summary["runtime_regime_metrics"]["spread_bps"] == pytest.approx(102.5)
    assert summary["regime_state"] != "halt"


def test_safe_float_returns_default_for_non_finite_values() -> None:
    assert _safe_float(float("inf"), 7.5) == 7.5
    assert _safe_float(float("-inf"), 7.5) == 7.5


def test_apply_cli_overrides_ignores_non_finite_max_order_notional(tmp_path) -> None:
    base = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        max_order_notional=2.5,
    )
    args = argparse.Namespace(
        storage_dir=None,
        artifacts_dir=None,
        market_limit=None,
        cycle_id=None,
        live_enabled=False,
        disable_kill_switch=False,
        max_order_notional=float("inf"),
        allowed_markets=None,
        execution_mode=None,
        executor_no_dry_run=False,
    )

    overridden = apply_cli_overrides(base, args)

    assert overridden.max_order_notional == 2.5


def test_run_single_cycle_blocks_execution_when_allocator_notional_exceeds_live_limit(tmp_path, monkeypatch) -> None:
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-over",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-safe",
                "token_id": "tok-1",
                "trade_side": "buy",
                "reference_price": 0.5,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 10000,
                "rule": [],
            }
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-over",
                title="t",
                rationale="r",
                confidence=0.9,
                metadata={
                    "market_id": "m-safe",
                    "token_id": "tok-1",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.5",
                    "signal_strength": "0.9",
                    "liquidity_score": "0.8",
                    "volume": "10000",
                },
            ),
        )

    def _fake_allocate(*args, **kwargs):
        return {"h-over": 9.0}

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=51,
        enable_live=True,
        kill_switch=False,
        max_order_notional=2.0,
        allowed_markets=("m-safe",),
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.0,
    )

    summary = run_single_cycle(config)

    assert captured_requests == []
    assert summary["executions_blocked"] >= 1
    assert summary["execution_reason_counts"].get("order_notional_too_large", 0) >= 1


def test_run_single_cycle_regime_fill_rate_not_tied_to_trade_side(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-no-side",
                "family": "oracle_lag_update_lag",
                "market_id": "m-no-side",
                "token_id": "tok-no-side",
                # intentionally no trade_side field
                "reference_price": 0.53,
                "signal_strength": 0.88,
                "liquidity_score": 0.75,
                "volume": 8000,
                "spread_bps": 22,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=52,
        enable_live=False,
        kill_switch=True,
    )

    summary = run_single_cycle(config)

    assert summary["runtime_regime_metrics"]["fill_rate"] > 0.6


def test_run_single_cycle_uses_cycle_index_when_auto_calibration_enabled_without_cycle_id(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path / "storage")
    storage.save_decision_journal(
        [
            DecisionJournalEntry(1, "h1", "m1", "promote", "ok", 0.9, 0.9, "ok", True),
            DecisionJournalEntry(2, "h2", "m2", "promote", "ok", 0.9, 0.9, "ok", True),
            # legacy timestamp-style cycle id; should not define next calibration index
            DecisionJournalEntry(1_710_000_000, "h-ts", "m-ts", "promote", "ok", 0.9, 0.9, "ok", True),
        ]
    )

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-auto",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-auto",
                "token_id": "tok-auto",
                "trade_side": "buy",
                "reference_price": 0.52,
                "signal_strength": 0.8,
                "liquidity_score": 0.7,
                "volume": 7000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=None,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=30,
        calibration_min_samples=1,
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 3


def test_run_single_cycle_uses_artifact_history_for_next_auto_calibration_cycle_id(tmp_path, monkeypatch) -> None:
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    (artifacts_dir / "cycle-3.json").write_text("{}", encoding="utf-8")

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-auto-artifact",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-auto-artifact",
                "token_id": "tok-auto-artifact",
                "trade_side": "buy",
                "reference_price": 0.52,
                "signal_strength": 0.8,
                "liquidity_score": 0.7,
                "volume": 7000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=artifacts_dir,
        cycle_id=None,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=3,
        auto_calibration_window_cycles=30,
        calibration_min_samples=1,
    )

    summary = run_single_cycle(config)

    assert summary["cycle_id"] == 4


def test_run_single_cycle_sanitizes_invalid_calibration_inputs(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-cal",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-cal",
                "token_id": "tok-cal",
                "trade_side": "buy",
                "reference_price": 0.52,
                "signal_strength": 0.8,
                "liquidity_score": 0.7,
                "volume": 7000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=54,
        enable_live=False,
        kill_switch=True,
        auto_calibration_every_n_cycles=1,
        calibration_target_promote_rate=1.5,
        calibration_tolerance=1.5,
        calibration_threshold_step=0.0,
        calibration_min_samples=0,
    )

    summary = run_single_cycle(config)

    assert summary["calibration_report"] is not None


def test_run_single_cycle_sanitizes_invalid_allocator_inputs(tmp_path, monkeypatch) -> None:
    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {
                "id": "h-alloc",
                "family": "spread_dislocation_mean_reversion",
                "market_id": "m-alloc",
                "token_id": "tok-alloc",
                "trade_side": "buy",
                "reference_price": 0.55,
                "signal_strength": 0.9,
                "liquidity_score": 0.8,
                "volume": 12000,
                "rule": [],
            }
        ]

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=55,
        enable_live=False,
        kill_switch=True,
        allocation_max_notional_per_market=0.0,
        allocation_max_notional_per_family=-1.0,
        allocation_correlation_penalty=2.0,
    )

    summary = run_single_cycle(config)

    assert "allocated_notional_total" in summary


def test_run_single_cycle_allocator_excludes_score_blocked_candidates(tmp_path, monkeypatch) -> None:
    captured_metric_ids: list[str] = []
    captured_requests = []

    def _fake_scan(self, limit: int = 50) -> list[dict]:
        return [
            {"id": "h-high", "family": "spread_dislocation_mean_reversion", "market_id": "m-high", "rule": []},
            {"id": "h-low", "family": "spread_dislocation_mean_reversion", "market_id": "m-low", "rule": []},
        ]

    def _fake_hypotheses(scan_rows: list[dict], feedback_summary=None) -> tuple[Hypothesis, ...]:
        return (
            Hypothesis(
                hypothesis_id="h-high",
                title="high",
                rationale="r",
                confidence=0.95,
                metadata={
                    "market_id": "m-high",
                    "token_id": "tok-high",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.55",
                    "signal_strength": "0.95",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
            Hypothesis(
                hypothesis_id="h-low",
                title="low",
                rationale="r",
                confidence=0.81,
                metadata={
                    "market_id": "m-low",
                    "token_id": "tok-low",
                    "order_notional": "2",
                    "trade_side": "buy",
                    "family": "spread_dislocation_mean_reversion",
                    "reference_price": "0.55",
                    "signal_strength": "0.81",
                    "liquidity_score": "0.8",
                    "volume": "12000",
                },
            ),
        )

    def _fake_allocate(*, metrics, bankroll, config, confidence_aware_bankroll):
        captured_metric_ids.extend(metric.hypothesis_id for metric in metrics)
        return {metric.hypothesis_id: 1.0 for metric in metrics}

    def _fake_execute(request, *, config, guard_state, force_block):
        captured_requests.append(request)
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    monkeypatch.setattr("src.run_cycle.InefficiencyScanner.scan", _fake_scan)
    monkeypatch.setattr("src.run_cycle._build_hypotheses", _fake_hypotheses)
    monkeypatch.setattr("src.run_cycle.allocate_notional_by_risk", _fake_allocate)
    monkeypatch.setattr("src.run_cycle.execute_live_order", _fake_execute)

    config = CycleRunnerConfig(
        storage_dir=tmp_path / "storage",
        artifacts_dir=tmp_path / "artifacts",
        cycle_id=56,
        enable_live=True,
        kill_switch=False,
        allowed_markets=("m-high", "m-low"),
        execution_mode="live_canary",
        executor_dry_run=True,
        execution_min_adjusted_score=0.9,
    )

    summary = run_single_cycle(config)

    assert "h-high" in captured_metric_ids
    assert "h-low" not in captured_metric_ids
    assert summary["executions_score_blocked"] >= 1
    assert len(captured_requests) == 1
    assert captured_requests[0].market_id == "m-high"


def test_load_config_from_env_rejects_invalid_live_cap_env_values(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE", "not-an-int")
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE", "not-a-float")

    with pytest.raises(ValueError):
        load_config_from_env()


def test_load_config_from_env_rejects_non_positive_live_cap_env_values(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE", "0")
    monkeypatch.setenv("AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE", "-1")

    with pytest.raises(ValueError):
        load_config_from_env()


def test_load_config_from_env_parses_auto_allowlist_family_priority(monkeypatch) -> None:
    monkeypatch.setenv(
        "AI_SCREENER_AUTO_ALLOWLIST_FAMILY_PRIORITY",
        " momentum_exhaustion_reversal , spread_dislocation_mean_reversion ",
    )

    cfg = load_config_from_env()

    assert cfg.auto_allowlist_family_priority == (
        "momentum_exhaustion_reversal",
        "spread_dislocation_mean_reversion",
    )


def test_load_config_from_env_parses_auto_allowlist_near_cutoff_limit(monkeypatch) -> None:
    monkeypatch.setenv("AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_LIMIT", "3")

    cfg = load_config_from_env()

    assert cfg.auto_allowlist_near_cutoff_limit == 3


def test_load_config_from_env_defaults_signature_type_for_proxy_funder(monkeypatch) -> None:
    monkeypatch.setenv("POLY_ADDRESS", "0x1111111111111111111111111111111111111111")
    monkeypatch.setenv("POLY_FUNDER_ADDRESS", "0x2222222222222222222222222222222222222222")
    monkeypatch.delenv("POLYMARKET_SIGNATURE_TYPE", raising=False)

    cfg = load_config_from_env()

    assert cfg.polymarket_address == "0x1111111111111111111111111111111111111111"
    assert cfg.polymarket_funder_address == "0x2222222222222222222222222222222222222222"
    assert cfg.polymarket_signature_type == 2


def test_load_config_from_env_keeps_proxy_funder_blank_when_not_explicitly_set(monkeypatch) -> None:
    monkeypatch.setenv("POLY_ADDRESS", "0x1111111111111111111111111111111111111111")
    monkeypatch.delenv("POLY_FUNDER_ADDRESS", raising=False)
    monkeypatch.delenv("POLYMARKET_FUNDER_ADDRESS", raising=False)
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "2")

    cfg = load_config_from_env()

    assert cfg.polymarket_address == "0x1111111111111111111111111111111111111111"
    assert cfg.polymarket_funder_address == ""
    assert cfg.polymarket_signature_type == 2


def test_load_config_from_env_honors_signature_type_override(monkeypatch) -> None:
    monkeypatch.setenv("POLY_ADDRESS", "0x1111111111111111111111111111111111111111")
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "1")
    monkeypatch.setenv("POLYMARKET_CHAIN_ID", "137")

    cfg = load_config_from_env()

    assert cfg.polymarket_signature_type == 1
    assert cfg.polymarket_chain_id == 137


def test_load_config_from_env_rejects_invalid_polymarket_signature_type(monkeypatch) -> None:
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "oops")

    with pytest.raises(ValueError):
        load_config_from_env()
