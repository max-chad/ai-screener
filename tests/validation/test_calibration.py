from __future__ import annotations

import pytest

from src.agents.validation_agent import ValidationPolicy
from src.storage import DecisionJournalEntry
from src.validation.calibration import (
    CalibrationConfig,
    CalibrationReport,
    ForecastCalibrationObservation,
    build_forecast_calibration_report,
    calibrate_validation_policy,
    evaluate_calibration_stability,
    label_forecast_calibration_metrics,
)


def _journal(promotes: int, monitors: int, rejects: int) -> list[DecisionJournalEntry]:
    rows: list[DecisionJournalEntry] = []
    idx = 0
    for _ in range(promotes):
        idx += 1
        rows.append(
            DecisionJournalEntry(
                cycle_id=idx,
                hypothesis_id=f"h-p-{idx}",
                market_id="m1",
                decision="promote",
                decision_reason="ok",
                validation_score=0.9,
                adjusted_score=0.9,
                regime_state="ok",
                live_allowed=True,
            )
        )
    for _ in range(monitors):
        idx += 1
        rows.append(
            DecisionJournalEntry(
                cycle_id=idx,
                hypothesis_id=f"h-m-{idx}",
                market_id="m1",
                decision="monitor",
                decision_reason="ok",
                validation_score=0.7,
                adjusted_score=0.7,
                regime_state="monitor",
                live_allowed=False,
            )
        )
    for _ in range(rejects):
        idx += 1
        rows.append(
            DecisionJournalEntry(
                cycle_id=idx,
                hypothesis_id=f"h-r-{idx}",
                market_id="m1",
                decision="reject",
                decision_reason="ok",
                validation_score=0.3,
                adjusted_score=0.3,
                regime_state="ok",
                live_allowed=False,
            )
        )
    return rows


def test_calibration_tightens_promote_threshold_when_promotions_too_high() -> None:
    base = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)
    tuned, report = calibrate_validation_policy(
        entries=_journal(promotes=8, monitors=1, rejects=1),
        current_policy=base,
        config=CalibrationConfig(target_promote_rate=0.4, tolerance=0.1, threshold_step=0.05, min_samples=5),
    )

    assert tuned.promote_threshold > base.promote_threshold
    assert tuned.monitor_threshold <= tuned.promote_threshold
    assert report.action == "tighten"


def test_calibration_relaxes_promote_threshold_when_promotions_too_low() -> None:
    base = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)
    tuned, report = calibrate_validation_policy(
        entries=_journal(promotes=1, monitors=2, rejects=7),
        current_policy=base,
        config=CalibrationConfig(target_promote_rate=0.4, tolerance=0.1, threshold_step=0.05, min_samples=5),
    )

    assert tuned.promote_threshold < base.promote_threshold
    assert report.action == "relax"


def test_calibration_keeps_policy_when_sample_too_small() -> None:
    base = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)
    tuned, report = calibrate_validation_policy(
        entries=_journal(promotes=1, monitors=0, rejects=1),
        current_policy=base,
        config=CalibrationConfig(min_samples=10),
    )

    assert tuned == base
    assert report.action == "keep"
    assert report.sample_size == 2


def test_calibration_guardrail_prevents_flip_flop_oscillation() -> None:
    base = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)
    tuned, report = calibrate_validation_policy(
        entries=_journal(promotes=1, monitors=1, rejects=8),
        current_policy=base,
        config=CalibrationConfig(target_promote_rate=0.5, tolerance=0.05, threshold_step=0.05, min_samples=5, anti_oscillation_guard=True),
        previous_reports=[CalibrationReport(sample_size=20, promote_rate=0.8, target_rate=0.5, action="tighten", note="promote_rate_above_target", applied_step=0.05)],
    )

    assert tuned == base
    assert report.action == "keep"
    assert report.note == "anti_oscillation_guard"


def test_calibration_respects_max_step_budget() -> None:
    base = ValidationPolicy(promote_threshold=0.8, monitor_threshold=0.5)
    tuned, report = calibrate_validation_policy(
        entries=_journal(promotes=8, monitors=1, rejects=1),
        current_policy=base,
        config=CalibrationConfig(target_promote_rate=0.4, tolerance=0.05, threshold_step=0.20, max_step_budget=0.03, min_samples=5),
    )

    assert tuned.promote_threshold == pytest.approx(0.83)
    assert report.applied_step == pytest.approx(0.03)


def test_calibration_stability_flags_stuck_keep_alarm() -> None:
    stability = evaluate_calibration_stability(
        [
            CalibrationReport(20, 0.45, 0.4, "keep", "within_target_band", 0.0),
            CalibrationReport(20, 0.44, 0.4, "keep", "within_target_band", 0.0),
            CalibrationReport(20, 0.43, 0.4, "keep", "within_target_band", 0.0),
            CalibrationReport(20, 0.42, 0.4, "keep", "within_target_band", 0.0),
        ],
        stuck_keep_threshold=3,
    )

    assert stability.keep_streak == 4
    assert stability.stuck_keep_alarm is True


def test_forecast_calibration_report_computes_alpha_metrics_and_bucket_pnl_delta() -> None:
    report = build_forecast_calibration_report(
        [
            ForecastCalibrationObservation(
                family="alpha_family",
                horizon=1,
                timestamp=1,
                market_probability=0.60,
                hybrid_probability=0.80,
                realized_probability=1.0,
                forecast_accepted=True,
                net_pnl_bps=100.0,
            ),
            ForecastCalibrationObservation(
                family="alpha_family",
                horizon=1,
                timestamp=2,
                market_probability=0.40,
                hybrid_probability=0.20,
                realized_probability=0.0,
                forecast_accepted=True,
                net_pnl_bps=140.0,
            ),
            ForecastCalibrationObservation(
                family="alpha_family",
                horizon=1,
                timestamp=3,
                market_probability=0.55,
                hybrid_probability=0.70,
                realized_probability=1.0,
                forecast_accepted=False,
                net_pnl_bps=-20.0,
            ),
            ForecastCalibrationObservation(
                family="alpha_family",
                horizon=1,
                timestamp=4,
                market_probability=0.45,
                hybrid_probability=0.30,
                realized_probability=0.0,
                forecast_accepted=False,
                net_pnl_bps=-40.0,
            ),
        ],
        probability_bucket_count=4,
        min_rows=4,
        recent_window_rows=4,
        min_recent_rows=2,
    )

    assert report.family == "alpha_family"
    assert report.horizon == 1
    assert report.rows == 4
    assert report.recent_rows == 4
    assert report.sufficient_recent_rows is True

    assert report.market_baseline_brier == pytest.approx(0.18125)
    assert report.hybrid_model_brier == pytest.approx(0.065)
    assert report.brier_improvement == pytest.approx(0.11625)

    assert report.market_baseline_log_loss == pytest.approx(0.5543313122608056)
    assert report.hybrid_model_log_loss == pytest.approx(0.2899092476264711)
    assert report.log_loss_improvement == pytest.approx(0.2644220646343345)

    assert report.calibration_bucket_count == 4
    assert [(bucket.bucket_index, bucket.rows) for bucket in report.calibration_buckets] == [
        (0, 1),
        (1, 1),
        (2, 1),
        (3, 1),
    ]

    assert report.accepted_mean_net_pnl_bps == pytest.approx(120.0)
    assert report.rejected_mean_net_pnl_bps == pytest.approx(-30.0)
    assert report.accepted_vs_rejected_pnl_delta == pytest.approx(150.0)
    assert report.family_horizon_calibration_label == "alpha_positive"
    assert report.full_history_calibration_label == "alpha_positive"
    assert report.recent_history_calibration_label == "alpha_positive"


def test_forecast_calibration_report_fails_closed_on_thin_recent_window() -> None:
    report = build_forecast_calibration_report(
        [
            ForecastCalibrationObservation(
                family="thin_recent_family",
                horizon=2,
                timestamp=index,
                market_probability=0.55 if index % 2 else 0.45,
                hybrid_probability=0.75 if index % 2 else 0.25,
                realized_probability=1.0 if index % 2 else 0.0,
                forecast_accepted=True,
                net_pnl_bps=25.0,
            )
            for index in range(1, 5)
        ],
        probability_bucket_count=4,
        min_rows=4,
        recent_window_rows=4,
        min_recent_rows=5,
    )

    assert report.rows == 4
    assert report.recent_rows == 4
    assert report.sufficient_recent_rows is False
    assert report.full_history_calibration_label == "alpha_positive"
    assert report.recent_history_calibration_label == "insufficient_recent_window"
    assert report.family_horizon_calibration_label == "insufficient_recent_window"
    assert report.recent_brier_improvement is None
    assert report.recent_log_loss_improvement is None


def test_forecast_calibration_label_distinguishes_risk_reducing_only_from_alpha() -> None:
    label = label_forecast_calibration_metrics(
        rows=8,
        min_rows=4,
        brier_improvement=0.025,
        log_loss_improvement=0.041,
        accepted_vs_rejected_pnl_delta=-12.5,
    )

    assert label == "risk_reducing_only"
