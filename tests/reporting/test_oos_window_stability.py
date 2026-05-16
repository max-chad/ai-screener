from __future__ import annotations

from src.reporting.oos_window_stability import build_oos_window_stability_artifact
from src.validation.shadow_pnl import ShadowTradeObservation


def _obs(
    *,
    cycle_id: int,
    family: str = "alpha",
    markout_30m_bps: float | None = None,
    status: str = "available",
    net_resolution_pnl: float | None = None,
    resolution_status: str = "resolved",
) -> ShadowTradeObservation:
    return ShadowTradeObservation(
        cycle_id=cycle_id,
        candidate_key=f"{family}-{cycle_id}",
        market_id="m",
        token_id="t",
        family=family,
        trade_side="buy",
        observation_status="filled",
        entry_price=0.5,
        simulated_fill_price=0.5,
        requested_notional=10.0,
        executable_notional=10.0,
        fee_notional=0.01,
        spread_slippage_bps=1.0,
        executable_edge_bps=5.0,
        net_entry_edge_bps=4.0,
        blocked_reasons=(),
        markout_30m_bps=markout_30m_bps,
        markout_status_by_horizon={"30m": status},
        net_resolution_pnl=net_resolution_pnl,
        resolution_status=resolution_status,
    )


def test_oos_window_stability_requires_repeated_material_windows_and_does_not_zero_missing() -> None:
    artifact = build_oos_window_stability_artifact(
        [
            _obs(cycle_id=1, markout_30m_bps=12.0),
            _obs(cycle_id=2, markout_30m_bps=None, status="pending"),
        ],
        horizons=("30m",),
        min_material_windows=2,
    )

    row = artifact["rows"][0]
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert row["stability_label"] == "insufficient_window_evidence"
    assert row["material_window_count"] == 1
    assert row["pending_or_missing_window_count"] == 1
    assert row["window_mean_values"] == [12.0]
    assert row["blockers"] == ["insufficient_material_windows", "insufficient_repeated_windows"]


def test_oos_window_stability_labels_stable_positive_only_after_multiple_nondecaying_windows() -> None:
    artifact = build_oos_window_stability_artifact(
        [
            _obs(cycle_id=1, markout_30m_bps=5.0),
            _obs(cycle_id=2, markout_30m_bps=7.0),
            _obs(cycle_id=3, markout_30m_bps=8.0),
        ],
        horizons=("30m",),
        min_material_windows=3,
    )

    assert artifact["stable_positive_count"] == 1
    assert artifact["label_counts"] == {"stable_positive": 1}
    row = artifact["rows"][0]
    assert row["stability_label"] == "stable_positive"
    assert row["window_mean_values"] == [5.0, 7.0, 8.0]
    assert row["blockers"] == []
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False


def test_oos_window_stability_blocks_negative_or_decaying_sequence() -> None:
    artifact = build_oos_window_stability_artifact(
        [
            _obs(cycle_id=1, markout_30m_bps=5.0),
            _obs(cycle_id=2, markout_30m_bps=9.0),
            _obs(cycle_id=10, markout_30m_bps=8.0),
        ],
        horizons=("30m",),
        min_material_windows=3,
    )

    row = artifact["rows"][0]
    assert row["stability_label"] == "negative_or_decaying"
    assert row["window_mean_values"] == [5.0, 9.0, 8.0]
    assert row["blockers"] == ["decaying_window_sequence"]
    assert artifact["blocker_counts"] == {"decaying_window_sequence": 1}
