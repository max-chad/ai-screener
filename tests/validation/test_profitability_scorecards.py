from __future__ import annotations

from src.validation.profitability_scorecards import (
    ProfitabilityScorecardConfig,
    build_family_profitability_scorecards,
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
        market_id=f"market-{family}",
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
        entry_ts=1_000.0 + cycle_id,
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

    small, readiness = build_family_profitability_scorecards(
        low_capacity + readiness_blocked,
        config=_config(live_readiness_blockers=("compatibility_mode_legacy_only",)),
    )

    assert small.profitability_label == "positive_watch"
    assert "capacity_p10_notional" in small.gate_failures
    assert "live_readiness_clear" in small.gate_failures
    assert readiness.profitability_label == "positive_watch"
    assert "live_readiness_clear" in readiness.gate_failures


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
    assert scorecard.markout_mean_bps_by_horizon == {"5m": 75.0, "30m": 0.0, "2h": 0.0, "24h": 0.0}
    assert scorecard.markout_observed_count_by_horizon == {"5m": 2, "30m": 0, "2h": 0, "24h": 0}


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
