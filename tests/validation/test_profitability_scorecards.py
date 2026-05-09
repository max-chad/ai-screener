from __future__ import annotations

import json
from dataclasses import replace

from src.validation.profitability_scorecards import (
    ProfitabilityScorecardConfig,
    build_family_profitability_scorecards,
    build_family_profitability_window_stability,
    build_forecast_policy_shadow_pnl_counterfactual,
    profitability_scorecard_artifact_fields,
)
from src.validation.shadow_pnl import ShadowTradeObservation


def _observation(
    *,
    cycle_id: int,
    family: str,
    pnl: float | None = None,
    status: str = "observed",
    executable_notional: float = 2.0,
    requested_notional: float = 2.0,
    entry_edge_bps: float = 25.0,
    markout_5m_bps: float | None = 40.0,
    markout_30m_bps: float | None = None,
    markout_30m_status: str = "pending",
    candidate_key: str | None = None,
    market_id: str | None = None,
    entry_ts: float | None = None,
) -> ShadowTradeObservation:
    resolution_status = "resolved" if pnl is not None else "pending"
    if pnl is None:
        win_loss = ""
    elif pnl > 0.0:
        win_loss = "win"
    elif pnl < 0.0:
        win_loss = "loss"
    else:
        win_loss = "flat"
    markout_status = []
    if markout_5m_bps is not None:
        markout_status.append(("5m", "observed"))
    else:
        markout_status.append(("5m", "pending"))
    markout_status.append(("30m", markout_30m_status))
    markout_status.append(("2h", "pending"))
    markout_status.append(("24h", "pending"))
    return ShadowTradeObservation(
        cycle_id=cycle_id,
        candidate_key=candidate_key or f"{family}-{cycle_id}",
        market_id=market_id or f"market-{family}",
        token_id=f"token-{family}",
        family=family,
        trade_side="buy",
        observation_status=status,
        entry_price=0.5 if status == "observed" else None,
        simulated_fill_price=0.5 if status == "observed" else None,
        requested_notional=requested_notional,
        executable_notional=executable_notional,
        fee_notional=0.0,
        spread_slippage_bps=0.0,
        executable_edge_bps=entry_edge_bps,
        net_entry_edge_bps=entry_edge_bps,
        blocked_reasons=() if status == "observed" else ("blocked_fixture",),
        entry_ts=entry_ts if entry_ts is not None else 1_000.0 + cycle_id,
        markout_5m_bps=markout_5m_bps,
        markout_30m_bps=markout_30m_bps,
        markout_2h_bps=None,
        markout_24h_bps=None,
        markout_status_by_horizon=tuple(markout_status),
        resolution_status=resolution_status,
        resolved_win_loss=win_loss,
        net_resolution_pnl=pnl,
    )


def _config(**overrides: object) -> ProfitabilityScorecardConfig:
    values = dict(
        min_shadow_trade_candidates=4,
        min_resolved_or_markout_samples=4,
        intended_live_order_size=1.0,
        max_drawdown_risk_cap=20.0,
        live_readiness_blockers=(),
    )
    values.update(overrides)
    return ProfitabilityScorecardConfig(**values)  # type: ignore[arg-type]


def test_strong_positive_family_becomes_candidate_live_canary_with_enough_evidence() -> None:
    observations = [
        _observation(cycle_id=1, family="strong", pnl=1.0),
        _observation(cycle_id=2, family="strong", pnl=1.2),
        _observation(cycle_id=3, family="strong", pnl=0.9),
        _observation(cycle_id=4, family="strong", pnl=1.1),
    ]

    [scorecard] = build_family_profitability_scorecards(observations, config=_config())

    assert scorecard.family == "strong"
    assert scorecard.sample_count == 4
    assert scorecard.resolved_count == 4
    assert scorecard.resolved_or_markout_sample_count == 4
    assert scorecard.net_pnl_mean > 0.0
    assert scorecard.net_pnl_median >= 0.0
    assert scorecard.lower_confidence_bound_net_pnl >= 0.0
    assert scorecard.capacity_p10_notional >= 1.0
    assert scorecard.evidence_quality_label == "sufficient_evidence"
    assert scorecard.profitability_label == "candidate_live_canary"
    assert scorecard.recommended_action == "advisory_candidate_live_canary_review"
    assert scorecard.advisory_only is True
    assert scorecard.not_for_runtime_policy is True
    assert scorecard.gate_failures == ()


def test_thin_positive_family_remains_insufficient_evidence() -> None:
    observations = [
        _observation(cycle_id=1, family="thin", pnl=3.0),
        _observation(cycle_id=2, family="thin", pnl=3.5),
    ]

    [scorecard] = build_family_profitability_scorecards(observations, config=_config())

    assert scorecard.profitability_label == "insufficient_evidence"
    assert "min_shadow_trade_candidates" in scorecard.gate_failures
    assert "min_resolved_or_markout_samples" in scorecard.gate_failures
    assert scorecard.recommended_action == "advisory_collect_more_evidence"


def test_sparse_one_off_positive_pnl_is_blocked_by_repeatability_gates() -> None:
    observations = [
        _observation(cycle_id=1, family="politics", pnl=20.0, candidate_key=f"politics-{index}")
        for index in range(6)
    ]

    [scorecard] = build_family_profitability_scorecards(
        observations,
        config=_config(
            min_shadow_trade_candidates=6,
            min_resolved_or_markout_samples=6,
            min_independent_cycle_count=3,
            min_independent_day_count=2,
            min_market_family_count=2,
        ),
    )

    assert scorecard.net_pnl_mean > 0.0
    assert scorecard.independent_cycle_count == 1
    assert scorecard.independent_day_count == 1
    assert scorecard.market_family_count == 1
    assert scorecard.category_repeatability_met is False
    assert scorecard.profitability_label == "positive_watch"
    assert scorecard.repeatability_blockers == (
        "min_independent_cycle_count",
        "min_independent_day_count",
        "min_market_family_count",
    )
    assert "min_independent_cycle_count" in scorecard.gate_failures
    assert "min_independent_day_count" in scorecard.gate_failures
    assert "min_market_family_count" in scorecard.gate_failures
    row = scorecard.to_dict()
    assert row["repeatability_blockers"] == [
        "min_independent_cycle_count",
        "min_independent_day_count",
        "min_market_family_count",
    ]
    assert row["repeatability_advisory_only"] is True
    assert row["repeatability_not_for_runtime_policy"] is True


def test_repeated_positive_evidence_can_clear_repeatability_gates_after_thresholds() -> None:
    day = 86_400.0
    observations = [
        _observation(cycle_id=1, family="sports", pnl=1.0, market_id="market-a", entry_ts=day),
        _observation(cycle_id=2, family="sports", pnl=1.1, market_id="market-a", entry_ts=day),
        _observation(cycle_id=3, family="sports", pnl=1.2, market_id="market-b", entry_ts=day * 2),
        _observation(cycle_id=4, family="sports", pnl=1.3, market_id="market-b", entry_ts=day * 2),
    ]

    [scorecard] = build_family_profitability_scorecards(
        observations,
        config=_config(
            min_independent_cycle_count=3,
            min_independent_day_count=2,
            min_market_family_count=2,
        ),
    )

    assert scorecard.independent_cycle_count == 4
    assert scorecard.independent_day_count == 2
    assert scorecard.market_family_count == 2
    assert scorecard.category_repeatability_met is True
    assert scorecard.repeatability_blockers == ()
    assert scorecard.profitability_label == "candidate_live_canary"


def test_negative_family_becomes_negative_edge_kill_with_sufficient_evidence() -> None:
    observations = [
        _observation(cycle_id=1, family="bad", pnl=-1.0),
        _observation(cycle_id=2, family="bad", pnl=-0.5),
        _observation(cycle_id=3, family="bad", pnl=-0.25),
        _observation(cycle_id=4, family="bad", pnl=-0.75),
    ]

    [scorecard] = build_family_profitability_scorecards(observations, config=_config())

    assert scorecard.evidence_quality_label == "sufficient_evidence"
    assert scorecard.net_pnl_mean < 0.0
    assert scorecard.profitability_label == "negative_edge_kill"
    assert scorecard.recommended_action == "advisory_review_negative_edge"


def test_high_variance_positive_family_becomes_noisy_monitor() -> None:
    observations = [
        _observation(cycle_id=1, family="noisy", pnl=5.0),
        _observation(cycle_id=2, family="noisy", pnl=5.0),
        _observation(cycle_id=3, family="noisy", pnl=-8.0),
        _observation(cycle_id=4, family="noisy", pnl=5.0),
    ]

    [scorecard] = build_family_profitability_scorecards(observations, config=_config(max_drawdown_risk_cap=20.0))

    assert scorecard.net_pnl_mean > 0.0
    assert scorecard.lower_confidence_bound_net_pnl < 0.0
    assert scorecard.profitability_label == "noisy_monitor"
    assert scorecard.recommended_action == "advisory_monitor_noisy_family"


def test_positive_family_missing_capacity_or_readiness_remains_positive_watch() -> None:
    low_capacity = [
        _observation(cycle_id=1, family="small", pnl=1.0, executable_notional=0.5),
        _observation(cycle_id=2, family="small", pnl=1.1, executable_notional=0.5),
        _observation(cycle_id=3, family="small", pnl=1.2, executable_notional=0.5),
        _observation(cycle_id=4, family="small", pnl=1.3, executable_notional=0.5),
    ]
    readiness_blocked = [
        _observation(cycle_id=1, family="readiness", pnl=1.0),
        _observation(cycle_id=2, family="readiness", pnl=1.1),
        _observation(cycle_id=3, family="readiness", pnl=1.2),
        _observation(cycle_id=4, family="readiness", pnl=1.3),
    ]

    scorecards = build_family_profitability_scorecards(
        low_capacity + readiness_blocked,
        config=_config(
            live_readiness_blockers=(
                " compatibility_mode_legacy_only ",
                "",
                "compatibility_mode_legacy_only",
                "runtime_heartbeat_unknown",
            )
        ),
    )
    small, readiness = scorecards

    assert small.profitability_label == "positive_watch"
    assert "capacity_p10_notional" in small.gate_failures
    assert "live_readiness_clear" in small.gate_failures
    assert readiness.profitability_label == "positive_watch"
    assert "live_readiness_clear" in readiness.gate_failures
    assert readiness.live_readiness_blockers == ("compatibility_mode_legacy_only", "runtime_heartbeat_unknown")
    readiness_row = readiness.to_dict()
    assert readiness_row["live_readiness_blockers"] == ["compatibility_mode_legacy_only", "runtime_heartbeat_unknown"]
    assert readiness_row["live_readiness_blocker_counts"] == {
        "compatibility_mode_legacy_only": 1,
        "runtime_heartbeat_unknown": 1,
    }
    payload = profitability_scorecard_artifact_fields(scorecards)
    assert payload["profitability_live_readiness_blockers"] == [
        "compatibility_mode_legacy_only",
        "runtime_heartbeat_unknown",
    ]
    assert payload["profitability_live_readiness_blocked_families"] == ["readiness", "small"]
    assert payload["profitability_live_readiness_blocked_family_count"] == 2
    assert payload["profitability_live_readiness_blocker_family_counts"] == {
        "compatibility_mode_legacy_only": 2,
        "runtime_heartbeat_unknown": 2,
    }


def test_scorecards_surface_execution_quality_diagnostics_without_policy_gate_changes() -> None:
    observations = [
        _observation(cycle_id=1, family="partial", pnl=1.0, executable_notional=1.0, requested_notional=2.0),
        _observation(cycle_id=2, family="partial", pnl=1.1, executable_notional=1.5, requested_notional=3.0),
        _observation(cycle_id=3, family="partial", pnl=1.2, executable_notional=2.0, requested_notional=2.0),
        _observation(cycle_id=4, family="partial", pnl=1.3, executable_notional=2.0, requested_notional=2.0),
    ]
    observations[0] = replace(observations[0], blocked_reasons=("orderbook_walk_fill", "partial_fill"))
    observations[1] = replace(observations[1], blocked_reasons=("orderbook_walk_fill", "partial_fill"))
    observations[2] = replace(observations[2], blocked_reasons=("orderbook_walk_fill",))

    [scorecard] = build_family_profitability_scorecards(observations, config=_config())
    payload = profitability_scorecard_artifact_fields([scorecard])
    row = payload["family_profitability_scorecards"][0]

    assert scorecard.profitability_label == "candidate_live_canary"
    assert "fill_adjustment_reason_counts" not in scorecard.gate_results
    assert row["fill_adjustment_reason_counts"] == {"orderbook_walk_fill": 3, "partial_fill": 2}
    assert row["partial_fill_rate"] == 0.5
    assert row["orderbook_walk_fill_rate"] == 0.75
    assert row["executable_notional_share"] == 0.722222
    assert row["execution_quality_advisory_only"] is True
    assert row["execution_quality_not_for_runtime_policy"] is True


def test_pending_missing_outcomes_and_unobserved_markouts_are_not_zero_filled() -> None:
    observations = [
        _observation(cycle_id=1, family="mixed", pnl=1.0, markout_5m_bps=100.0, markout_30m_bps=999.0, markout_30m_status="pending"),
        _observation(cycle_id=2, family="mixed", pnl=3.0, markout_5m_bps=None, markout_30m_bps=999.0, markout_30m_status="stale"),
        _observation(cycle_id=3, family="mixed", pnl=None, markout_5m_bps=50.0, markout_30m_bps=999.0, markout_30m_status="pending"),
        _observation(cycle_id=4, family="mixed", pnl=None, markout_5m_bps=None, markout_30m_bps=999.0, markout_30m_status="pending"),
    ]

    [scorecard] = build_family_profitability_scorecards(observations, config=_config())

    assert scorecard.resolved_count == 2
    assert scorecard.resolved_or_markout_sample_count == 3
    assert scorecard.net_pnl_mean == 2.0
    assert scorecard.net_pnl_median == 2.0
    assert scorecard.markout_mean_bps_by_horizon == {
        "5m": 75.0,
        "15m": 0.0,
        "30m": 0.0,
        "1h": 0.0,
        "2h": 0.0,
        "4h": 0.0,
        "24h": 0.0,
    }
    assert scorecard.markout_observed_count_by_horizon == {
        "5m": 2,
        "15m": 0,
        "30m": 0,
        "1h": 0,
        "2h": 0,
        "4h": 0,
        "24h": 0,
    }


def test_one_resolved_pnl_plus_many_markouts_cannot_clear_canary_lcb_gate() -> None:
    observations = [
        _observation(cycle_id=1, family="thin-realized", pnl=1.0),
        _observation(cycle_id=2, family="thin-realized", pnl=None, markout_5m_bps=30.0),
        _observation(cycle_id=3, family="thin-realized", pnl=None, markout_5m_bps=35.0),
        _observation(cycle_id=4, family="thin-realized", pnl=None, markout_5m_bps=40.0),
    ]

    [scorecard] = build_family_profitability_scorecards(observations, config=_config())

    assert scorecard.resolved_count == 1
    assert scorecard.resolved_or_markout_sample_count == 4
    assert scorecard.lower_confidence_bound_net_pnl is None
    assert scorecard.profitability_label == "noisy_monitor"
    assert "lower_confidence_bound_net_pnl" in scorecard.gate_failures


def test_scorecards_sort_deterministically_and_emit_json_safe_artifact_fields() -> None:
    observations = [
        *[_observation(cycle_id=i, family="thin", pnl=4.0) for i in range(1, 3)],
        *[_observation(cycle_id=i, family="bad", pnl=-1.0) for i in range(1, 5)],
        *[_observation(cycle_id=i, family="strong", pnl=1.0) for i in range(1, 5)],
    ]

    scorecards = build_family_profitability_scorecards(observations, config=_config())
    payload = profitability_scorecard_artifact_fields(scorecards)

    assert [row.family for row in scorecards] == ["strong", "bad", "thin"]
    assert payload["profitability_scorecard_schema_version"] == "family_profitability_scorecard_v1"
    assert payload["profitability_advisory_only"] is True
    assert payload["candidate_live_canary_families"] == ["strong"]
    assert payload["negative_edge_kill_families"] == ["bad"]
    assert payload["insufficient_evidence_families"] == ["thin"]
    assert payload["family_profitability_scorecards"][0]["family"] == "strong"
    assert payload["family_profitability_scorecards"][0]["not_for_runtime_policy"] is True


def test_window_stability_labels_repeated_positive_family_without_runtime_policy_claims() -> None:
    observations = [
        _observation(cycle_id=1, family="stable", pnl=1.0),
        _observation(cycle_id=1, family="stable", pnl=1.1, candidate_key="stable-1b"),
        _observation(cycle_id=2, family="stable", pnl=1.2),
        _observation(cycle_id=2, family="stable", pnl=1.0, candidate_key="stable-2b"),
        _observation(cycle_id=3, family="stable", pnl=1.3),
        _observation(cycle_id=3, family="stable", pnl=1.2, candidate_key="stable-3b"),
    ]

    payload = build_family_profitability_window_stability(
        observations,
        config=_config(min_shadow_trade_candidates=6, min_resolved_or_markout_samples=6),
        window_cycle_count=1,
        min_windows=3,
        min_resolved_or_markout_samples_per_window=2,
        min_resolved_pnl_samples_per_window=2,
    )

    assert payload["window_stability_schema_version"] == "family_profitability_window_stability_v1"
    assert payload["window_stability_advisory_only"] is True
    assert payload["window_stability_not_for_runtime_policy"] is True
    assert payload["stable_positive_net_pnl_families"] == ["stable"]
    [stable] = payload["family_window_stability_scorecards"]
    assert stable["family"] == "stable"
    assert stable["stability_label"] == "stable_positive"
    assert stable["recommended_action"] == "advisory_stable_positive_review_only"
    assert stable["window_count"] == 3
    assert stable["material_window_count"] == 3
    assert stable["positive_window_count"] == 3
    assert stable["negative_window_count"] == 0
    assert stable["pnl_sign_flip_count"] == 0
    assert stable["worst_window_mean_net_resolution_pnl"] > 0.0
    assert stable["aggregate_mean_net_resolution_pnl"] > 0.0
    assert stable["advisory_only"] is True
    assert stable["not_for_runtime_policy"] is True
    assert json.loads(json.dumps(payload, allow_nan=False)) == payload


def test_window_stability_surfaces_live_readiness_blockers_without_stable_positive_claim() -> None:
    observations = [
        _observation(cycle_id=1, family="blocked-stable", pnl=1.0),
        _observation(cycle_id=1, family="blocked-stable", pnl=1.1, candidate_key="blocked-stable-1b"),
        _observation(cycle_id=2, family="blocked-stable", pnl=1.2),
        _observation(cycle_id=2, family="blocked-stable", pnl=1.0, candidate_key="blocked-stable-2b"),
        _observation(cycle_id=3, family="blocked-stable", pnl=1.3),
        _observation(cycle_id=3, family="blocked-stable", pnl=1.2, candidate_key="blocked-stable-3b"),
    ]

    payload = build_family_profitability_window_stability(
        observations,
        config=_config(
            min_shadow_trade_candidates=6,
            min_resolved_or_markout_samples=6,
            live_readiness_blockers=(
                " runtime_heartbeat_unknown ",
                "",
                "runtime_heartbeat_unknown",
                "legacy_transport_active",
            ),
        ),
        window_cycle_count=1,
        min_windows=3,
        min_resolved_or_markout_samples_per_window=2,
        min_resolved_pnl_samples_per_window=2,
    )

    assert payload["stable_positive_net_pnl_families"] == []
    assert payload["unstable_positive_families"] == ["blocked-stable"]
    assert payload["window_stability_config"]["live_readiness_blockers"] == [
        "runtime_heartbeat_unknown",
        "legacy_transport_active",
    ]
    [blocked] = payload["family_window_stability_scorecards"]
    assert blocked["stability_label"] == "unstable_positive"
    assert blocked["gate_results"]["live_readiness_clear"] is False
    assert "live_readiness_clear" in blocked["guardrail_failures"]
    assert blocked["live_readiness_blockers"] == ["runtime_heartbeat_unknown", "legacy_transport_active"]
    assert blocked["live_readiness_blocker_counts"] == {
        "runtime_heartbeat_unknown": 1,
        "legacy_transport_active": 1,
    }
    assert payload["window_stability_live_readiness_blockers"] == [
        "runtime_heartbeat_unknown",
        "legacy_transport_active",
    ]
    assert payload["window_stability_live_readiness_blocked_families"] == ["blocked-stable"]
    assert payload["window_stability_live_readiness_blocked_family_count"] == 1
    assert payload["window_stability_live_readiness_blocker_family_counts"] == {
        "runtime_heartbeat_unknown": 1,
        "legacy_transport_active": 1,
    }
    assert blocked["advisory_only"] is True
    assert blocked["not_for_runtime_policy"] is True



def test_window_stability_flags_strictly_decaying_positive_windows() -> None:
    observations = [
        _observation(cycle_id=1, family="decay", pnl=3.0),
        _observation(cycle_id=1, family="decay", pnl=3.0, candidate_key="decay-1b"),
        _observation(cycle_id=2, family="decay", pnl=2.0),
        _observation(cycle_id=2, family="decay", pnl=2.0, candidate_key="decay-2b"),
        _observation(cycle_id=3, family="decay", pnl=1.0),
        _observation(cycle_id=3, family="decay", pnl=1.0, candidate_key="decay-3b"),
    ]

    payload = build_family_profitability_window_stability(
        observations,
        config=_config(min_shadow_trade_candidates=6, min_resolved_or_markout_samples=6, max_drawdown_risk_cap=10.0),
        window_cycle_count=1,
        min_windows=3,
        min_resolved_or_markout_samples_per_window=2,
        min_resolved_pnl_samples_per_window=2,
    )

    assert payload["stable_positive_net_pnl_families"] == []
    assert payload["negative_or_decaying_families"] == ["decay"]
    [decay] = payload["family_window_stability_scorecards"]
    assert decay["aggregate_mean_net_resolution_pnl"] > 0.0
    assert decay["worst_window_mean_net_resolution_pnl"] > 0.0
    assert decay["stability_label"] == "negative_or_decaying"
    assert "windows_not_decaying" in decay["guardrail_failures"]


def test_window_stability_downgrades_aggregate_positive_family_with_negative_window() -> None:
    observations = [
        _observation(cycle_id=1, family="choppy", pnl=3.0),
        _observation(cycle_id=1, family="choppy", pnl=3.0, candidate_key="choppy-1b"),
        _observation(cycle_id=2, family="choppy", pnl=-2.0),
        _observation(cycle_id=2, family="choppy", pnl=-2.0, candidate_key="choppy-2b"),
        _observation(cycle_id=3, family="choppy", pnl=4.0),
        _observation(cycle_id=3, family="choppy", pnl=4.0, candidate_key="choppy-3b"),
    ]

    payload = build_family_profitability_window_stability(
        observations,
        config=_config(min_shadow_trade_candidates=6, min_resolved_or_markout_samples=6, max_drawdown_risk_cap=10.0),
        window_cycle_count=1,
        min_windows=3,
        min_resolved_or_markout_samples_per_window=2,
        min_resolved_pnl_samples_per_window=2,
    )

    assert payload["stable_positive_net_pnl_families"] == []
    assert payload["unstable_positive_families"] == ["choppy"]
    [choppy] = payload["family_window_stability_scorecards"]
    assert choppy["aggregate_mean_net_resolution_pnl"] > 0.0
    assert choppy["stability_label"] == "unstable_positive"
    assert choppy["negative_window_count"] == 1
    assert choppy["pnl_sign_flip_count"] == 2
    assert "all_material_windows_positive" in choppy["guardrail_failures"]


def test_window_stability_does_not_zero_fill_pending_only_outcomes() -> None:
    observations = [
        _observation(cycle_id=1, family="pending", pnl=None, markout_5m_bps=80.0),
        _observation(cycle_id=1, family="pending", pnl=None, markout_5m_bps=70.0, candidate_key="pending-1b"),
        _observation(cycle_id=2, family="pending", pnl=None, markout_5m_bps=75.0),
        _observation(cycle_id=2, family="pending", pnl=None, markout_5m_bps=85.0, candidate_key="pending-2b"),
    ]

    payload = build_family_profitability_window_stability(
        observations,
        config=_config(min_shadow_trade_candidates=4, min_resolved_or_markout_samples=4),
        window_cycle_count=1,
        min_windows=2,
        min_resolved_or_markout_samples_per_window=2,
        min_resolved_pnl_samples_per_window=2,
    )

    assert payload["stable_positive_net_pnl_families"] == []
    assert payload["insufficient_window_evidence_families"] == ["pending"]
    [pending] = payload["family_window_stability_scorecards"]
    assert pending["stability_label"] == "insufficient_window_evidence"
    assert pending["aggregate_resolved_pnl_sample_count"] == 0
    assert pending["aggregate_mean_net_resolution_pnl"] is None
    assert pending["worst_window_mean_net_resolution_pnl"] is None
    assert pending["positive_window_count"] == 0
    assert pending["material_window_count"] == 2
    assert pending["window_rollups"][0]["mean_net_resolution_pnl"] is None
    assert pending["window_rollups"][0]["mean_markout_5m_bps"] == 75.0
    assert "min_resolved_pnl_samples_per_window" in pending["guardrail_failures"]


def test_forecast_policy_shadow_pnl_counterfactual_compares_selection_policies_without_zero_filling() -> None:
    observations = [
        _observation(cycle_id=1, family="alpha", candidate_key="current-win", pnl=2.0, markout_5m_bps=40.0),
        _observation(cycle_id=2, family="alpha", candidate_key="current-loss", pnl=-1.0, markout_5m_bps=-30.0),
        _observation(cycle_id=3, family="alpha", candidate_key="hybrid-win", pnl=4.0, markout_5m_bps=120.0),
        _observation(cycle_id=4, family="drag", candidate_key="market-drag", pnl=-3.0, markout_5m_bps=-90.0),
        _observation(cycle_id=5, family="alpha", candidate_key="pending-hybrid", pnl=None, markout_5m_bps=80.0),
    ]
    memberships = {
        "current-win": ("current_policy", "no_forecast_gate", "family_only_forecast_gate", "market_prior_only", "hybrid_forecast"),
        "current-loss": ("current_policy", "no_forecast_gate", "market_prior_only"),
        "hybrid-win": ("no_forecast_gate", "family_only_forecast_gate", "hybrid_forecast"),
        "market-drag": ("no_forecast_gate", "market_prior_only"),
        "pending-hybrid": ("hybrid_forecast",),
    }

    payload = build_forecast_policy_shadow_pnl_counterfactual(
        observations,
        policy_memberships=memberships,
        min_resolved_or_markout_samples=1,
    )

    assert payload["forecast_policy_pnl_counterfactual_advisory_only"] is True
    assert payload["forecast_policy_pnl_counterfactual_not_for_runtime_policy"] is True
    assert json.loads(json.dumps(payload)) == payload
    current = payload["current_policy_shadow_pnl"]
    assert current["status"] == "available"
    assert current["advisory_only"] is True
    assert current["not_for_runtime_policy"] is True
    assert current["selected_count"] == 2
    assert current["observed_count"] == 2
    assert current["resolved_count"] == 2
    assert current["resolved_or_markout_sample_count"] == 2
    assert current["total_net_resolution_pnl"] == 1.0
    assert current["mean_net_resolution_pnl"] == 0.5
    assert current["median_net_resolution_pnl"] == 0.5
    assert payload["no_forecast_gate_shadow_pnl"]["total_net_resolution_pnl"] == 2.0
    assert payload["family_only_forecast_gate_shadow_pnl"]["family_counts"] == {"alpha": 2}
    assert payload["market_prior_only_shadow_pnl"]["total_net_resolution_pnl"] == -2.0
    assert payload["hybrid_forecast_shadow_pnl"]["selected_count"] == 3
    assert payload["hybrid_forecast_shadow_pnl"]["resolved_count"] == 2
    assert payload["hybrid_forecast_shadow_pnl"]["resolved_or_markout_sample_count"] == 3
    assert payload["hybrid_forecast_shadow_pnl"]["total_net_resolution_pnl"] == 6.0
    assert payload["hybrid_forecast_shadow_pnl"]["mean_markout_5m_bps"] == 80.0


def test_forecast_policy_shadow_pnl_counterfactual_does_not_zero_fill_pending_outcomes() -> None:
    observations = [
        _observation(cycle_id=1, family="alpha", candidate_key="pending-a", pnl=None, markout_5m_bps=60.0),
        _observation(cycle_id=2, family="alpha", candidate_key="pending-b", pnl=None, markout_5m_bps=40.0),
    ]

    payload = build_forecast_policy_shadow_pnl_counterfactual(
        observations,
        policy_memberships={
            "pending-a": ("hybrid_forecast",),
            "pending-b": ("hybrid_forecast",),
        },
        min_resolved_or_markout_samples=1,
    )
    hybrid = payload["hybrid_forecast_shadow_pnl"]

    assert hybrid["status"] == "pending_outcomes"
    assert hybrid["resolved_count"] == 0
    assert hybrid["resolved_pnl_sample_count"] == 0
    assert hybrid["resolved_or_markout_sample_count"] == 2
    assert hybrid["total_net_resolution_pnl"] is None
    assert hybrid["mean_net_resolution_pnl"] is None
    assert hybrid["median_net_resolution_pnl"] is None
    assert hybrid["mean_markout_5m_bps"] == 50.0


def test_forecast_policy_shadow_pnl_counterfactual_requires_enough_resolved_pnl_samples_for_available() -> None:
    observations = [
        _observation(cycle_id=1, family="alpha", candidate_key="resolved", pnl=2.0, markout_5m_bps=60.0),
        _observation(cycle_id=2, family="alpha", candidate_key="pending", pnl=None, markout_5m_bps=40.0),
    ]

    payload = build_forecast_policy_shadow_pnl_counterfactual(
        observations,
        policy_memberships={
            "resolved": ("hybrid_forecast",),
            "pending": ("hybrid_forecast",),
        },
        min_resolved_or_markout_samples=2,
    )
    hybrid = payload["hybrid_forecast_shadow_pnl"]

    assert hybrid["status"] == "insufficient_outcome_evidence"
    assert hybrid["resolved_pnl_sample_count"] == 1
    assert hybrid["resolved_or_markout_sample_count"] == 2
    assert hybrid["total_net_resolution_pnl"] == 2.0


def test_forecast_policy_shadow_pnl_counterfactual_fails_closed_when_policy_metadata_is_missing() -> None:
    observations = [
        _observation(cycle_id=1, family="alpha", candidate_key="current-win", pnl=2.0),
        _observation(cycle_id=2, family="alpha", candidate_key="current-loss", pnl=-1.0),
    ]

    payload = build_forecast_policy_shadow_pnl_counterfactual(
        observations,
        min_resolved_or_markout_samples=1,
    )

    assert payload["current_policy_shadow_pnl"]["status"] == "available"
    assert payload["current_policy_shadow_pnl"]["resolved_count"] == 2
    assert payload["no_forecast_gate_shadow_pnl"]["status"] == "not_computed"
    assert payload["family_only_forecast_gate_shadow_pnl"]["status"] == "not_computed"
    assert payload["market_prior_only_shadow_pnl"]["status"] == "not_computed"
    assert payload["hybrid_forecast_shadow_pnl"]["status"] == "not_computed"
    assert payload["hybrid_forecast_shadow_pnl"]["missing_policy_metadata_count"] == 2
