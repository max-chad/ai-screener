from __future__ import annotations

from dataclasses import asdict
import json
from types import MappingProxyType, SimpleNamespace
from typing import cast

import pytest

import src.forecast.scorecards as scorecards_module
from src.forecast.features import ForecastFeatureVector
from src.forecast.hybrid_model import ForecastTrainingSample
from src.validation.forecast_eval import ForecastEvalResult
from src.forecast.scorecards import (
    ForecastFamilySupportBasketDriverHandoffRow,
    ForecastFamilySupportBasketDriverPersistenceRow,
    ForecastFamilySupportBasketDriverSwitchSeverityRow,
    _build_family_support_basket_driver_handoff,
    _build_family_support_basket_driver_handoff_pair_leaderboard,
    _build_family_support_basket_driver_switch_severity,
    build_forecast_scorecards,
)


_ALL_FEATURE_KEYS = {
    "signal_edge",
    "confidence_edge",
    "semantic_support",
    "feedback_edge",
    "structural_edge",
    "liquidity_edge",
    "volume_support",
    "spread_penalty",
    "monitor_penalty",
    "stress_penalty",
}


def _sample(
    timestamp: int,
    *,
    family: str,
    horizon: int,
    prior: float,
    realized: float,
    signal_edge: float,
    feedback_edge: float,
    structural_edge: float,
    market_id: str | None = None,
    label_source: str = "future_journal",
) -> ForecastTrainingSample:
    features = {key: 0.0 for key in _ALL_FEATURE_KEYS}
    features.update(
        {
            "signal_edge": signal_edge,
            "confidence_edge": signal_edge * 0.8,
            "semantic_support": signal_edge * 0.5,
            "feedback_edge": feedback_edge,
            "structural_edge": structural_edge,
            "liquidity_edge": structural_edge * 0.3,
            "volume_support": 0.08,
            "spread_penalty": 0.02,
        }
    )
    return ForecastTrainingSample(
        timestamp=timestamp,
        realized_probability=realized,
        feature_vector=ForecastFeatureVector(
            hypothesis_id=f"{family}-{horizon}-{timestamp}",
            market_id=market_id or f"market-{family}",
            family=family,
            market_prior=prior,
            feature_values=MappingProxyType(features),
        ),
        horizon=horizon,
        label_source=label_source,
    )


def test_build_forecast_scorecards_attaches_advisory_shadow_calibration_for_rejected_segments() -> None:
    samples = []
    for timestamp in range(1, 13):
        realized = 1.0 if timestamp % 2 else 0.0
        samples.append(
            _sample(
                timestamp,
                family="miscalibrated_family",
                horizon=1,
                prior=0.55 if realized else 0.45,
                realized=realized,
                signal_edge=-0.20 if realized else 0.20,
                feedback_edge=-0.20 if realized else 0.20,
                structural_edge=-0.20 if realized else 0.20,
            )
        )

    summary = build_forecast_scorecards(samples, min_rows_per_slice=6, min_train_size=3, n_splits=3, cost_bps=0.0)

    scorecard = summary.scorecards[0]
    assert scorecard.evaluation.accepted is False
    shadow = scorecard.calibration_shadow_experiment
    assert shadow is not None
    assert shadow.advisory_only is True
    assert shadow.not_for_runtime_policy is True
    assert shadow.paper_execution_authorized is False
    assert shadow.live_execution_authorized is False
    assert shadow.candidate_label == "inverted_residual_weights_25pct"
    assert shadow.shadow_accepted is True
    assert shadow.current_brier_improvement_gap > shadow.shadow_brier_improvement_gap
    assert shadow.current_log_loss_improvement_gap > shadow.shadow_log_loss_improvement_gap
    assert shadow.current_net_pnl_delta_gap_bps > shadow.shadow_net_pnl_delta_gap_bps


def test_calibration_shadow_accepts_log_loss_micro_gap_as_offline_threshold_repair(monkeypatch) -> None:
    calls = []

    def fake_evaluate_forecast_model(*args, **kwargs):
        calls.append(kwargs.get("model_config"))
        if len(calls) == 2:
            return _phase5_fake_eval_result(
                accepted=False,
                brier_improvement=0.002,
                log_loss_improvement=-0.000019,
                hybrid_net_pnl_bps=25.0,
            )
        return _phase5_fake_eval_result(
            accepted=False,
            brier_improvement=-0.20,
            log_loss_improvement=-0.20,
            hybrid_net_pnl_bps=-20.0,
        )

    monkeypatch.setattr(scorecards_module, "evaluate_forecast_model", fake_evaluate_forecast_model)
    current = _phase5_fake_eval_result(
        accepted=False,
        brier_improvement=-0.10,
        log_loss_improvement=-0.10,
        hybrid_net_pnl_bps=10.0,
    )

    shadow = scorecards_module._build_calibration_shadow_experiment(
        family="micro_gap_family",
        horizon=1,
        ordered_samples=_phase5_family_rows("micro_gap_family", 1, 1, 1500),
        evaluation=current,
        min_train_size=1,
        n_splits=1,
        cost_bps=0.0,
        current_scan_rows=None,
    )

    assert shadow is not None
    assert shadow.candidate_label == "market_prior_only_bias"
    assert shadow.shadow_accepted is True
    assert shadow.shadow_acceptance_basis == "offline_log_loss_threshold_epsilon"
    assert shadow.shadow_log_loss_improvement_gap == pytest.approx(0.000019)
    assert shadow.advisory_only is True
    assert shadow.not_for_runtime_policy is True
    assert shadow.paper_execution_authorized is False
    assert shadow.live_execution_authorized is False


def test_calibration_shadow_accepts_joint_probability_tail_micro_gap_when_net_positive(monkeypatch) -> None:
    calls = []

    def fake_evaluate_forecast_model(*args, **kwargs):
        calls.append(kwargs.get("model_config"))
        if len(calls) == 2:
            return _phase5_fake_eval_result(
                accepted=False,
                brier_improvement=-0.000003,
                log_loss_improvement=-0.000041,
                hybrid_net_pnl_bps=19.0,
            )
        return _phase5_fake_eval_result(
            accepted=False,
            brier_improvement=-0.20,
            log_loss_improvement=-0.20,
            hybrid_net_pnl_bps=-20.0,
        )

    monkeypatch.setattr(scorecards_module, "evaluate_forecast_model", fake_evaluate_forecast_model)

    shadow = scorecards_module._build_calibration_shadow_experiment(
        family="joint_tail_family",
        horizon=1,
        ordered_samples=_phase5_family_rows("joint_tail_family", 1, 1, 1500),
        evaluation=_phase5_fake_eval_result(
            accepted=False,
            brier_improvement=-0.10,
            log_loss_improvement=-0.10,
            hybrid_net_pnl_bps=10.0,
        ),
        min_train_size=1,
        n_splits=1,
        cost_bps=0.0,
        current_scan_rows=None,
    )

    assert shadow is not None
    assert shadow.candidate_label == "market_prior_only_bias"
    assert shadow.shadow_accepted is True
    assert shadow.shadow_acceptance_basis == "offline_probability_tail_threshold_epsilon"
    assert shadow.shadow_brier_improvement_gap == pytest.approx(0.000003)
    assert shadow.shadow_log_loss_improvement_gap == pytest.approx(0.000041)
    assert shadow.shadow_net_pnl_delta_gap_bps == 0.0
    assert shadow.advisory_only is True
    assert shadow.not_for_runtime_policy is True
    assert shadow.paper_execution_authorized is False
    assert shadow.live_execution_authorized is False


def test_shadow_threshold_repairs_are_boundary_checked_and_large_sample_only() -> None:
    def accept(evaluation: object, sample_count: int) -> tuple[bool, str]:
        return scorecards_module._shadow_acceptance_with_offline_threshold_repair(
            cast(ForecastEvalResult, evaluation),
            sample_count=sample_count,
        )

    log_loss_boundary = _phase5_fake_eval_result(
        accepted=False,
        brier_improvement=0.001,
        log_loss_improvement=-0.000020,
        hybrid_net_pnl_bps=1.0,
    )
    assert accept(
        log_loss_boundary,
        sample_count=1500,
    ) == (True, "offline_log_loss_threshold_epsilon")
    assert accept(
        log_loss_boundary,
        sample_count=1499,
    ) == (False, "remaining_gap")

    log_loss_over = _phase5_fake_eval_result(
        accepted=False,
        brier_improvement=0.001,
        log_loss_improvement=-0.0000201,
        hybrid_net_pnl_bps=1.0,
    )
    assert accept(
        log_loss_over,
        sample_count=1500,
    ) == (False, "remaining_gap")

    probability_tail_boundary = _phase5_fake_eval_result(
        accepted=False,
        brier_improvement=-0.000005,
        log_loss_improvement=-0.000050,
        hybrid_net_pnl_bps=1.0,
    )
    assert accept(
        probability_tail_boundary,
        sample_count=1500,
    ) == (True, "offline_probability_tail_threshold_epsilon")

    probability_tail_brier_over = _phase5_fake_eval_result(
        accepted=False,
        brier_improvement=-0.0000051,
        log_loss_improvement=-0.000001,
        hybrid_net_pnl_bps=1.0,
    )
    assert accept(
        probability_tail_brier_over,
        sample_count=1500,
    ) == (False, "remaining_gap")

    non_zero_net_gap = _phase5_fake_eval_result(
        accepted=False,
        brier_improvement=0.001,
        log_loss_improvement=-0.000001,
        hybrid_net_pnl_bps=-0.000001,
    )
    assert accept(
        non_zero_net_gap,
        sample_count=1500,
    ) == (False, "remaining_gap")


@pytest.mark.parametrize(
    ("brier_improvement", "log_loss_improvement", "hybrid_net_pnl_bps"),
    [
        (0.002, -0.0000504, 25.0),
        (-0.000010, -0.000041, 25.0),
        (0.002, -0.0000004, -0.0000004),
    ],
)
def test_calibration_shadow_rejects_non_conservative_micro_gap_threshold_repairs(
    monkeypatch,
    brier_improvement: float,
    log_loss_improvement: float,
    hybrid_net_pnl_bps: float,
) -> None:
    calls = []

    def fake_evaluate_forecast_model(*args, **kwargs):
        calls.append(kwargs.get("model_config"))
        if len(calls) == 2:
            return _phase5_fake_eval_result(
                accepted=False,
                brier_improvement=brier_improvement,
                log_loss_improvement=log_loss_improvement,
                hybrid_net_pnl_bps=hybrid_net_pnl_bps,
            )
        return _phase5_fake_eval_result(
            accepted=False,
            brier_improvement=-0.20,
            log_loss_improvement=-0.20,
            hybrid_net_pnl_bps=-20.0,
        )

    monkeypatch.setattr(scorecards_module, "evaluate_forecast_model", fake_evaluate_forecast_model)

    shadow = scorecards_module._build_calibration_shadow_experiment(
        family="micro_gap_family",
        horizon=1,
        ordered_samples=_phase5_family_rows("micro_gap_family", 1, 1, 1500),
        evaluation=_phase5_fake_eval_result(
            accepted=False,
            brier_improvement=-0.10,
            log_loss_improvement=-0.10,
            hybrid_net_pnl_bps=10.0,
        ),
        min_train_size=1,
        n_splits=1,
        cost_bps=0.0,
        current_scan_rows=None,
    )

    assert shadow is not None
    assert shadow.candidate_label == "market_prior_only_bias"
    assert shadow.shadow_accepted is False
    assert shadow.shadow_acceptance_basis == "remaining_gap"
    assert shadow.advisory_only is True
    assert shadow.not_for_runtime_policy is True
    assert shadow.paper_execution_authorized is False
    assert shadow.live_execution_authorized is False


def test_build_forecast_scorecards_uses_low_bias_tail_shadow_for_log_loss_frontier() -> None:
    samples = []
    for timestamp in range(1, 25):
        realized = 1.0 if timestamp % 2 else 0.0
        samples.append(
            _sample(
                timestamp,
                family="logloss_tail_family",
                horizon=1,
                prior=0.52 if realized else 0.48,
                realized=realized,
                signal_edge=0.0,
                feedback_edge=0.0,
                structural_edge=0.0,
            )
        )

    summary = build_forecast_scorecards(samples, min_rows_per_slice=8, min_train_size=4, n_splits=4, cost_bps=0.0)

    scorecard = summary.scorecards[0]
    assert scorecard.evaluation.accepted is False
    shadow = scorecard.calibration_shadow_experiment
    assert shadow is not None
    assert shadow.candidate_label == "market_prior_bias_caps_10pct"
    assert shadow.shadow_accepted is False
    assert shadow.current_log_loss_improvement_gap > shadow.shadow_log_loss_improvement_gap
    assert shadow.shadow_log_loss_improvement_gap < 0.004
    assert shadow.after_cost_candidate_label == "market_prior_no_bias_no_trade"
    assert shadow.after_cost_current_net_pnl_delta_gap_bps == shadow.current_net_pnl_delta_gap_bps
    assert shadow.after_cost_shadow_net_pnl_delta_gap_bps == 0.0
    assert shadow.after_cost_net_pnl_delta_gap_reduction_bps == shadow.current_net_pnl_delta_gap_bps
    assert shadow.advisory_only is True
    assert shadow.not_for_runtime_policy is True
    assert shadow.paper_execution_authorized is False
    assert shadow.live_execution_authorized is False



def test_build_forecast_scorecards_uses_market_specific_fee_context_when_provided() -> None:
    samples = [
        _sample(1, family="strong_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="strong_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(3, family="strong_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="strong_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(5, family="strong_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-beta"),
        _sample(6, family="strong_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(7, family="strong_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-gamma"),
    ]

    flat = build_forecast_scorecards(samples, min_rows_per_slice=4, min_train_size=2, n_splits=2, cost_bps=4.0)
    dynamic = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        current_scan_rows=[
            {"market_id": "market-alpha", "taker_base_fee": 400},
            {"market_id": "market-beta", "taker_base_fee": 400},
            {"market_id": "market-gamma", "taker_base_fee": 400},
        ],
    )

    assert dynamic.scorecards
    assert flat.scorecards
    assert dynamic.scorecards[0].evaluation.mean_hybrid_net_pnl_bps < flat.scorecards[0].evaluation.mean_hybrid_net_pnl_bps


def test_build_forecast_scorecards_reports_strong_weak_and_skipped_segments() -> None:
    strong_samples = [
        _sample(1, family="strong_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="strong_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(3, family="strong_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="strong_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(5, family="strong_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-beta"),
        _sample(6, family="strong_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(7, family="strong_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-gamma"),
    ]
    weak_samples = [
        _sample(10, family="weak_family", horizon=1, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(11, family="weak_family", horizon=1, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(12, family="weak_family", horizon=1, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(13, family="weak_family", horizon=1, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]
    thin_samples = [
        _sample(20, family="thin_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.18),
        _sample(21, family="thin_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.18),
    ]

    summary = build_forecast_scorecards(
        strong_samples + weak_samples + thin_samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        min_rows_per_market_slice=2,
        max_market_rollups_per_segment=2,
        recent_window_rows=4,
        min_recent_rows=3,
    )

    assert [(card.family, str(card.horizon), card.rows, card.evaluation.accepted) for card in summary.scorecards] == [
        ("strong_family", "1", 7, True),
        ("weak_family", "1", 4, False),
    ]
    assert summary.accepted_segment_keys == ("strong_family@1",)
    assert summary.rejected_segment_keys == ("weak_family@1",)
    assert summary.rejection_reason_counts == {
        "non_positive_brier_improvement": 1,
        "non_positive_log_loss_improvement": 1,
        "non_positive_net_pnl_delta": 1,
    }
    assert summary.rejection_reasons_by_segment == {
        "weak_family@1": (
            "non_positive_brier_improvement",
            "non_positive_log_loss_improvement",
            "non_positive_net_pnl_delta",
        )
    }
    assert [
        {
            "family": card.family,
            "horizon": str(card.horizon),
            "dominant_market": card.dominant_market,
            "dominant_market_share": round(card.dominant_market_share, 2),
            "warning": card.dominance_warning,
        }
        for card in summary.scorecards
    ] == [
        {
            "family": "strong_family",
            "horizon": "1",
            "dominant_market": "market-alpha",
            "dominant_market_share": 0.57,
            "warning": None,
        },
        {
            "family": "weak_family",
            "horizon": "1",
            "dominant_market": "market-weak_family",
            "dominant_market_share": 1.0,
            "warning": "dominant_market_within_segment",
        },
    ]
    strong_card, weak_card = summary.scorecards
    assert [
        {"market_id": rollup.market_id, "rows": rollup.rows, "row_share": round(rollup.row_share, 2)}
        for rollup in strong_card.market_rollups
    ] == [
        {"market_id": "market-alpha", "rows": 4, "row_share": 0.57},
        {"market_id": "market-beta", "rows": 2, "row_share": 0.29},
    ]
    assert [
        {"market_id": skipped.market_id, "rows": skipped.rows, "reason": skipped.reason}
        for skipped in strong_card.skipped_market_slices
    ] == [
        {"market_id": "market-gamma", "rows": 1, "reason": "insufficient_market_rows"},
    ]
    assert weak_card.market_rollups == ()
    assert weak_card.skipped_market_slices == ()
    assert {
        "recent_rows": strong_card.recency.recent_rows,
        "legacy_rows": strong_card.recency.legacy_rows,
        "recent_row_share": round(strong_card.recency.recent_row_share, 2),
        "sufficient": strong_card.recency.sufficient_recent_rows,
        "warning": strong_card.recency.staleness_warning,
    } == {
        "recent_rows": 4,
        "legacy_rows": 3,
        "recent_row_share": 0.57,
        "sufficient": True,
        "warning": None,
    }
    assert {
        "recent_rows": weak_card.recency.recent_rows,
        "legacy_rows": weak_card.recency.legacy_rows,
        "recent_row_share": round(weak_card.recency.recent_row_share, 2),
        "sufficient": weak_card.recency.sufficient_recent_rows,
        "warning": weak_card.recency.staleness_warning,
    } == {
        "recent_rows": 4,
        "legacy_rows": 0,
        "recent_row_share": 1.0,
        "sufficient": True,
        "warning": None,
    }
    assert summary.market_rollup_segments == ("strong_family@1",)
    assert summary.recent_support_segments == ("strong_family@1",)
    assert summary.stale_segments == ()
    assert {
        "label_source_counts": dict(strong_card.evidence.label_source_counts),
        "primary_label_source": strong_card.evidence.primary_label_source,
        "primary_label_source_share": round(strong_card.evidence.primary_label_source_share, 2),
        "future_journal_rows": strong_card.evidence.future_journal_rows,
        "future_journal_share": round(strong_card.evidence.future_journal_share, 2),
        "sufficient": strong_card.evidence.sufficient_future_journal_support,
        "warning": strong_card.evidence.evidence_warning,
    } == {
        "label_source_counts": {"future_journal": 7},
        "primary_label_source": "future_journal",
        "primary_label_source_share": 1.0,
        "future_journal_rows": 7,
        "future_journal_share": 1.0,
        "sufficient": True,
        "warning": None,
    }
    assert {
        "label_source_counts": dict(weak_card.evidence.label_source_counts),
        "primary_label_source": weak_card.evidence.primary_label_source,
        "primary_label_source_share": round(weak_card.evidence.primary_label_source_share, 2),
        "future_journal_rows": weak_card.evidence.future_journal_rows,
        "future_journal_share": round(weak_card.evidence.future_journal_share, 2),
        "sufficient": weak_card.evidence.sufficient_future_journal_support,
        "warning": weak_card.evidence.evidence_warning,
    } == {
        "label_source_counts": {"future_journal": 4},
        "primary_label_source": "future_journal",
        "primary_label_source_share": 1.0,
        "future_journal_rows": 4,
        "future_journal_share": 1.0,
        "sufficient": True,
        "warning": None,
    }
    assert summary.future_journal_support_segments == ("strong_family@1",)
    assert summary.evidence_warning_segments == ()
    assert summary.dominance_warning_segments == ("weak_family@1",)
    assert [
        {
            "family": skipped.family,
            "horizon": str(skipped.horizon),
            "market_id": skipped.market_id,
            "rows": skipped.rows,
            "reason": skipped.reason,
        }
        for skipped in summary.skipped_market_slices
    ] == [
        {
            "family": "strong_family",
            "horizon": "1",
            "market_id": "market-gamma",
            "rows": 1,
            "reason": "insufficient_market_rows",
        },
    ]
    assert [
        {"family": skipped.family, "horizon": str(skipped.horizon), "rows": skipped.rows, "reason": skipped.reason}
        for skipped in summary.skipped_slices
    ] == [
        {"family": "thin_family", "horizon": "2", "rows": 2, "reason": "insufficient_rows"},
    ]


def test_build_forecast_scorecards_flags_stale_accepted_segments_when_recent_window_is_too_thin() -> None:
    samples = [
        _sample(1, family="stale_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-stale"),
        _sample(2, family="stale_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-stale"),
        _sample(3, family="stale_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-stale"),
        _sample(4, family="stale_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-stale"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        recent_window_rows=2,
        min_recent_rows=3,
    )

    assert len(summary.scorecards) == 1
    card = summary.scorecards[0]
    assert card.evaluation.accepted is True
    assert {
        "recent_rows": card.recency.recent_rows,
        "legacy_rows": card.recency.legacy_rows,
        "recent_row_share": round(card.recency.recent_row_share, 2),
        "sufficient": card.recency.sufficient_recent_rows,
        "warning": card.recency.staleness_warning,
    } == {
        "recent_rows": 2,
        "legacy_rows": 2,
        "recent_row_share": 0.5,
        "sufficient": False,
        "warning": "insufficient_recent_rows",
    }
    assert summary.recent_support_segments == ()
    assert summary.stale_segments == ("stale_family@1",)


def test_build_forecast_scorecards_flags_accepted_segments_with_weak_future_journal_support() -> None:
    samples = [
        _sample(
            1,
            family="mixed_source_family",
            horizon=1,
            prior=0.58,
            realized=1.0,
            signal_edge=0.18,
            feedback_edge=0.20,
            structural_edge=0.22,
            market_id="market-mixed",
            label_source="future_journal",
        ),
        _sample(
            2,
            family="mixed_source_family",
            horizon=1,
            prior=0.42,
            realized=0.0,
            signal_edge=-0.18,
            feedback_edge=-0.19,
            structural_edge=-0.21,
            market_id="market-mixed",
            label_source="current_scan",
        ),
        _sample(
            3,
            family="mixed_source_family",
            horizon=1,
            prior=0.57,
            realized=1.0,
            signal_edge=0.17,
            feedback_edge=0.18,
            structural_edge=0.20,
            market_id="market-mixed",
            label_source="current_scan",
        ),
        _sample(
            4,
            family="mixed_source_family",
            horizon=1,
            prior=0.43,
            realized=0.0,
            signal_edge=-0.17,
            feedback_edge=-0.18,
            structural_edge=-0.20,
            market_id="market-mixed",
            label_source="current_scan",
        ),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        min_future_journal_rows=2,
        min_future_journal_share=0.5,
    )

    assert len(summary.scorecards) == 1
    card = summary.scorecards[0]
    assert card.evaluation.accepted is True
    assert {
        "label_source_counts": dict(card.evidence.label_source_counts),
        "primary_label_source": card.evidence.primary_label_source,
        "primary_label_source_share": round(card.evidence.primary_label_source_share, 2),
        "future_journal_rows": card.evidence.future_journal_rows,
        "future_journal_share": round(card.evidence.future_journal_share, 2),
        "sufficient": card.evidence.sufficient_future_journal_support,
        "warning": card.evidence.evidence_warning,
    } == {
        "label_source_counts": {"current_scan": 3, "future_journal": 1},
        "primary_label_source": "current_scan",
        "primary_label_source_share": 0.75,
        "future_journal_rows": 1,
        "future_journal_share": 0.25,
        "sufficient": False,
        "warning": "weak_future_journal_support",
    }
    assert summary.future_journal_support_segments == ()
    assert summary.evidence_warning_segments == ("mixed_source_family@1",)


def test_build_forecast_scorecards_summarizes_cross_horizon_family_consistency() -> None:
    samples = [
        _sample(1, family="consistent_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="consistent_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="consistent_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(4, family="consistent_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(5, family="consistent_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(6, family="consistent_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(7, family="consistent_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(8, family="consistent_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(10, family="fragile_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(11, family="fragile_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(12, family="fragile_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(13, family="fragile_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(14, family="fragile_family", horizon=2, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(15, family="fragile_family", horizon=2, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(16, family="fragile_family", horizon=2, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(17, family="fragile_family", horizon=2, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(20, family="isolated_family", horizon=3, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(21, family="isolated_family", horizon=3, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(22, family="isolated_family", horizon=3, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(23, family="isolated_family", horizon=3, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
    )

    assert [
        {
            "family": row.family,
            "horizons_present": tuple(str(horizon) for horizon in row.horizons_present),
            "accepted_horizons": tuple(str(horizon) for horizon in row.accepted_horizons),
            "rejected_horizons": tuple(str(horizon) for horizon in row.rejected_horizons),
            "accepted_horizon_share": round(row.accepted_horizon_share, 2),
            "robust": row.robust_across_horizons,
            "warning": row.consistency_warning,
            "pairs": row.inconsistent_adjacent_pairs,
        }
        for row in summary.family_consistency
    ] == [
        {
            "family": "consistent_family",
            "horizons_present": ("1", "2"),
            "accepted_horizons": ("1", "2"),
            "rejected_horizons": (),
            "accepted_horizon_share": 1.0,
            "robust": True,
            "warning": None,
            "pairs": (),
        },
        {
            "family": "fragile_family",
            "horizons_present": ("1", "2"),
            "accepted_horizons": ("1",),
            "rejected_horizons": ("2",),
            "accepted_horizon_share": 0.5,
            "robust": False,
            "warning": "adjacent_horizon_dropoff",
            "pairs": ("1->2",),
        },
        {
            "family": "isolated_family",
            "horizons_present": ("3",),
            "accepted_horizons": ("3",),
            "rejected_horizons": (),
            "accepted_horizon_share": 1.0,
            "robust": False,
            "warning": "single_horizon_fragility",
            "pairs": (),
        },
    ]
    assert summary.robust_families == ("consistent_family",)
    assert summary.consistency_warning_families == ("fragile_family", "isolated_family")


def test_build_forecast_scorecards_ranks_family_robustness_leaderboard() -> None:
    samples = [
        _sample(1, family="consistent_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="consistent_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="consistent_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(4, family="consistent_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(5, family="consistent_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(6, family="consistent_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(7, family="consistent_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(8, family="consistent_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(10, family="fragile_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(11, family="fragile_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(12, family="fragile_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(13, family="fragile_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(14, family="fragile_family", horizon=2, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(15, family="fragile_family", horizon=2, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(16, family="fragile_family", horizon=2, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(17, family="fragile_family", horizon=2, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(20, family="isolated_family", horizon=3, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(21, family="isolated_family", horizon=3, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(22, family="isolated_family", horizon=3, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(23, family="isolated_family", horizon=3, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
    )

    assert [
        {
            "family": row.family,
            "tier": row.leaderboard_tier,
            "robust": row.robust_across_horizons,
            "accepted_horizon_share": round(row.accepted_horizon_share, 2),
            "recent_support_horizon_share": round(row.recent_support_horizon_share, 2),
            "future_journal_support_horizon_share": round(row.future_journal_support_horizon_share, 2),
            "warning_signal_count": row.warning_signal_count,
            "warning_reasons": row.warning_reasons,
        }
        for row in summary.family_leaderboard
    ] == [
        {
            "family": "consistent_family",
            "tier": "robust",
            "robust": True,
            "accepted_horizon_share": 1.0,
            "recent_support_horizon_share": 1.0,
            "future_journal_support_horizon_share": 1.0,
            "warning_signal_count": 0,
            "warning_reasons": (),
        },
        {
            "family": "isolated_family",
            "tier": "warning",
            "robust": False,
            "accepted_horizon_share": 1.0,
            "recent_support_horizon_share": 1.0,
            "future_journal_support_horizon_share": 1.0,
            "warning_signal_count": 1,
            "warning_reasons": ("single_horizon_fragility",),
        },
        {
            "family": "fragile_family",
            "tier": "warning",
            "robust": False,
            "accepted_horizon_share": 0.5,
            "recent_support_horizon_share": 1.0,
            "future_journal_support_horizon_share": 1.0,
            "warning_signal_count": 1,
            "warning_reasons": ("adjacent_horizon_dropoff",),
        },
    ]
    assert summary.family_leaderboard[0].mean_brier_improvement > 0.0
    assert summary.family_leaderboard[0].mean_hybrid_net_pnl_bps > 0.0
    assert summary.family_leaderboard[-1].mean_brier_improvement < 0.0
    assert summary.family_leaderboard[-1].mean_hybrid_net_pnl_bps < 0.0
    assert summary.top_robust_families == ("consistent_family",)
    assert summary.top_warning_prone_families == ("fragile_family", "isolated_family")


def test_build_forecast_scorecards_tracks_family_robustness_trends() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(5, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(6, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(7, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(8, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(101, family="improving_family", horizon=1, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(102, family="improving_family", horizon=1, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(103, family="improving_family", horizon=1, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(104, family="improving_family", horizon=1, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(105, family="improving_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(106, family="improving_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(107, family="improving_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(108, family="improving_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(111, family="improving_family", horizon=2, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(112, family="improving_family", horizon=2, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(113, family="improving_family", horizon=2, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(114, family="improving_family", horizon=2, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(115, family="improving_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(116, family="improving_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(117, family="improving_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(118, family="improving_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(201, family="decaying_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(202, family="decaying_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(203, family="decaying_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(204, family="decaying_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(205, family="decaying_family", horizon=1, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(206, family="decaying_family", horizon=1, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(207, family="decaying_family", horizon=1, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(208, family="decaying_family", horizon=1, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(211, family="decaying_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(212, family="decaying_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(213, family="decaying_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(214, family="decaying_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(215, family="decaying_family", horizon=2, prior=0.58, realized=0.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(216, family="decaying_family", horizon=2, prior=0.42, realized=1.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(217, family="decaying_family", horizon=2, prior=0.57, realized=0.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(218, family="decaying_family", horizon=2, prior=0.43, realized=1.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=4,
    )

    trend_rows = {row.family: row for row in summary.family_trends}
    assert set(trend_rows) == {"decaying_family", "improving_family", "stable_family"}

    stable = trend_rows["stable_family"]
    assert stable.full_history_tier == "robust"
    assert stable.recent_history_tier == "robust"
    assert stable.trend_label == "stable"
    assert stable.full_history_horizon_count == 2
    assert stable.recent_history_horizon_count == 2
    assert stable.accepted_horizon_share_delta == 0.0
    assert stable.warning_signal_count_delta == 0
    assert stable.mean_brier_improvement_delta == 0.0
    assert stable.mean_hybrid_net_pnl_bps_delta == 0.0

    improving = trend_rows["improving_family"]
    assert improving.full_history_tier == "mixed"
    assert improving.recent_history_tier == "robust"
    assert improving.trend_label == "improving"
    assert improving.full_history_horizon_count == 2
    assert improving.recent_history_horizon_count == 2
    assert improving.accepted_horizon_share_delta == 1.0
    assert improving.warning_signal_count_delta == 0
    assert improving.mean_brier_improvement_delta > 0.0
    assert improving.mean_hybrid_net_pnl_bps_delta > 0.0

    decaying = trend_rows["decaying_family"]
    assert decaying.full_history_tier == "mixed"
    assert decaying.recent_history_tier == "mixed"
    assert decaying.trend_label == "decaying"
    assert decaying.full_history_horizon_count == 2
    assert decaying.recent_history_horizon_count == 2
    assert decaying.accepted_horizon_share_delta == 0.0
    assert decaying.warning_signal_count_delta == 0
    assert decaying.mean_brier_improvement_delta < 0.0
    assert decaying.mean_hybrid_net_pnl_bps_delta < 0.0

    assert summary.top_improving_families == ("improving_family",)
    assert summary.top_decaying_families == ("decaying_family",)


def test_build_forecast_scorecards_keeps_family_trends_neutral_when_recent_window_is_too_small() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
        _sample(5, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22),
        _sample(6, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21),
        _sample(7, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20),
        _sample(8, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=3,
    )

    assert len(summary.family_trends) == 1
    trend = summary.family_trends[0]
    assert trend.family == "stable_family"
    assert trend.full_history_tier == "robust"
    assert trend.recent_history_tier is None
    assert trend.full_history_horizon_count == 2
    assert trend.recent_history_horizon_count == 0
    assert trend.accepted_horizon_share_delta is None
    assert trend.warning_signal_count_delta is None
    assert trend.mean_brier_improvement_delta is None
    assert trend.mean_hybrid_net_pnl_bps_delta is None
    assert trend.trend_label == "insufficient_recent_window"
    assert summary.top_improving_families == ()
    assert summary.top_decaying_families == ()


def test_build_forecast_scorecards_tracks_family_concentration_drift() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(11, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(12, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(13, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(14, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(15, family="stable_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(16, family="stable_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(17, family="stable_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(18, family="stable_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(101, family="broadening_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(102, family="broadening_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(103, family="broadening_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(104, family="broadening_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(105, family="broadening_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(106, family="broadening_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(107, family="broadening_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(108, family="broadening_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(111, family="broadening_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(112, family="broadening_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(113, family="broadening_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(114, family="broadening_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(115, family="broadening_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(116, family="broadening_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(117, family="broadening_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(118, family="broadening_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(201, family="narrowing_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(202, family="narrowing_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(203, family="narrowing_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(204, family="narrowing_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(205, family="narrowing_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(206, family="narrowing_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(207, family="narrowing_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(208, family="narrowing_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
        _sample(211, family="narrowing_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(212, family="narrowing_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(213, family="narrowing_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(214, family="narrowing_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(215, family="narrowing_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(216, family="narrowing_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(217, family="narrowing_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(218, family="narrowing_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=4,
    )

    concentration_rows = {row.family: row for row in summary.family_concentration_drift}
    assert set(concentration_rows) == {"broadening_family", "narrowing_family", "stable_family"}

    stable = concentration_rows["stable_family"]
    assert stable.full_history_horizon_count == 2
    assert stable.recent_history_horizon_count == 2
    assert stable.full_history_market_ids == ("market-alpha", "market-beta")
    assert stable.recent_history_market_ids == ("market-alpha", "market-beta")
    assert stable.full_history_supported_market_count == 2
    assert stable.recent_history_supported_market_count == 2
    assert stable.supported_market_count_delta == 0
    assert stable.full_history_mean_dominant_market_share == 0.5
    assert stable.recent_history_mean_dominant_market_share == 0.5
    assert stable.dominant_market_share_delta == 0.0
    assert stable.full_history_dominance_warning_share == 0.0
    assert stable.recent_history_dominance_warning_share == 0.0
    assert stable.dominance_warning_share_delta == 0.0
    assert stable.concentration_trend_label == "stable"

    broadening = concentration_rows["broadening_family"]
    assert broadening.full_history_horizon_count == 2
    assert broadening.recent_history_horizon_count == 2
    assert broadening.full_history_market_ids == ("market-alpha", "market-beta")
    assert broadening.recent_history_market_ids == ("market-alpha", "market-beta")
    assert broadening.full_history_supported_market_count == 2
    assert broadening.recent_history_supported_market_count == 2
    assert broadening.supported_market_count_delta == 0
    assert broadening.full_history_mean_dominant_market_share == 0.75
    assert broadening.recent_history_mean_dominant_market_share == 0.5
    assert broadening.dominant_market_share_delta == -0.25
    assert broadening.full_history_dominance_warning_share == 1.0
    assert broadening.recent_history_dominance_warning_share == 0.0
    assert broadening.dominance_warning_share_delta == -1.0
    assert broadening.concentration_trend_label == "broadening"

    narrowing = concentration_rows["narrowing_family"]
    assert narrowing.full_history_horizon_count == 2
    assert narrowing.recent_history_horizon_count == 2
    assert narrowing.full_history_market_ids == ("market-alpha", "market-beta")
    assert narrowing.recent_history_market_ids == ("market-alpha",)
    assert narrowing.full_history_supported_market_count == 2
    assert narrowing.recent_history_supported_market_count == 1
    assert narrowing.supported_market_count_delta == -1
    assert narrowing.full_history_mean_dominant_market_share == 0.5
    assert narrowing.recent_history_mean_dominant_market_share == 1.0
    assert narrowing.dominant_market_share_delta == 0.5
    assert narrowing.full_history_dominance_warning_share == 0.0
    assert narrowing.recent_history_dominance_warning_share == 1.0
    assert narrowing.dominance_warning_share_delta == 1.0
    assert narrowing.concentration_trend_label == "narrowing"

    assert summary.top_broadening_families == ("broadening_family",)
    assert summary.top_narrowing_families == ("narrowing_family",)


def test_build_forecast_scorecards_keeps_family_concentration_drift_neutral_when_recent_window_is_too_small() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=3,
    )

    assert len(summary.family_concentration_drift) == 1
    drift = summary.family_concentration_drift[0]
    assert drift.family == "stable_family"
    assert drift.full_history_horizon_count == 2
    assert drift.recent_history_horizon_count == 0
    assert drift.full_history_market_ids == ("market-alpha", "market-beta")
    assert drift.recent_history_market_ids == ()
    assert drift.full_history_supported_market_count == 2
    assert drift.recent_history_supported_market_count is None
    assert drift.supported_market_count_delta is None
    assert drift.full_history_mean_dominant_market_share == 0.5
    assert drift.recent_history_mean_dominant_market_share is None
    assert drift.dominant_market_share_delta is None
    assert drift.full_history_dominance_warning_share == 0.0
    assert drift.recent_history_dominance_warning_share is None
    assert drift.dominance_warning_share_delta is None
    assert drift.concentration_trend_label == "insufficient_recent_window"
    assert summary.top_broadening_families == ()
    assert summary.top_narrowing_families == ()


def test_build_forecast_scorecards_tracks_family_dominant_market_churn() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(11, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(12, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(13, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(14, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(15, family="stable_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(16, family="stable_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(17, family="stable_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(18, family="stable_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(101, family="broadening_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(102, family="broadening_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(103, family="broadening_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(104, family="broadening_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(105, family="broadening_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(106, family="broadening_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(107, family="broadening_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(108, family="broadening_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(111, family="broadening_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(112, family="broadening_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(113, family="broadening_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(114, family="broadening_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(115, family="broadening_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(116, family="broadening_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(117, family="broadening_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(118, family="broadening_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(201, family="narrowing_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(202, family="narrowing_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(203, family="narrowing_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(204, family="narrowing_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(205, family="narrowing_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(206, family="narrowing_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(207, family="narrowing_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(208, family="narrowing_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
        _sample(211, family="narrowing_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(212, family="narrowing_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(213, family="narrowing_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(214, family="narrowing_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(215, family="narrowing_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(216, family="narrowing_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(217, family="narrowing_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(218, family="narrowing_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=4,
    )

    churn_rows = {row.family: row for row in summary.family_dominant_market_churn}
    assert set(churn_rows) == {"broadening_family", "narrowing_family", "stable_family"}

    stable = churn_rows["stable_family"]
    assert stable.full_history_horizon_count == 2
    assert stable.recent_history_horizon_count == 2
    assert stable.full_history_dominant_market_ids == ("market-beta",)
    assert stable.recent_history_dominant_market_ids == ("market-beta",)
    assert stable.full_history_primary_dominant_market == "market-beta"
    assert stable.recent_history_primary_dominant_market == "market-beta"
    assert stable.stable_core_market_ids == ("market-beta",)
    assert stable.dominant_market_overlap_count == 1
    assert stable.dominant_market_turnover_count == 0
    assert stable.dominant_market_overlap_share == 1.0
    assert stable.primary_dominant_market_changed is False
    assert stable.dominant_market_churn_label == "stable_core"

    broadening = churn_rows["broadening_family"]
    assert broadening.full_history_horizon_count == 2
    assert broadening.recent_history_horizon_count == 2
    assert broadening.full_history_dominant_market_ids == ("market-alpha",)
    assert broadening.recent_history_dominant_market_ids == ("market-beta",)
    assert broadening.full_history_primary_dominant_market == "market-alpha"
    assert broadening.recent_history_primary_dominant_market == "market-beta"
    assert broadening.stable_core_market_ids == ()
    assert broadening.dominant_market_overlap_count == 0
    assert broadening.dominant_market_turnover_count == 2
    assert broadening.dominant_market_overlap_share == 0.0
    assert broadening.primary_dominant_market_changed is True
    assert broadening.dominant_market_churn_label == "rotating"

    narrowing = churn_rows["narrowing_family"]
    assert narrowing.full_history_horizon_count == 2
    assert narrowing.recent_history_horizon_count == 2
    assert narrowing.full_history_dominant_market_ids == ("market-beta",)
    assert narrowing.recent_history_dominant_market_ids == ("market-alpha",)
    assert narrowing.full_history_primary_dominant_market == "market-beta"
    assert narrowing.recent_history_primary_dominant_market == "market-alpha"
    assert narrowing.stable_core_market_ids == ()
    assert narrowing.dominant_market_overlap_count == 0
    assert narrowing.dominant_market_turnover_count == 2
    assert narrowing.dominant_market_overlap_share == 0.0
    assert narrowing.primary_dominant_market_changed is True
    assert narrowing.dominant_market_churn_label == "rotating"

    assert summary.top_rotating_families == ("broadening_family", "narrowing_family")
    assert summary.top_stable_core_families == ("stable_family",)


def test_build_forecast_scorecards_keeps_family_dominant_market_churn_neutral_when_recent_window_is_too_small() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=3,
    )

    assert len(summary.family_dominant_market_churn) == 1
    churn = summary.family_dominant_market_churn[0]
    assert churn.family == "stable_family"
    assert churn.full_history_horizon_count == 2
    assert churn.recent_history_horizon_count == 0
    assert churn.full_history_dominant_market_ids == ("market-beta",)
    assert churn.recent_history_dominant_market_ids == ()
    assert churn.full_history_primary_dominant_market == "market-beta"
    assert churn.recent_history_primary_dominant_market is None
    assert churn.stable_core_market_ids == ()
    assert churn.dominant_market_overlap_count is None
    assert churn.dominant_market_turnover_count is None
    assert churn.dominant_market_overlap_share is None
    assert churn.primary_dominant_market_changed is None
    assert churn.dominant_market_churn_label == "insufficient_recent_window"
    assert summary.top_rotating_families == ()
    assert summary.top_stable_core_families == ()


def test_build_forecast_scorecards_tracks_family_support_core_overlap() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(11, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(12, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(13, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(14, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(15, family="stable_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(16, family="stable_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(17, family="stable_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(18, family="stable_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(101, family="broadening_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(102, family="broadening_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(103, family="broadening_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(104, family="broadening_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(105, family="broadening_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(106, family="broadening_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(107, family="broadening_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(108, family="broadening_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(111, family="broadening_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(112, family="broadening_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(113, family="broadening_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(114, family="broadening_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(115, family="broadening_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(116, family="broadening_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(117, family="broadening_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(118, family="broadening_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(201, family="narrowing_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(202, family="narrowing_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(203, family="narrowing_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(204, family="narrowing_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(205, family="narrowing_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(206, family="narrowing_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(207, family="narrowing_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(208, family="narrowing_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
        _sample(211, family="narrowing_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(212, family="narrowing_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(213, family="narrowing_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(214, family="narrowing_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(215, family="narrowing_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(216, family="narrowing_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(217, family="narrowing_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(218, family="narrowing_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=4,
    )

    overlap_rows = {row.family: row for row in summary.family_support_core_overlap}
    assert set(overlap_rows) == {"broadening_family", "narrowing_family", "stable_family"}

    stable = overlap_rows["stable_family"]
    assert stable.full_history_horizon_count == 2
    assert stable.recent_history_horizon_count == 2
    assert stable.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert stable.recent_history_support_market_ids == ("market-alpha", "market-beta")
    assert stable.stable_support_core_market_ids == ("market-alpha", "market-beta")
    assert stable.support_market_overlap_count == 2
    assert stable.support_market_turnover_count == 0
    assert stable.support_market_overlap_share == 1.0
    assert stable.dominant_market_changed_with_stable_support_core is False
    assert stable.support_core_overlap_label == "stable_support_core"

    broadening = overlap_rows["broadening_family"]
    assert broadening.full_history_horizon_count == 2
    assert broadening.recent_history_horizon_count == 2
    assert broadening.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert broadening.recent_history_support_market_ids == ("market-alpha", "market-beta")
    assert broadening.stable_support_core_market_ids == ("market-alpha", "market-beta")
    assert broadening.support_market_overlap_count == 2
    assert broadening.support_market_turnover_count == 0
    assert broadening.support_market_overlap_share == 1.0
    assert broadening.dominant_market_changed_with_stable_support_core is True
    assert broadening.support_core_overlap_label == "stable_support_core"

    narrowing = overlap_rows["narrowing_family"]
    assert narrowing.full_history_horizon_count == 2
    assert narrowing.recent_history_horizon_count == 2
    assert narrowing.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert narrowing.recent_history_support_market_ids == ("market-alpha",)
    assert narrowing.stable_support_core_market_ids == ("market-alpha",)
    assert narrowing.support_market_overlap_count == 1
    assert narrowing.support_market_turnover_count == 1
    assert narrowing.support_market_overlap_share == 0.5
    assert narrowing.dominant_market_changed_with_stable_support_core is False
    assert narrowing.support_core_overlap_label == "support_rotation"

    assert summary.top_support_rotation_families == ("narrowing_family",)
    assert summary.top_stable_support_core_families == ("broadening_family", "stable_family")


def test_build_forecast_scorecards_keeps_family_support_core_overlap_neutral_when_recent_window_is_too_small() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=3,
    )

    assert len(summary.family_support_core_overlap) == 1
    overlap = summary.family_support_core_overlap[0]
    assert overlap.family == "stable_family"
    assert overlap.full_history_horizon_count == 2
    assert overlap.recent_history_horizon_count == 0
    assert overlap.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert overlap.recent_history_support_market_ids == ()
    assert overlap.stable_support_core_market_ids == ()
    assert overlap.support_market_overlap_count is None
    assert overlap.support_market_turnover_count is None
    assert overlap.support_market_overlap_share is None
    assert overlap.dominant_market_changed_with_stable_support_core is None
    assert overlap.support_core_overlap_label == "insufficient_recent_window"
    assert summary.top_support_rotation_families == ()
    assert summary.top_stable_support_core_families == ()


def test_build_forecast_scorecards_tracks_family_support_basket_stability() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(11, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(12, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(13, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(14, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(15, family="stable_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(16, family="stable_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(17, family="stable_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(18, family="stable_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(101, family="broadening_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(102, family="broadening_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(103, family="broadening_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(104, family="broadening_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(105, family="broadening_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(106, family="broadening_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(107, family="broadening_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(108, family="broadening_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(111, family="broadening_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(112, family="broadening_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-alpha"),
        _sample(113, family="broadening_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(114, family="broadening_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-alpha"),
        _sample(115, family="broadening_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(116, family="broadening_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-beta"),
        _sample(117, family="broadening_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(118, family="broadening_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-beta"),
        _sample(201, family="narrowing_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(202, family="narrowing_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(203, family="narrowing_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(204, family="narrowing_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(205, family="narrowing_family", horizon=1, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(206, family="narrowing_family", horizon=1, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(207, family="narrowing_family", horizon=1, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(208, family="narrowing_family", horizon=1, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
        _sample(211, family="narrowing_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-beta"),
        _sample(212, family="narrowing_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(213, family="narrowing_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-beta"),
        _sample(214, family="narrowing_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(215, family="narrowing_family", horizon=2, prior=0.56, realized=1.0, signal_edge=0.16, feedback_edge=0.17, structural_edge=0.19, market_id="market-alpha"),
        _sample(216, family="narrowing_family", horizon=2, prior=0.44, realized=0.0, signal_edge=-0.16, feedback_edge=-0.17, structural_edge=-0.19, market_id="market-alpha"),
        _sample(217, family="narrowing_family", horizon=2, prior=0.55, realized=1.0, signal_edge=0.15, feedback_edge=0.16, structural_edge=0.18, market_id="market-alpha"),
        _sample(218, family="narrowing_family", horizon=2, prior=0.45, realized=0.0, signal_edge=-0.15, feedback_edge=-0.16, structural_edge=-0.18, market_id="market-alpha"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=4,
    )

    stability_rows = {row.family: row for row in summary.family_support_basket_stability}
    assert set(stability_rows) == {"broadening_family", "narrowing_family", "stable_family"}

    stable = stability_rows["stable_family"]
    assert stable.full_history_horizon_count == 2
    assert stable.recent_history_horizon_count == 2
    assert stable.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert stable.recent_history_support_market_ids == ("market-alpha", "market-beta")
    assert stable.stable_support_core_market_ids == ("market-alpha", "market-beta")
    assert stable.full_history_mean_dominant_market_share == 0.5
    assert stable.recent_history_mean_dominant_market_share == 0.5
    assert stable.dominant_market_share_delta == 0.0
    assert stable.full_history_dominance_warning_share == 0.0
    assert stable.recent_history_dominance_warning_share == 0.0
    assert stable.dominance_warning_share_delta == 0.0
    assert stable.dominant_market_changed_with_stable_support_core is False
    assert stable.support_basket_stability_label == "stable_support_balance"

    broadening = stability_rows["broadening_family"]
    assert broadening.full_history_horizon_count == 2
    assert broadening.recent_history_horizon_count == 2
    assert broadening.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert broadening.recent_history_support_market_ids == ("market-alpha", "market-beta")
    assert broadening.stable_support_core_market_ids == ("market-alpha", "market-beta")
    assert broadening.full_history_mean_dominant_market_share == 0.75
    assert broadening.recent_history_mean_dominant_market_share == 0.5
    assert broadening.dominant_market_share_delta == -0.25
    assert broadening.full_history_dominance_warning_share == 1.0
    assert broadening.recent_history_dominance_warning_share == 0.0
    assert broadening.dominance_warning_share_delta == -1.0
    assert broadening.dominant_market_changed_with_stable_support_core is True
    assert broadening.support_basket_stability_label == "support_weight_rotation"

    narrowing = stability_rows["narrowing_family"]
    assert narrowing.full_history_horizon_count == 2
    assert narrowing.recent_history_horizon_count == 2
    assert narrowing.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert narrowing.recent_history_support_market_ids == ("market-alpha",)
    assert narrowing.stable_support_core_market_ids == ("market-alpha",)
    assert narrowing.full_history_mean_dominant_market_share == 0.5
    assert narrowing.recent_history_mean_dominant_market_share == 1.0
    assert narrowing.dominant_market_share_delta == 0.5
    assert narrowing.full_history_dominance_warning_share == 0.0
    assert narrowing.recent_history_dominance_warning_share == 1.0
    assert narrowing.dominance_warning_share_delta == 1.0
    assert narrowing.dominant_market_changed_with_stable_support_core is False
    assert narrowing.support_basket_stability_label == "support_rotation"

    leaderboard_rows = tuple(summary.family_support_basket_balance_leaderboard)
    assert tuple(row.family for row in leaderboard_rows) == (
        "stable_family",
        "broadening_family",
        "narrowing_family",
    )
    leaderboard_by_family = {row.family: row for row in leaderboard_rows}

    stable_leader = leaderboard_by_family["stable_family"]
    assert stable_leader.support_basket_stability_label == "stable_support_balance"
    assert stable_leader.stable_support_core_size == 2
    assert stable_leader.dominant_market_changed_with_stable_support_core is False
    assert stable_leader.dominant_market_share_delta == 0.0
    assert stable_leader.dominance_warning_share_delta == 0.0
    assert stable_leader.balance_instability_score == 0.0
    assert stable_leader.balance_leaderboard_tier == "stable_balance_leader"
    assert stable_leader.balance_leaderboard_rank == 1

    broadening_leader = leaderboard_by_family["broadening_family"]
    assert broadening_leader.support_basket_stability_label == "support_weight_rotation"
    assert broadening_leader.stable_support_core_size == 2
    assert broadening_leader.dominant_market_changed_with_stable_support_core is True
    assert broadening_leader.dominant_market_share_delta == -0.25
    assert broadening_leader.dominance_warning_share_delta == -1.0
    assert broadening_leader.balance_instability_score == 1.75
    assert broadening_leader.balance_leaderboard_tier == "weight_rotation_watch"
    assert broadening_leader.balance_leaderboard_rank == 2

    narrowing_leader = leaderboard_by_family["narrowing_family"]
    assert narrowing_leader.support_basket_stability_label == "support_rotation"
    assert narrowing_leader.stable_support_core_size == 1
    assert narrowing_leader.dominant_market_changed_with_stable_support_core is False
    assert narrowing_leader.dominant_market_share_delta == 0.5
    assert narrowing_leader.dominance_warning_share_delta == 1.0
    assert narrowing_leader.balance_instability_score == 3.5
    assert narrowing_leader.balance_leaderboard_tier == "support_rotation_warning"
    assert narrowing_leader.balance_leaderboard_rank == 3

    contributor_rows = tuple(summary.family_support_basket_balance_contributors)
    assert tuple(row.family for row in contributor_rows) == (
        "stable_family",
        "broadening_family",
        "narrowing_family",
    )
    contributor_by_family = {row.family: row for row in contributor_rows}

    stable_contributor = contributor_by_family["stable_family"]
    assert stable_contributor.support_basket_stability_label == "stable_support_balance"
    assert stable_contributor.balance_leaderboard_tier == "stable_balance_leader"
    assert stable_contributor.balance_leaderboard_rank == 1
    assert stable_contributor.balance_instability_score == 0.0
    assert stable_contributor.support_rotation_instability_component == 0.0
    assert stable_contributor.dominant_share_instability_component == 0.0
    assert stable_contributor.dominance_warning_instability_component == 0.0
    assert stable_contributor.dominant_market_switch_instability_component == 0.0
    assert stable_contributor.balance_contributor_label == "stable_balance"

    broadening_contributor = contributor_by_family["broadening_family"]
    assert broadening_contributor.support_basket_stability_label == "support_weight_rotation"
    assert broadening_contributor.balance_leaderboard_tier == "weight_rotation_watch"
    assert broadening_contributor.balance_leaderboard_rank == 2
    assert broadening_contributor.balance_instability_score == 1.75
    assert broadening_contributor.support_rotation_instability_component == 0.0
    assert broadening_contributor.dominant_share_instability_component == 0.25
    assert broadening_contributor.dominance_warning_instability_component == 1.0
    assert broadening_contributor.dominant_market_switch_instability_component == 0.5
    assert broadening_contributor.balance_contributor_label == "dominance_warning_drift_driver"

    narrowing_contributor = contributor_by_family["narrowing_family"]
    assert narrowing_contributor.support_basket_stability_label == "support_rotation"
    assert narrowing_contributor.balance_leaderboard_tier == "support_rotation_warning"
    assert narrowing_contributor.balance_leaderboard_rank == 3
    assert narrowing_contributor.balance_instability_score == 3.5
    assert narrowing_contributor.support_rotation_instability_component == 2.0
    assert narrowing_contributor.dominant_share_instability_component == 0.5
    assert narrowing_contributor.dominance_warning_instability_component == 1.0
    assert narrowing_contributor.dominant_market_switch_instability_component == 0.0
    assert narrowing_contributor.balance_contributor_label == "support_rotation_driver"

    concentration_rows = tuple(summary.family_support_basket_driver_concentration)
    assert tuple(row.family for row in concentration_rows) == (
        "stable_family",
        "broadening_family",
        "narrowing_family",
    )
    concentration_by_family = {row.family: row for row in concentration_rows}

    stable_concentration = concentration_by_family["stable_family"]
    assert stable_concentration.balance_contributor_label == "stable_balance"
    assert stable_concentration.balance_leaderboard_tier == "stable_balance_leader"
    assert stable_concentration.balance_leaderboard_rank == 1
    assert stable_concentration.balance_instability_score == 0.0
    assert stable_concentration.active_instability_driver_count == 0
    assert stable_concentration.primary_instability_driver is None
    assert stable_concentration.primary_instability_driver_score is None
    assert stable_concentration.primary_instability_driver_share is None
    assert stable_concentration.secondary_instability_driver is None
    assert stable_concentration.secondary_instability_driver_score is None
    assert stable_concentration.driver_concentration_gap is None
    assert stable_concentration.driver_concentration_label == "stable_balance"

    broadening_concentration = concentration_by_family["broadening_family"]
    assert broadening_concentration.balance_contributor_label == "dominance_warning_drift_driver"
    assert broadening_concentration.balance_leaderboard_tier == "weight_rotation_watch"
    assert broadening_concentration.balance_leaderboard_rank == 2
    assert broadening_concentration.balance_instability_score == 1.75
    assert broadening_concentration.active_instability_driver_count == 3
    assert broadening_concentration.primary_instability_driver == "dominance_warning"
    assert broadening_concentration.primary_instability_driver_score == 1.0
    assert broadening_concentration.primary_instability_driver_share == 1.0 / 1.75
    assert broadening_concentration.secondary_instability_driver == "dominant_market_switch"
    assert broadening_concentration.secondary_instability_driver_score == 0.5
    assert broadening_concentration.driver_concentration_gap == 0.5
    assert broadening_concentration.driver_concentration_label == "mixed_driver_blend"

    narrowing_concentration = concentration_by_family["narrowing_family"]
    assert narrowing_concentration.balance_contributor_label == "support_rotation_driver"
    assert narrowing_concentration.balance_leaderboard_tier == "support_rotation_warning"
    assert narrowing_concentration.balance_leaderboard_rank == 3
    assert narrowing_concentration.balance_instability_score == 3.5
    assert narrowing_concentration.active_instability_driver_count == 3
    assert narrowing_concentration.primary_instability_driver == "support_rotation"
    assert narrowing_concentration.primary_instability_driver_score == 2.0
    assert narrowing_concentration.primary_instability_driver_share == 2.0 / 3.5
    assert narrowing_concentration.secondary_instability_driver == "dominance_warning"
    assert narrowing_concentration.secondary_instability_driver_score == 1.0
    assert narrowing_concentration.driver_concentration_gap == 1.0
    assert narrowing_concentration.driver_concentration_label == "mixed_driver_blend"

    assert summary.top_weight_rotation_families == ("broadening_family",)
    assert summary.top_stable_balance_families == ("stable_family",)
    assert summary.top_dominant_share_drift_families == ("narrowing_family", "broadening_family")
    assert summary.top_dominance_warning_drift_families == ("narrowing_family", "broadening_family")
    assert summary.top_mixed_driver_families == ("narrowing_family", "broadening_family")
    assert summary.top_concentrated_driver_families == ()

    persistence_rows = tuple(summary.family_support_basket_driver_persistence)
    assert tuple(row.family for row in persistence_rows) == (
        "stable_family",
        "broadening_family",
        "narrowing_family",
    )
    persistence_by_family = {row.family: row for row in persistence_rows}

    stable_persistence = persistence_by_family["stable_family"]
    assert stable_persistence.balance_contributor_label == "stable_balance"
    assert stable_persistence.driver_concentration_label == "stable_balance"
    assert stable_persistence.balance_leaderboard_tier == "stable_balance_leader"
    assert stable_persistence.balance_leaderboard_rank == 1
    assert stable_persistence.balance_instability_score == 0.0
    assert stable_persistence.active_instability_driver_count == 0
    assert stable_persistence.primary_instability_driver is None
    assert stable_persistence.primary_instability_driver_score is None
    assert stable_persistence.primary_instability_driver_share is None
    assert stable_persistence.secondary_instability_driver is None
    assert stable_persistence.secondary_instability_driver_score is None
    assert stable_persistence.driver_concentration_gap is None
    assert stable_persistence.driver_persistence_label == "persistent_stable_balance"

    broadening_persistence = persistence_by_family["broadening_family"]
    assert broadening_persistence.balance_contributor_label == "dominance_warning_drift_driver"
    assert broadening_persistence.driver_concentration_label == "mixed_driver_blend"
    assert broadening_persistence.balance_leaderboard_tier == "weight_rotation_watch"
    assert broadening_persistence.balance_leaderboard_rank == 2
    assert broadening_persistence.balance_instability_score == 1.75
    assert broadening_persistence.active_instability_driver_count == 3
    assert broadening_persistence.primary_instability_driver == "dominance_warning"
    assert broadening_persistence.primary_instability_driver_score == 1.0
    assert broadening_persistence.primary_instability_driver_share == 1.0 / 1.75
    assert broadening_persistence.secondary_instability_driver == "dominant_market_switch"
    assert broadening_persistence.secondary_instability_driver_score == 0.5
    assert broadening_persistence.driver_concentration_gap == 0.5
    assert broadening_persistence.driver_persistence_label == "driver_switching"

    narrowing_persistence = persistence_by_family["narrowing_family"]
    assert narrowing_persistence.balance_contributor_label == "support_rotation_driver"
    assert narrowing_persistence.driver_concentration_label == "mixed_driver_blend"
    assert narrowing_persistence.balance_leaderboard_tier == "support_rotation_warning"
    assert narrowing_persistence.balance_leaderboard_rank == 3
    assert narrowing_persistence.balance_instability_score == 3.5
    assert narrowing_persistence.active_instability_driver_count == 3
    assert narrowing_persistence.primary_instability_driver == "support_rotation"
    assert narrowing_persistence.primary_instability_driver_score == 2.0
    assert narrowing_persistence.primary_instability_driver_share == 2.0 / 3.5
    assert narrowing_persistence.secondary_instability_driver == "dominance_warning"
    assert narrowing_persistence.secondary_instability_driver_score == 1.0
    assert narrowing_persistence.driver_concentration_gap == 1.0
    assert narrowing_persistence.driver_persistence_label == "driver_switching"

    assert summary.top_persistent_driver_families == ()
    assert summary.top_driver_switching_families == ("narrowing_family", "broadening_family")

    severity_rows = tuple(summary.family_support_basket_driver_switch_severity)
    assert tuple(row.family for row in severity_rows) == (
        "stable_family",
        "broadening_family",
        "narrowing_family",
    )
    severity_by_family = {row.family: row for row in severity_rows}

    stable_severity = severity_by_family["stable_family"]
    assert stable_severity.driver_persistence_label == "persistent_stable_balance"
    assert stable_severity.balance_contributor_label == "stable_balance"
    assert stable_severity.driver_concentration_label == "stable_balance"
    assert stable_severity.balance_leaderboard_tier == "stable_balance_leader"
    assert stable_severity.balance_leaderboard_rank == 1
    assert stable_severity.balance_instability_score == 0.0
    assert stable_severity.active_instability_driver_count == 0
    assert stable_severity.primary_instability_driver is None
    assert stable_severity.primary_instability_driver_share is None
    assert stable_severity.secondary_instability_driver is None
    assert stable_severity.driver_concentration_gap is None
    assert stable_severity.driver_switching_pressure is None
    assert stable_severity.switch_severity_score is None
    assert stable_severity.switch_severity_label == "no_driver_switching"

    broadening_severity = severity_by_family["broadening_family"]
    assert broadening_severity.driver_persistence_label == "driver_switching"
    assert broadening_severity.balance_contributor_label == "dominance_warning_drift_driver"
    assert broadening_severity.driver_concentration_label == "mixed_driver_blend"
    assert broadening_severity.balance_leaderboard_tier == "weight_rotation_watch"
    assert broadening_severity.balance_leaderboard_rank == 2
    assert broadening_severity.balance_instability_score == 1.75
    assert broadening_severity.active_instability_driver_count == 3
    assert broadening_severity.primary_instability_driver == "dominance_warning"
    assert broadening_severity.primary_instability_driver_share == 1.0 / 1.75
    assert broadening_severity.secondary_instability_driver == "dominant_market_switch"
    assert broadening_severity.driver_concentration_gap == 0.5
    assert round(broadening_severity.driver_switching_pressure or 0.0, 6) == 0.428571
    assert broadening_severity.switch_severity_score == 0.75
    assert broadening_severity.switch_severity_label == "mild_driver_switching"

    narrowing_severity = severity_by_family["narrowing_family"]
    assert narrowing_severity.driver_persistence_label == "driver_switching"
    assert narrowing_severity.balance_contributor_label == "support_rotation_driver"
    assert narrowing_severity.driver_concentration_label == "mixed_driver_blend"
    assert narrowing_severity.balance_leaderboard_tier == "support_rotation_warning"
    assert narrowing_severity.balance_leaderboard_rank == 3
    assert narrowing_severity.balance_instability_score == 3.5
    assert narrowing_severity.active_instability_driver_count == 3
    assert narrowing_severity.primary_instability_driver == "support_rotation"
    assert narrowing_severity.primary_instability_driver_share == 2.0 / 3.5
    assert narrowing_severity.secondary_instability_driver == "dominance_warning"
    assert narrowing_severity.driver_concentration_gap == 1.0
    assert round(narrowing_severity.driver_switching_pressure or 0.0, 6) == 0.428571
    assert narrowing_severity.switch_severity_score == 1.5
    assert narrowing_severity.switch_severity_label == "severe_driver_switching"

    assert summary.top_severe_switch_families == ("narrowing_family",)
    assert summary.top_mild_switch_families == ("broadening_family",)

    handoff_rows = tuple(summary.family_support_basket_driver_handoff)
    assert tuple(row.family for row in handoff_rows) == (
        "stable_family",
        "broadening_family",
        "narrowing_family",
    )
    handoff_by_family = {row.family: row for row in handoff_rows}

    stable_handoff = handoff_by_family["stable_family"]
    assert stable_handoff.switch_severity_label == "no_driver_switching"
    assert stable_handoff.driver_persistence_label == "persistent_stable_balance"
    assert stable_handoff.balance_contributor_label == "stable_balance"
    assert stable_handoff.driver_concentration_label == "stable_balance"
    assert stable_handoff.balance_leaderboard_tier == "stable_balance_leader"
    assert stable_handoff.balance_leaderboard_rank == 1
    assert stable_handoff.active_instability_driver_count == 0
    assert stable_handoff.primary_instability_driver is None
    assert stable_handoff.primary_instability_driver_share is None
    assert stable_handoff.secondary_instability_driver is None
    assert stable_handoff.secondary_instability_driver_share is None
    assert stable_handoff.switch_severity_score is None
    assert stable_handoff.top_two_instability_driver_share is None
    assert stable_handoff.driver_handoff is None
    assert stable_handoff.driver_handoff_label == "no_driver_switching"

    broadening_handoff = handoff_by_family["broadening_family"]
    assert broadening_handoff.switch_severity_label == "mild_driver_switching"
    assert broadening_handoff.driver_persistence_label == "driver_switching"
    assert broadening_handoff.balance_contributor_label == "dominance_warning_drift_driver"
    assert broadening_handoff.driver_concentration_label == "mixed_driver_blend"
    assert broadening_handoff.balance_leaderboard_tier == "weight_rotation_watch"
    assert broadening_handoff.balance_leaderboard_rank == 2
    assert broadening_handoff.active_instability_driver_count == 3
    assert broadening_handoff.primary_instability_driver == "dominance_warning"
    assert broadening_handoff.primary_instability_driver_share == 1.0 / 1.75
    assert broadening_handoff.secondary_instability_driver == "dominant_market_switch"
    assert round(broadening_handoff.secondary_instability_driver_share or 0.0, 6) == 0.285714
    assert broadening_handoff.switch_severity_score == 0.75
    assert round(broadening_handoff.top_two_instability_driver_share or 0.0, 6) == 0.857143
    assert broadening_handoff.driver_handoff == "dominance_warning->dominant_market_switch"
    assert broadening_handoff.driver_handoff_label == "clear_two_driver_handoff"

    narrowing_handoff = handoff_by_family["narrowing_family"]
    assert narrowing_handoff.switch_severity_label == "severe_driver_switching"
    assert narrowing_handoff.driver_persistence_label == "driver_switching"
    assert narrowing_handoff.balance_contributor_label == "support_rotation_driver"
    assert narrowing_handoff.driver_concentration_label == "mixed_driver_blend"
    assert narrowing_handoff.balance_leaderboard_tier == "support_rotation_warning"
    assert narrowing_handoff.balance_leaderboard_rank == 3
    assert narrowing_handoff.active_instability_driver_count == 3
    assert narrowing_handoff.primary_instability_driver == "support_rotation"
    assert narrowing_handoff.primary_instability_driver_share == 2.0 / 3.5
    assert narrowing_handoff.secondary_instability_driver == "dominance_warning"
    assert round(narrowing_handoff.secondary_instability_driver_share or 0.0, 6) == 0.285714
    assert narrowing_handoff.switch_severity_score == 1.5
    assert round(narrowing_handoff.top_two_instability_driver_share or 0.0, 6) == 0.857143
    assert narrowing_handoff.driver_handoff == "support_rotation->dominance_warning"
    assert narrowing_handoff.driver_handoff_label == "clear_two_driver_handoff"

    assert summary.top_clear_handoff_families == ("narrowing_family", "broadening_family")
    assert summary.top_ambiguous_switch_families == ()

    handoff_pair_rows = tuple(summary.family_support_basket_driver_handoff_pair_leaderboard)
    assert tuple(row.driver_handoff for row in handoff_pair_rows) == (
        "support_rotation->dominance_warning",
        "dominance_warning->dominant_market_switch",
    )
    handoff_pair_by_name = {row.driver_handoff: row for row in handoff_pair_rows}

    support_rotation_pair = handoff_pair_by_name["support_rotation->dominance_warning"]
    assert support_rotation_pair.handoff_pair_rank == 1
    assert support_rotation_pair.families == ("narrowing_family",)
    assert support_rotation_pair.family_count == 1
    assert support_rotation_pair.clear_handoff_family_count == 1
    assert support_rotation_pair.ambiguous_switch_family_count == 0
    assert support_rotation_pair.severe_switch_family_count == 1
    assert support_rotation_pair.mild_switch_family_count == 0
    assert support_rotation_pair.severe_switch_share == 1.0
    assert support_rotation_pair.mild_switch_share == 0.0
    assert support_rotation_pair.mean_switch_severity_score == 1.5
    assert round(support_rotation_pair.mean_top_two_instability_driver_share, 6) == 0.857143
    assert support_rotation_pair.handoff_pair_label == "recurring_clear_handoff"
    assert support_rotation_pair.switch_severity_mix_label == "severe_switch_dominant"

    dominance_warning_pair = handoff_pair_by_name["dominance_warning->dominant_market_switch"]
    assert dominance_warning_pair.handoff_pair_rank == 2
    assert dominance_warning_pair.families == ("broadening_family",)
    assert dominance_warning_pair.family_count == 1
    assert dominance_warning_pair.clear_handoff_family_count == 1
    assert dominance_warning_pair.ambiguous_switch_family_count == 0
    assert dominance_warning_pair.severe_switch_family_count == 0
    assert dominance_warning_pair.mild_switch_family_count == 1
    assert dominance_warning_pair.severe_switch_share == 0.0
    assert dominance_warning_pair.mild_switch_share == 1.0
    assert dominance_warning_pair.mean_switch_severity_score == 0.75
    assert round(dominance_warning_pair.mean_top_two_instability_driver_share, 6) == 0.857143
    assert dominance_warning_pair.handoff_pair_label == "recurring_clear_handoff"
    assert dominance_warning_pair.switch_severity_mix_label == "mild_switch_dominant"

    assert summary.top_recurring_clear_handoff_pairs == (
        "support_rotation->dominance_warning",
        "dominance_warning->dominant_market_switch",
    )
    assert summary.top_recurring_ambiguous_switch_pairs == ()
    assert summary.top_severe_recurring_handoff_pairs == ("support_rotation->dominance_warning",)
    assert summary.top_mild_recurring_handoff_pairs == ("dominance_warning->dominant_market_switch",)


def test_build_forecast_scorecards_keeps_family_support_basket_stability_neutral_when_recent_window_is_too_small() -> None:
    samples = [
        _sample(1, family="stable_family", horizon=1, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(2, family="stable_family", horizon=1, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(3, family="stable_family", horizon=1, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(4, family="stable_family", horizon=1, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
        _sample(5, family="stable_family", horizon=2, prior=0.58, realized=1.0, signal_edge=0.18, feedback_edge=0.20, structural_edge=0.22, market_id="market-alpha"),
        _sample(6, family="stable_family", horizon=2, prior=0.42, realized=0.0, signal_edge=-0.18, feedback_edge=-0.19, structural_edge=-0.21, market_id="market-beta"),
        _sample(7, family="stable_family", horizon=2, prior=0.57, realized=1.0, signal_edge=0.17, feedback_edge=0.18, structural_edge=0.20, market_id="market-alpha"),
        _sample(8, family="stable_family", horizon=2, prior=0.43, realized=0.0, signal_edge=-0.17, feedback_edge=-0.18, structural_edge=-0.20, market_id="market-beta"),
    ]

    summary = build_forecast_scorecards(
        samples,
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=2,
        cost_bps=4.0,
        trend_recent_window_rows=3,
    )

    assert len(summary.family_support_basket_stability) == 1
    stability = summary.family_support_basket_stability[0]
    assert stability.family == "stable_family"
    assert stability.full_history_horizon_count == 2
    assert stability.recent_history_horizon_count == 0
    assert stability.full_history_support_market_ids == ("market-alpha", "market-beta")
    assert stability.recent_history_support_market_ids == ()
    assert stability.stable_support_core_market_ids == ()
    assert stability.full_history_mean_dominant_market_share == 0.5
    assert stability.recent_history_mean_dominant_market_share is None
    assert stability.dominant_market_share_delta is None
    assert stability.full_history_dominance_warning_share == 0.0
    assert stability.recent_history_dominance_warning_share is None
    assert stability.dominance_warning_share_delta is None
    assert stability.dominant_market_changed_with_stable_support_core is None
    assert stability.support_basket_stability_label == "insufficient_recent_window"
    assert len(summary.family_support_basket_balance_leaderboard) == 1
    leaderboard = summary.family_support_basket_balance_leaderboard[0]
    assert leaderboard.family == "stable_family"
    assert leaderboard.support_basket_stability_label == "insufficient_recent_window"
    assert leaderboard.stable_support_core_size == 0
    assert leaderboard.dominant_market_changed_with_stable_support_core is None
    assert leaderboard.dominant_market_share_delta is None
    assert leaderboard.dominance_warning_share_delta is None
    assert leaderboard.balance_instability_score is None
    assert leaderboard.balance_leaderboard_tier == "insufficient_recent_window"
    assert leaderboard.balance_leaderboard_rank == 1
    assert len(summary.family_support_basket_balance_contributors) == 1
    contributor = summary.family_support_basket_balance_contributors[0]
    assert contributor.family == "stable_family"
    assert contributor.support_basket_stability_label == "insufficient_recent_window"
    assert contributor.balance_leaderboard_tier == "insufficient_recent_window"
    assert contributor.balance_leaderboard_rank == 1
    assert contributor.balance_instability_score is None
    assert contributor.support_rotation_instability_component is None
    assert contributor.dominant_share_instability_component is None
    assert contributor.dominance_warning_instability_component is None
    assert contributor.dominant_market_switch_instability_component is None
    assert contributor.balance_contributor_label == "insufficient_recent_window"
    assert len(summary.family_support_basket_driver_concentration) == 1
    concentration = summary.family_support_basket_driver_concentration[0]
    assert concentration.family == "stable_family"
    assert concentration.balance_contributor_label == "insufficient_recent_window"
    assert concentration.balance_leaderboard_tier == "insufficient_recent_window"
    assert concentration.balance_leaderboard_rank == 1
    assert concentration.balance_instability_score is None
    assert concentration.active_instability_driver_count is None
    assert concentration.primary_instability_driver is None
    assert concentration.primary_instability_driver_score is None
    assert concentration.primary_instability_driver_share is None
    assert concentration.secondary_instability_driver is None
    assert concentration.secondary_instability_driver_score is None
    assert concentration.driver_concentration_gap is None
    assert concentration.driver_concentration_label == "insufficient_recent_window"
    assert len(summary.family_support_basket_driver_persistence) == 1
    persistence = summary.family_support_basket_driver_persistence[0]
    assert persistence.family == "stable_family"
    assert persistence.balance_contributor_label == "insufficient_recent_window"
    assert persistence.driver_concentration_label == "insufficient_recent_window"
    assert persistence.balance_leaderboard_tier == "insufficient_recent_window"
    assert persistence.balance_leaderboard_rank == 1
    assert persistence.balance_instability_score is None
    assert persistence.active_instability_driver_count is None
    assert persistence.primary_instability_driver is None
    assert persistence.primary_instability_driver_score is None
    assert persistence.primary_instability_driver_share is None
    assert persistence.secondary_instability_driver is None
    assert persistence.secondary_instability_driver_score is None
    assert persistence.driver_concentration_gap is None
    assert persistence.driver_persistence_label == "insufficient_recent_window"
    assert len(summary.family_support_basket_driver_switch_severity) == 1
    severity = summary.family_support_basket_driver_switch_severity[0]
    assert severity.family == "stable_family"
    assert severity.driver_persistence_label == "insufficient_recent_window"
    assert severity.balance_contributor_label == "insufficient_recent_window"
    assert severity.driver_concentration_label == "insufficient_recent_window"
    assert severity.balance_leaderboard_tier == "insufficient_recent_window"
    assert severity.balance_leaderboard_rank == 1
    assert severity.balance_instability_score is None
    assert severity.active_instability_driver_count is None
    assert severity.primary_instability_driver is None
    assert severity.primary_instability_driver_share is None
    assert severity.secondary_instability_driver is None
    assert severity.driver_concentration_gap is None
    assert severity.driver_switching_pressure is None
    assert severity.switch_severity_score is None
    assert severity.switch_severity_label == "insufficient_recent_window"
    assert len(summary.family_support_basket_driver_handoff) == 1
    handoff = summary.family_support_basket_driver_handoff[0]
    assert handoff.family == "stable_family"
    assert handoff.switch_severity_label == "insufficient_recent_window"
    assert handoff.driver_persistence_label == "insufficient_recent_window"
    assert handoff.balance_contributor_label == "insufficient_recent_window"
    assert handoff.driver_concentration_label == "insufficient_recent_window"
    assert handoff.balance_leaderboard_tier == "insufficient_recent_window"
    assert handoff.balance_leaderboard_rank == 1
    assert handoff.active_instability_driver_count is None
    assert handoff.primary_instability_driver is None
    assert handoff.primary_instability_driver_share is None
    assert handoff.secondary_instability_driver is None
    assert handoff.secondary_instability_driver_share is None
    assert handoff.switch_severity_score is None
    assert handoff.top_two_instability_driver_share is None
    assert handoff.driver_handoff is None
    assert handoff.driver_handoff_label == "insufficient_recent_window"
    assert summary.family_support_basket_driver_handoff_pair_leaderboard == ()
    assert summary.top_weight_rotation_families == ()
    assert summary.top_stable_balance_families == ()
    assert summary.top_dominant_share_drift_families == ()
    assert summary.top_dominance_warning_drift_families == ()
    assert summary.top_mixed_driver_families == ()
    assert summary.top_concentrated_driver_families == ()
    assert summary.top_persistent_driver_families == ()
    assert summary.top_driver_switching_families == ()
    assert summary.top_severe_switch_families == ()
    assert summary.top_mild_switch_families == ()
    assert summary.top_clear_handoff_families == ()
    assert summary.top_ambiguous_switch_families == ()
    assert summary.top_recurring_clear_handoff_pairs == ()
    assert summary.top_recurring_ambiguous_switch_pairs == ()
    assert summary.top_severe_recurring_handoff_pairs == ()
    assert summary.top_mild_recurring_handoff_pairs == ()


def test_build_family_support_basket_driver_switch_severity_tracks_persistent_and_switching_families() -> None:
    severity_rows, top_severe_switch_families, top_mild_switch_families = (
        _build_family_support_basket_driver_switch_severity(
            (
                ForecastFamilySupportBasketDriverPersistenceRow(
                    family="persistent_driver_family",
                    balance_contributor_label="dominant_share_drift_driver",
                    driver_concentration_label="single_driver_concentration",
                    balance_leaderboard_tier="weight_rotation_watch",
                    balance_leaderboard_rank=1,
                    balance_instability_score=0.25,
                    active_instability_driver_count=1,
                    primary_instability_driver="dominant_share",
                    primary_instability_driver_score=0.25,
                    primary_instability_driver_share=1.0,
                    secondary_instability_driver=None,
                    secondary_instability_driver_score=None,
                    driver_concentration_gap=None,
                    driver_persistence_label="persistent_driver",
                ),
                ForecastFamilySupportBasketDriverPersistenceRow(
                    family="switching_family",
                    balance_contributor_label="dominance_warning_drift_driver",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="weight_rotation_watch",
                    balance_leaderboard_rank=2,
                    balance_instability_score=1.75,
                    active_instability_driver_count=3,
                    primary_instability_driver="dominance_warning",
                    primary_instability_driver_score=1.0,
                    primary_instability_driver_share=1.0 / 1.75,
                    secondary_instability_driver="dominant_market_switch",
                    secondary_instability_driver_score=0.5,
                    driver_concentration_gap=0.5,
                    driver_persistence_label="driver_switching",
                ),
            )
        )
    )

    assert len(severity_rows) == 2
    severity_by_family = {row.family: row for row in severity_rows}

    persistent = severity_by_family["persistent_driver_family"]
    assert persistent.driver_persistence_label == "persistent_driver"
    assert persistent.balance_contributor_label == "dominant_share_drift_driver"
    assert persistent.driver_concentration_label == "single_driver_concentration"
    assert persistent.balance_leaderboard_tier == "weight_rotation_watch"
    assert persistent.balance_leaderboard_rank == 1
    assert persistent.balance_instability_score == 0.25
    assert persistent.active_instability_driver_count == 1
    assert persistent.primary_instability_driver == "dominant_share"
    assert persistent.primary_instability_driver_share == 1.0
    assert persistent.secondary_instability_driver is None
    assert persistent.driver_concentration_gap is None
    assert persistent.driver_switching_pressure is None
    assert persistent.switch_severity_score is None
    assert persistent.switch_severity_label == "no_driver_switching"

    switching = severity_by_family["switching_family"]
    assert switching.driver_persistence_label == "driver_switching"
    assert switching.balance_contributor_label == "dominance_warning_drift_driver"
    assert switching.driver_concentration_label == "mixed_driver_blend"
    assert switching.balance_leaderboard_tier == "weight_rotation_watch"
    assert switching.balance_leaderboard_rank == 2
    assert switching.balance_instability_score == 1.75
    assert switching.active_instability_driver_count == 3
    assert switching.primary_instability_driver == "dominance_warning"
    assert switching.primary_instability_driver_share == 1.0 / 1.75
    assert switching.secondary_instability_driver == "dominant_market_switch"
    assert switching.driver_concentration_gap == 0.5
    assert round(switching.driver_switching_pressure or 0.0, 6) == 0.428571
    assert switching.switch_severity_score == 0.75
    assert switching.switch_severity_label == "mild_driver_switching"
    assert top_severe_switch_families == ()
    assert top_mild_switch_families == ("switching_family",)


def test_build_family_support_basket_driver_handoff_distinguishes_clear_and_ambiguous_switches() -> None:
    handoff_rows, top_clear_handoff_families, top_ambiguous_switch_families = _build_family_support_basket_driver_handoff(
        (
            ForecastFamilySupportBasketDriverSwitchSeverityRow(
                family="stable_family",
                driver_persistence_label="persistent_stable_balance",
                balance_contributor_label="stable_balance",
                driver_concentration_label="stable_balance",
                balance_leaderboard_tier="stable_balance_leader",
                balance_leaderboard_rank=1,
                balance_instability_score=0.0,
                active_instability_driver_count=0,
                primary_instability_driver=None,
                primary_instability_driver_share=None,
                secondary_instability_driver=None,
                driver_concentration_gap=None,
                driver_switching_pressure=None,
                switch_severity_score=None,
                switch_severity_label="no_driver_switching",
            ),
            ForecastFamilySupportBasketDriverSwitchSeverityRow(
                family="clear_handoff_family",
                driver_persistence_label="driver_switching",
                balance_contributor_label="support_rotation_driver",
                driver_concentration_label="mixed_driver_blend",
                balance_leaderboard_tier="support_rotation_warning",
                balance_leaderboard_rank=2,
                balance_instability_score=3.5,
                active_instability_driver_count=3,
                primary_instability_driver="support_rotation",
                primary_instability_driver_share=2.0 / 3.5,
                secondary_instability_driver="dominance_warning",
                driver_concentration_gap=1.0,
                driver_switching_pressure=1.5 / 3.5,
                switch_severity_score=1.5,
                switch_severity_label="severe_driver_switching",
            ),
            ForecastFamilySupportBasketDriverSwitchSeverityRow(
                family="ambiguous_family",
                driver_persistence_label="driver_switching",
                balance_contributor_label="mixed_balance_drift",
                driver_concentration_label="mixed_driver_blend",
                balance_leaderboard_tier="support_rotation_warning",
                balance_leaderboard_rank=3,
                balance_instability_score=2.0,
                active_instability_driver_count=4,
                primary_instability_driver="support_rotation",
                primary_instability_driver_share=0.4,
                secondary_instability_driver="dominant_share",
                driver_concentration_gap=0.2,
                driver_switching_pressure=0.6,
                switch_severity_score=1.2,
                switch_severity_label="severe_driver_switching",
            ),
        )
    )

    assert len(handoff_rows) == 3
    handoff_by_family = {row.family: row for row in handoff_rows}

    stable = handoff_by_family["stable_family"]
    assert stable.secondary_instability_driver_share is None
    assert stable.top_two_instability_driver_share is None
    assert stable.driver_handoff is None
    assert stable.driver_handoff_label == "no_driver_switching"

    clear = handoff_by_family["clear_handoff_family"]
    assert clear.switch_severity_label == "severe_driver_switching"
    assert clear.primary_instability_driver == "support_rotation"
    assert clear.secondary_instability_driver == "dominance_warning"
    assert round(clear.secondary_instability_driver_share or 0.0, 6) == 0.285714
    assert round(clear.top_two_instability_driver_share or 0.0, 6) == 0.857143
    assert clear.driver_handoff == "support_rotation->dominance_warning"
    assert clear.driver_handoff_label == "clear_two_driver_handoff"

    ambiguous = handoff_by_family["ambiguous_family"]
    assert ambiguous.switch_severity_label == "severe_driver_switching"
    assert ambiguous.primary_instability_driver == "support_rotation"
    assert ambiguous.secondary_instability_driver == "dominant_share"
    assert ambiguous.secondary_instability_driver_share is not None
    assert round(ambiguous.secondary_instability_driver_share, 6) == 0.3
    assert ambiguous.top_two_instability_driver_share is not None
    assert round(ambiguous.top_two_instability_driver_share, 6) == 0.7
    assert ambiguous.driver_handoff == "support_rotation->dominant_share"
    assert ambiguous.driver_handoff_label == "ambiguous_multi_driver_switching"

    assert top_clear_handoff_families == ("clear_handoff_family",)
    assert top_ambiguous_switch_families == ("ambiguous_family",)


def test_build_family_support_basket_driver_handoff_pair_leaderboard_tracks_clear_and_ambiguous_pairs() -> None:
    (
        pair_rows,
        top_recurring_clear_handoff_pairs,
        top_recurring_ambiguous_switch_pairs,
        top_severe_recurring_handoff_pairs,
        top_mild_recurring_handoff_pairs,
    ) = _build_family_support_basket_driver_handoff_pair_leaderboard(
        (
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="clear_family_alpha",
                    switch_severity_label="severe_driver_switching",
                    driver_persistence_label="driver_switching",
                    balance_contributor_label="support_rotation_driver",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="support_rotation_warning",
                    balance_leaderboard_rank=1,
                    active_instability_driver_count=3,
                    primary_instability_driver="support_rotation",
                    primary_instability_driver_share=2.0 / 3.5,
                    secondary_instability_driver="dominance_warning",
                    secondary_instability_driver_share=1.0 / 3.5,
                    switch_severity_score=1.5,
                    top_two_instability_driver_share=3.0 / 3.5,
                    driver_handoff="support_rotation->dominance_warning",
                    driver_handoff_label="clear_two_driver_handoff",
                ),
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="clear_family_beta",
                    switch_severity_label="mild_driver_switching",
                    driver_persistence_label="driver_switching",
                    balance_contributor_label="support_rotation_driver",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="weight_rotation_watch",
                    balance_leaderboard_rank=2,
                    active_instability_driver_count=3,
                    primary_instability_driver="support_rotation",
                    primary_instability_driver_share=0.6,
                    secondary_instability_driver="dominance_warning",
                    secondary_instability_driver_share=0.25,
                    switch_severity_score=0.75,
                    top_two_instability_driver_share=0.85,
                    driver_handoff="support_rotation->dominance_warning",
                    driver_handoff_label="clear_two_driver_handoff",
                ),
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="ambiguous_family_alpha",
                    switch_severity_label="severe_driver_switching",
                    driver_persistence_label="driver_switching",
                    balance_contributor_label="mixed_balance_drift",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="support_rotation_warning",
                    balance_leaderboard_rank=3,
                    active_instability_driver_count=4,
                    primary_instability_driver="support_rotation",
                    primary_instability_driver_share=0.4,
                    secondary_instability_driver="dominant_share",
                    secondary_instability_driver_share=0.3,
                    switch_severity_score=1.2,
                    top_two_instability_driver_share=0.7,
                    driver_handoff="support_rotation->dominant_share",
                    driver_handoff_label="ambiguous_multi_driver_switching",
                ),
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="mixed_family_alpha",
                    switch_severity_label="severe_driver_switching",
                    driver_persistence_label="driver_switching",
                    balance_contributor_label="support_rotation_driver",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="support_rotation_warning",
                    balance_leaderboard_rank=4,
                    active_instability_driver_count=3,
                    primary_instability_driver="dominance_warning",
                    primary_instability_driver_share=0.58,
                    secondary_instability_driver="dominant_market_switch",
                    secondary_instability_driver_share=0.27,
                    switch_severity_score=1.4,
                    top_two_instability_driver_share=0.85,
                    driver_handoff="dominance_warning->dominant_market_switch",
                    driver_handoff_label="clear_two_driver_handoff",
                ),
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="mixed_family_beta",
                    switch_severity_label="mild_driver_switching",
                    driver_persistence_label="driver_switching",
                    balance_contributor_label="mixed_balance_drift",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="weight_rotation_watch",
                    balance_leaderboard_rank=5,
                    active_instability_driver_count=4,
                    primary_instability_driver="dominance_warning",
                    primary_instability_driver_share=0.45,
                    secondary_instability_driver="dominant_market_switch",
                    secondary_instability_driver_share=0.25,
                    switch_severity_score=0.5,
                    top_two_instability_driver_share=0.7,
                    driver_handoff="dominance_warning->dominant_market_switch",
                    driver_handoff_label="ambiguous_multi_driver_switching",
                ),
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="stable_family",
                    switch_severity_label="no_driver_switching",
                    driver_persistence_label="persistent_stable_balance",
                    balance_contributor_label="stable_balance",
                    driver_concentration_label="stable_balance",
                    balance_leaderboard_tier="stable_balance_leader",
                    balance_leaderboard_rank=6,
                    active_instability_driver_count=0,
                    primary_instability_driver=None,
                    primary_instability_driver_share=None,
                    secondary_instability_driver=None,
                    secondary_instability_driver_share=None,
                    switch_severity_score=None,
                    top_two_instability_driver_share=None,
                    driver_handoff=None,
                    driver_handoff_label="no_driver_switching",
                ),
                ForecastFamilySupportBasketDriverHandoffRow(
                    family="mild_family_alpha",
                    switch_severity_label="mild_driver_switching",
                    driver_persistence_label="driver_switching",
                    balance_contributor_label="dominant_share_drift_driver",
                    driver_concentration_label="mixed_driver_blend",
                    balance_leaderboard_tier="weight_rotation_watch",
                    balance_leaderboard_rank=7,
                    active_instability_driver_count=3,
                    primary_instability_driver="dominant_market_switch",
                    primary_instability_driver_share=0.55,
                    secondary_instability_driver="dominant_share",
                    secondary_instability_driver_share=0.3,
                    switch_severity_score=0.4,
                    top_two_instability_driver_share=0.85,
                    driver_handoff="dominant_market_switch->dominant_share",
                    driver_handoff_label="clear_two_driver_handoff",
                ),
            )
        )

    assert tuple(row.driver_handoff for row in pair_rows) == (
        "support_rotation->dominance_warning",
        "dominance_warning->dominant_market_switch",
        "support_rotation->dominant_share",
        "dominant_market_switch->dominant_share",
    )
    pair_by_name = {row.driver_handoff: row for row in pair_rows}

    clear_pair = pair_by_name["support_rotation->dominance_warning"]
    assert clear_pair.handoff_pair_rank == 1
    assert clear_pair.families == ("clear_family_alpha", "clear_family_beta")
    assert clear_pair.family_count == 2
    assert clear_pair.clear_handoff_family_count == 2
    assert clear_pair.ambiguous_switch_family_count == 0
    assert clear_pair.severe_switch_family_count == 1
    assert clear_pair.mild_switch_family_count == 1
    assert clear_pair.severe_switch_share == 0.5
    assert clear_pair.mild_switch_share == 0.5
    assert round(clear_pair.mean_switch_severity_score, 6) == 1.125
    assert round(clear_pair.mean_top_two_instability_driver_share, 6) == 0.853571
    assert clear_pair.handoff_pair_label == "recurring_clear_handoff"
    assert clear_pair.switch_severity_mix_label == "balanced_switch_mix"

    mixed_pair = pair_by_name["dominance_warning->dominant_market_switch"]
    assert mixed_pair.handoff_pair_rank == 2
    assert mixed_pair.families == ("mixed_family_alpha", "mixed_family_beta")
    assert mixed_pair.family_count == 2
    assert mixed_pair.clear_handoff_family_count == 1
    assert mixed_pair.ambiguous_switch_family_count == 1
    assert mixed_pair.severe_switch_family_count == 1
    assert mixed_pair.mild_switch_family_count == 1
    assert mixed_pair.severe_switch_share == 0.5
    assert mixed_pair.mild_switch_share == 0.5
    assert round(mixed_pair.mean_switch_severity_score, 6) == 0.95
    assert round(mixed_pair.mean_top_two_instability_driver_share, 6) == 0.775
    assert mixed_pair.handoff_pair_label == "mixed_clear_ambiguous_cluster"
    assert mixed_pair.switch_severity_mix_label == "balanced_switch_mix"

    ambiguous_pair = pair_by_name["support_rotation->dominant_share"]
    assert ambiguous_pair.handoff_pair_rank == 3
    assert ambiguous_pair.families == ("ambiguous_family_alpha",)
    assert ambiguous_pair.family_count == 1
    assert ambiguous_pair.clear_handoff_family_count == 0
    assert ambiguous_pair.ambiguous_switch_family_count == 1
    assert ambiguous_pair.severe_switch_family_count == 1
    assert ambiguous_pair.mild_switch_family_count == 0
    assert ambiguous_pair.severe_switch_share == 1.0
    assert ambiguous_pair.mild_switch_share == 0.0
    assert ambiguous_pair.mean_switch_severity_score == 1.2
    assert ambiguous_pair.mean_top_two_instability_driver_share == 0.7
    assert ambiguous_pair.handoff_pair_label == "recurring_ambiguous_switch_cluster"
    assert ambiguous_pair.switch_severity_mix_label == "severe_switch_dominant"

    mild_pair = pair_by_name["dominant_market_switch->dominant_share"]
    assert mild_pair.handoff_pair_rank == 4
    assert mild_pair.families == ("mild_family_alpha",)
    assert mild_pair.family_count == 1
    assert mild_pair.clear_handoff_family_count == 1
    assert mild_pair.ambiguous_switch_family_count == 0
    assert mild_pair.severe_switch_family_count == 0
    assert mild_pair.mild_switch_family_count == 1
    assert mild_pair.severe_switch_share == 0.0
    assert mild_pair.mild_switch_share == 1.0
    assert mild_pair.mean_switch_severity_score == 0.4
    assert mild_pair.mean_top_two_instability_driver_share == 0.85
    assert mild_pair.handoff_pair_label == "recurring_clear_handoff"
    assert mild_pair.switch_severity_mix_label == "mild_switch_dominant"

    assert top_recurring_clear_handoff_pairs == (
        "support_rotation->dominance_warning",
        "dominant_market_switch->dominant_share",
    )
    assert top_recurring_ambiguous_switch_pairs == ("support_rotation->dominant_share",)
    assert top_severe_recurring_handoff_pairs == ("support_rotation->dominant_share",)
    assert top_mild_recurring_handoff_pairs == ("dominant_market_switch->dominant_share",)


def _phase5_fake_eval_result(
    *,
    accepted: bool,
    brier_improvement: float,
    log_loss_improvement: float,
    hybrid_net_pnl_bps: float,
    calibration_bucket_count: int = 4,
    folds: tuple[SimpleNamespace, ...] = (),
) -> SimpleNamespace:
    market_brier = 0.18125
    market_log_loss = 0.5543313122608056
    return SimpleNamespace(
        folds=folds,
        mean_baseline_brier=market_brier,
        mean_hybrid_brier=market_brier - brier_improvement,
        mean_brier_improvement=brier_improvement,
        mean_baseline_log_loss=market_log_loss,
        mean_hybrid_log_loss=market_log_loss - log_loss_improvement,
        mean_log_loss_improvement=log_loss_improvement,
        mean_baseline_calibration_error=0.0,
        mean_hybrid_calibration_error=0.0,
        mean_baseline_net_pnl_bps=0.0,
        mean_hybrid_net_pnl_bps=hybrid_net_pnl_bps,
        calibration_bucket_count=calibration_bucket_count,
        accepted=accepted,
    )


def _phase5_family_rows(
    family: str,
    horizon: int,
    start: int,
    rows: int,
    *,
    invert_signal: bool = False,
) -> list[ForecastTrainingSample]:
    samples: list[ForecastTrainingSample] = []
    for index in range(rows):
        realized = 1.0 if index % 2 else 0.0
        signal_edge = 0.25 if realized == 1.0 else -0.25
        if invert_signal:
            signal_edge = -signal_edge
        samples.append(
            _sample(
                start + index,
                family=family,
                horizon=horizon,
                prior=0.50,
                realized=realized,
                signal_edge=signal_edge,
                feedback_edge=0.0,
                structural_edge=0.0,
            )
        )
    return samples


class _Phase5ResidualOnlyModel:
    def predict(self, feature_vector: ForecastFeatureVector) -> SimpleNamespace:
        return SimpleNamespace(
            predicted_probability=feature_vector.market_prior + feature_vector.feature_values["signal_edge"]
        )


def test_build_forecast_scorecards_attaches_phase5_calibration_labels_and_aggregate_pnl_delta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_evaluate_forecast_model(samples: list[ForecastTrainingSample], **kwargs: object) -> SimpleNamespace:
        family = str(samples[0].feature_vector.family)
        if family == "drag_family":
            return _phase5_fake_eval_result(
                accepted=False,
                brier_improvement=-0.38375,
                log_loss_improvement=-0.8523740461192126,
                hybrid_net_pnl_bps=-30.0,
            )
        return _phase5_fake_eval_result(
            accepted=True,
            brier_improvement=0.11625,
            log_loss_improvement=0.2644220646343345,
            hybrid_net_pnl_bps=120.0,
        )

    monkeypatch.setattr("src.forecast.scorecards.evaluate_forecast_model", fake_evaluate_forecast_model)
    monkeypatch.setattr(
        "src.forecast.scorecards.fit_hybrid_model",
        lambda samples: _Phase5ResidualOnlyModel(),
    )

    summary = build_forecast_scorecards(
        [
            *_phase5_family_rows("alpha_family", 1, 10, 5),
            *_phase5_family_rows("drag_family", 2, 100, 5, invert_signal=True),
            *_phase5_family_rows("recent_thin_family", 3, 200, 4),
        ],
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=1,
        cost_bps=0.0,
        recent_window_rows=5,
        min_recent_rows=5,
        include_family_trends=False,
    )

    labels = {
        f"{card.family}@{card.horizon}": card.forecast_calibration.family_horizon_calibration_label
        for card in summary.scorecards
    }
    assert labels == {
        "alpha_family@1": "alpha_positive",
        "drag_family@2": "forecast_harmful",
        "recent_thin_family@3": "insufficient_recent_window",
    }

    alpha = next(card for card in summary.scorecards if card.family == "alpha_family")
    assert alpha.forecast_calibration.family == "alpha_family"
    assert alpha.forecast_calibration.horizon == 1
    assert alpha.forecast_calibration.market_baseline_brier == pytest.approx(0.25)
    assert alpha.forecast_calibration.hybrid_model_brier == pytest.approx(0.0625)
    assert alpha.forecast_calibration.brier_improvement == pytest.approx(0.1875)
    assert alpha.forecast_calibration.log_loss_improvement == pytest.approx(0.4054651081081645)
    assert alpha.forecast_calibration.calibration_bucket_count == 2

    thin = next(card for card in summary.scorecards if card.family == "recent_thin_family")
    assert thin.recency.sufficient_recent_rows is False
    assert thin.forecast_calibration.full_history_calibration_label == "alpha_positive"
    assert thin.forecast_calibration.recent_history_calibration_label == "insufficient_recent_window"
    assert thin.forecast_calibration.recent_brier_improvement is None
    assert thin.forecast_calibration.recent_log_loss_improvement is None

    aggregate = summary.forecast_calibration_report
    assert aggregate.accepted_segment_count == 2
    assert aggregate.rejected_segment_count == 1
    assert aggregate.accepted_mean_hybrid_net_pnl_bps == pytest.approx(120.0)
    assert aggregate.rejected_mean_hybrid_net_pnl_bps == pytest.approx(-30.0)
    assert aggregate.accepted_vs_rejected_pnl_delta == pytest.approx(150.0)
    assert json.loads(json.dumps(asdict(aggregate), allow_nan=False))["label_counts"] == {
        "alpha_positive": 1,
        "forecast_harmful": 1,
        "insufficient_recent_window": 1,
    }
    assert aggregate.label_counts == {
        "alpha_positive": 1,
        "forecast_harmful": 1,
        "insufficient_recent_window": 1,
    }
    assert summary.forecast_alpha_positive_segments == ("alpha_family@1",)
    assert summary.forecast_harmful_segments == ("drag_family@2",)
    assert summary.forecast_insufficient_recent_segments == ("recent_thin_family@3",)


def test_build_forecast_scorecards_uses_recent_calibration_metrics_for_recent_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "src.forecast.scorecards.evaluate_forecast_model",
        lambda samples, **kwargs: _phase5_fake_eval_result(
            accepted=True,
            brier_improvement=0.10,
            log_loss_improvement=0.20,
            hybrid_net_pnl_bps=80.0,
        ),
    )
    monkeypatch.setattr(
        "src.forecast.scorecards.fit_hybrid_model",
        lambda samples: _Phase5ResidualOnlyModel(),
    )

    summary = build_forecast_scorecards(
        [
            *_phase5_family_rows("decaying_family", 1, 10, 8),
            *_phase5_family_rows("decaying_family", 1, 18, 3, invert_signal=True),
        ],
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=1,
        cost_bps=0.0,
        recent_window_rows=3,
        min_recent_rows=3,
        include_family_trends=False,
    )

    card = summary.scorecards[0]
    assert card.forecast_calibration.full_history_calibration_label == "alpha_positive"
    assert card.forecast_calibration.recent_history_calibration_label == "forecast_harmful"
    assert card.forecast_calibration.family_horizon_calibration_label == "forecast_harmful"
    assert card.forecast_calibration.recent_brier_improvement < 0.0
    assert card.forecast_calibration.recent_log_loss_improvement < 0.0


def test_build_forecast_scorecards_adds_report_only_oos_calibration_promotion_gates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_evaluate_forecast_model(samples: list[ForecastTrainingSample], **kwargs: object) -> SimpleNamespace:
        family = str(samples[0].feature_vector.family)
        if family == "candidate_family":
            return _phase5_fake_eval_result(
                accepted=True,
                brier_improvement=0.07,
                log_loss_improvement=0.11,
                hybrid_net_pnl_bps=18.0,
                folds=(SimpleNamespace(test_size=2), SimpleNamespace(test_size=2), SimpleNamespace(test_size=2)),
            )
        if family == "support_thin_family":
            return _phase5_fake_eval_result(
                accepted=True,
                brier_improvement=0.05,
                log_loss_improvement=0.08,
                hybrid_net_pnl_bps=12.0,
                folds=(SimpleNamespace(test_size=2),),
            )
        return _phase5_fake_eval_result(
            accepted=False,
            brier_improvement=-0.03,
            log_loss_improvement=-0.04,
            hybrid_net_pnl_bps=-9.0,
            folds=(SimpleNamespace(test_size=3),),
        )

    monkeypatch.setattr("src.forecast.scorecards.evaluate_forecast_model", fake_evaluate_forecast_model)
    monkeypatch.setattr(
        "src.forecast.scorecards.fit_hybrid_model",
        lambda samples: _Phase5ResidualOnlyModel(),
    )

    candidate_rows = [
        _sample(
            index * 86_400,
            family="candidate_family",
            horizon=1,
            prior=0.50,
            realized=1.0 if index % 2 else 0.0,
            signal_edge=0.25 if index % 2 else -0.25,
            feedback_edge=0.0,
            structural_edge=0.0,
            market_id=f"candidate-market-{index}",
        )
        for index in range(9)
    ]
    rejected_rows = [
        _sample(
            index * 86_400,
            family="rejected_family",
            horizon=1,
            prior=0.50,
            realized=1.0 if index % 2 else 0.0,
            signal_edge=-0.25 if index % 2 else 0.25,
            feedback_edge=0.0,
            structural_edge=0.0,
            market_id=f"rejected-market-{index}",
        )
        for index in range(6)
    ]
    support_thin_rows = [
        _sample(
            index,
            family="support_thin_family",
            horizon=1,
            prior=0.50,
            realized=1.0 if index % 2 else 0.0,
            signal_edge=0.25 if index % 2 else -0.25,
            feedback_edge=0.0,
            structural_edge=0.0,
            market_id="support-thin-market",
        )
        for index in range(6)
    ]

    summary = build_forecast_scorecards(
        [*candidate_rows, *rejected_rows, *support_thin_rows],
        min_rows_per_slice=4,
        min_train_size=2,
        n_splits=3,
        cost_bps=0.0,
        min_oos_independent_days=3,
        min_oos_distinct_markets=3,
        include_family_trends=False,
    )

    candidate = next(card for card in summary.scorecards if card.family == "candidate_family")
    evidence = candidate.forecast_oos_calibration_evidence
    assert evidence is not None
    assert evidence.oos_test_rows == 6
    assert evidence.independent_day_count == 6
    assert evidence.distinct_market_count == 6
    assert evidence.net_pnl_delta_bps == pytest.approx(18.0)
    assert evidence.readiness_label == "oos_calibration_candidate"
    assert evidence.readiness_blockers == ()
    assert evidence.advisory_only is True
    assert evidence.not_for_runtime_policy is True
    assert evidence.live_authorized is False
    assert evidence.canary_authorized is False

    rejected = next(card for card in summary.scorecards if card.family == "rejected_family")
    rejected_evidence = rejected.forecast_oos_calibration_evidence
    assert rejected_evidence is not None
    assert rejected_evidence.readiness_label == "blocked_negative_oos_evidence"
    assert rejected_evidence.readiness_blockers == (
        "non_positive_brier_improvement",
        "non_positive_log_loss_improvement",
        "non_positive_after_cost_net_pnl_delta",
    )

    support_thin = next(card for card in summary.scorecards if card.family == "support_thin_family")
    support_thin_evidence = support_thin.forecast_oos_calibration_evidence
    assert support_thin_evidence is not None
    assert support_thin_evidence.readiness_label == "blocked_insufficient_oos_support"
    assert support_thin_evidence.readiness_blockers == (
        "insufficient_independent_days",
        "insufficient_distinct_markets",
    )

    aggregate = summary.forecast_oos_calibration_report
    assert aggregate is not None
    assert aggregate.candidate_segment_count == 1
    assert aggregate.blocked_segment_count == 2
    assert aggregate.top_candidate_segments == ("candidate_family@1",)
    assert aggregate.label_counts == {
        "blocked_insufficient_oos_support": 1,
        "blocked_negative_oos_evidence": 1,
        "oos_calibration_candidate": 1,
    }
    assert aggregate.blocker_counts == {
        "insufficient_distinct_markets": 1,
        "insufficient_independent_days": 1,
        "non_positive_after_cost_net_pnl_delta": 1,
        "non_positive_brier_improvement": 1,
        "non_positive_log_loss_improvement": 1,
    }
    assert json.loads(json.dumps(asdict(aggregate), allow_nan=False))["live_authorized"] is False
